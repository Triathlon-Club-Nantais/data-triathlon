"""Accès données pour Athlete — seule couche qui touche la Session pour cette table."""
from collections.abc import Collection, Sequence
from datetime import date
from typing import NamedTuple

from sqlalchemy import (
    and_,
    bindparam,
    case,
    exists,
    false,
    func,
    or_,
    select,
    true,
    tuple_,
    union,
    union_all,
    update,
)
from sqlalchemy import (
    delete as sql_delete,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased
from sqlalchemy.orm.attributes import set_committed_value
from sqlalchemy.sql.elements import ColumnElement

from app.core.athlete_identity import (
    ANONYMOUS_PREFIX,
    UNMATCHED_PREFIX,
    athlete_identity_keys,
    is_team_label,
)
from app.core.club import _normalize_sql, is_placeholder_club, tcn_clause
from app.core.discipline import federal_clause
from app.core.gender import gender_podium_clause
from app.core.text import deaccent
from app.core.validation import pending_only_clause, validated_clause
from app.models.athlete import Athlete
from app.models.athlete_alias import AthleteAlias
from app.models.athlete_claim import AthleteClaim
from app.models.athlete_known_club import AthleteKnownClub
from app.models.challenge import ChallengeResult
from app.models.club_member import LINKED, ClubMember
from app.models.course import Course
from app.models.participation import Participation, ParticipationTeammate
from app.models.season_validation import SeasonValidation
from app.models.user import User
from app.models.volunteer_action import VolunteerAction
from app.repositories.dialect import dialect_insert
from app.repositories.tcn_count_repository import linked_member
from app.scrapers.base import STATUS_DNS, STATUS_FINISHER


def escape_like(word: str) -> str:
    """Échappe les jokers `LIKE` (`\\`, `%`, `_`) d'un terme utilisateur.

    Extrait de `name_filter` (#484) pour être réutilisé par le classement de
    pertinence de `search_by_relevance` sans dupliquer l'échappement.
    """
    for wildcard in ("\\", "%", "_"):
        word = word.replace(wildcard, f"\\{wildcard}")
    return word


def unaccent_like(column, pattern: str):
    """`column` contient `pattern` (déjà en minuscules, échappé), sans casse ni accents."""
    return func.unaccent(func.lower(column)).like(pattern, escape="\\")


def _indexed_like(column, pattern: str):
    """`unaccent_like`, écrit comme l'expression de l'index `ix_athletes_name_trgm` :
    toute autre forme l'ignore (#2268)."""
    return func.f_unaccent(func.lower(column)).like(pattern, escape="\\")


def name_filter(term: str, *, also=None):
    """Filtre nom **ou** prénom d'athlète, mot à mot, sans casse ni accents.

    Chaque mot du terme doit matcher `nom` **ou** `prénom`, en sous-chaîne. Un
    terme d'un seul mot garde donc l'ancien comportement, et « Jean Dupont »
    trouve désormais l'athlète dont le prénom porte « Jean » et le nom
    « Dupont » — impossible tant qu'on testait le terme entier contre chaque
    colonne seule.

    `ilike` seul ne suffit pas : il ignore la casse, jamais les accents, et ce
    sur les deux moteurs. Mesuré — `lower('LEMÉE') LIKE '%lemee%'` vaut faux, y
    compris avec le listener Unicode de `core/database.py`, qui rend `lemée`.

    `also(pattern)` ajoute d'autres colonnes où chaque mot peut aussi se trouver
    (nom d'équipe et équipiers d'un relais, #894).

    `f_unaccent` désigne en PostgreSQL l'enveloppe IMMUTABLE de l'extension
    `unaccent` (migration b2268f4a9c1e) et en SQLite une fonction applicative
    enregistrée à la connexion : même nom, donc une seule expression ici.

    Un terme sans mot (blancs seuls, ex. `name=%20`) ne matche **rien** : voir
    le commentaire sur le `false()` de retour.
    """
    clauses = []
    for word in deaccent(term).split():
        # Sous 3 caractères, aucun trigramme : PostgreSQL choisirait quand même
        # l'index et le lirait en entier, plus lent que la table.
        like = _indexed_like if len(word) >= 3 else unaccent_like
        word = escape_like(word)
        pattern = f"%{word.lower()}%"
        clauses.append(
            or_(
                like(Athlete.nom, pattern),
                like(Athlete.prenom, pattern),
                *(also(pattern) if also else ()),
            )
        )
    # Un terme sans mot (blancs seuls, ex. `name=%20`) ne doit rien laisser
    # passer : `false()` empêche `and_(*clauses)` vide de dégénérer en un
    # filtre vide qui rendrait tout le monde — les appelants testent la
    # valeur brute (`if name:`), pas sa version strippée.
    if not clauses:
        return false()
    return and_(*clauses)


def get(db: Session, athlete_id: int, *, hide_pending_only: bool = False) -> Athlete | None:
    """`hide_pending_only` : une fiche que seules des saisies en attente font exister
    se lit comme une absente, pour le public (#1615), en une seule requête pour ne
    pas se distinguer d'une absente au temps de réponse."""
    if not hide_pending_only:
        return db.get(Athlete, athlete_id)
    return db.scalar(select(Athlete).where(Athlete.id == athlete_id, ~pending_only(Athlete.id)))


def pending_only(athlete_id) -> ColumnElement[bool]:
    """Une fiche masquée au public. D'abord celle que seuls les liens de
    `_held_by_links` retiennent, sans aucun résultat ni autre référence (#1970) :
    elle aurait disparu avec son dernier résultat.

    Ensuite celle que seules des saisies en attente ou refusées font exister (#1615) :
    porteuse ou équipière de relais, sans aucun résultat validé ni autre référence.

    Masquée au public : sinon elle trahit qu'une saisie a été gardée, là où celle
    d'une personne opposée est annulée (#1514). Une fiche liée à un compte, un
    bénévolat validé ou un challenge existe par autre chose et reste visible ; un
    bénévolat en attente, que n'importe qui déclare, ne suffit pas.
    """
    paths = [
        (Participation.athlete_id == athlete_id,),
        (
            ParticipationTeammate.participation_id == Participation.id,
            ParticipationTeammate.athlete_id == athlete_id,
        ),
    ]
    only_links = and_(
        _held_by_links(athlete_id),
        *(~exists().where(*path) for path in paths),
        ~referenced_outside_results(athlete_id),
    )
    only_pending = and_(
        pending_only_clause(paths, Participation.is_pending_validation),
        ~referenced_outside_results(athlete_id, volunteering="validee"),
    )
    return or_(only_links, only_pending)


IdentityKey = tuple[str | None, str | None]


def get_by_identity_keys(db: Session, nom: str, prenom: str) -> Athlete | None:
    """La fiche principale de l'identité de `(nom, prénom)`, quelle que soit sa
    date de naissance (#900)."""
    key = athlete_identity_keys(nom, prenom)
    return get_by_identity_keys_batch(db, [key]).get(key)


def get_by_identity_keys_batch(
    db: Session, keys: Sequence[IdentityKey]
) -> dict[IdentityKey, Athlete]:
    """Résout un lot de clés d'identité en une requête (#706, #907).

    Seules les fiches principales répondent : un homonyme distingué ne reçoit
    de résultat que par geste admin (#967). Une clé vide ne désigne personne.
    Les clés sans correspondance sont absentes du résultat ; à l'appelant de
    créer les fiches manquantes.

    `FOR KEY SHARE` (PostgreSQL ; sans effet sous SQLite) : une fiche résolue ne
    peut plus être supprimée, par une fusion par exemple, avant la fin de la
    transaction qui va y rattacher des résultats. Il ne gêne ni les autres
    imports ni les mises à jour de club et de genre ; il fait attendre un
    renommage (les clés font partie de `uq_athlete_identity`), que
    `admin_actions.update_athlete` borne par `lock_timeout`.
    """
    wanted = {key for key in keys if key[0] is not None}
    if not wanted:
        return {}
    rows = (
        db.query(Athlete)
        .filter(
            tuple_(Athlete.last_name_key, Athlete.first_name_key).in_(wanted),
            Athlete.homonym_rank == 0,
        )
        .with_for_update(read=True, key_share=True)
        .all()
    )
    return {(athlete.last_name_key, athlete.first_name_key): athlete for athlete in rows}


def get_all_ranks_by_identity_keys(
    db: Session, keys: Sequence[IdentityKey]
) -> dict[IdentityKey, list[Athlete]]:
    """Toutes les fiches de ces clés, homonymes distingués compris (#1202).

    Le rattachement d'un licencié doit voir les homonymes : deux fiches pour
    une clé, c'est un rattachement ambigu, que seul un humain tranche.
    """
    wanted = {key for key in keys if key[0] is not None}
    if not wanted:
        return {}
    found: dict[IdentityKey, list[Athlete]] = {}
    for athlete in db.scalars(
        select(Athlete)
        .where(tuple_(Athlete.last_name_key, Athlete.first_name_key).in_(wanted))
        .order_by(Athlete.homonym_rank)
    ):
        found.setdefault((athlete.last_name_key, athlete.first_name_key), []).append(athlete)
    return found


def find_fallback_matches(
    db: Session, keys: Sequence[IdentityKey]
) -> tuple[dict[IdentityKey, Athlete], dict[IdentityKey, list[int]]]:
    """Repli d'identité pour les clés restées sans fiche (#908) : nom et prénom
    inversés, ou nom complet sans prénom face à une fiche découpée (dans les
    deux sens, et dans les deux ordres).

    Ne rattache que sur une correspondance **unique** ; sinon la clé est rendue
    dans le second dictionnaire avec les fiches candidates, pour le rapport.
    L'égalité sur la concaténation des clés couvre tous les découpages d'un nom
    d'un coup.
    """
    wanted = [key for key in keys if key[0] is not None]
    if not wanted:
        return {}, {}
    swapped = {(first, last) for last, first in wanted if first and first != last}
    whole_names = {last for last, first in wanted if not first}
    joined = {joined for last, first in wanted if first for joined in (last + first, first + last)}
    clauses = []
    if swapped:
        clauses.append(tuple_(Athlete.last_name_key, Athlete.first_name_key).in_(swapped))
    if whole_names:
        clauses.append(and_(
            Athlete.first_name_key != "",
            or_(
                (Athlete.last_name_key + Athlete.first_name_key).in_(whole_names),
                (Athlete.first_name_key + Athlete.last_name_key).in_(whole_names),
            ),
        ))
    if joined:
        clauses.append(and_(Athlete.first_name_key == "", Athlete.last_name_key.in_(joined)))
    rows = (
        db.query(Athlete)
        .filter(or_(*clauses), Athlete.homonym_rank == 0)
        .with_for_update(read=True, key_share=True)
        .all()
    )

    matches: dict[IdentityKey, Athlete] = {}
    ambiguous: dict[IdentityKey, list[int]] = {}
    for key in wanted:
        last, first = key
        candidates = {
            athlete.id: athlete for athlete in rows
            if (first and first != last and (athlete.last_name_key, athlete.first_name_key) == (first, last))
            or (not first and athlete.first_name_key and last in (
                athlete.last_name_key + athlete.first_name_key, athlete.first_name_key + athlete.last_name_key
            ))
            or (first and not athlete.first_name_key and athlete.last_name_key in (last + first, first + last))
        }
        if len(candidates) == 1:
            matches[key] = next(iter(candidates.values()))
        elif candidates:
            ambiguous[key] = sorted(candidates)
    return matches, ambiguous


_CREATED_COLUMNS = ("nom", "prenom", "gender", "birth_date", "club")


def create_batch(
    db: Session, athletes_fields: Sequence[dict]
) -> tuple[list[Athlete], set[int]]:
    """Crée un lot de fiches principales, ou rend celles qui existent déjà (#706, #981).

    Un `INSERT … ON CONFLICT DO NOTHING RETURNING` multi-lignes sur
    `uq_athlete_identity`, puis la relecture des seules identités qu'il n'a pas
    insérées : deux imports qui créent la même personne en même temps aboutissent
    à la même fiche. En READ COMMITTED, l'insertion en conflit avec une ligne non
    commitée attend la fin de l'autre transaction ; la relecture voit ensuite sa
    fiche.

    Les lignes partent triées par clé : deux imports qui listent les mêmes
    inconnus dans des ordres différents prennent alors leurs verrous d'insertion
    dans le même ordre, et ne s'interbloquent pas au sein d'une instruction.
    Entre deux tranches d'une même transaction, l'interblocage reste possible ;
    `deadlock_retries` rejoue alors la persistance.

    Rend une fiche par entrée, dans l'ordre, suivie par la session, et les ids
    réellement insérés : une fiche rendue sans l'être existait déjà. Une entrée
    sans identité (`?`, `-`) a des clés NULL, qui ne se heurtent jamais : elle
    est créée par l'ORM.
    """
    unknown = {column for fields in athletes_fields for column in fields} - set(_CREATED_COLUMNS)
    if unknown:
        raise ValueError(f"create_batch does not write {sorted(unknown)}")
    keys = [athlete_identity_keys(fields.get("nom"), fields.get("prenom")) for fields in athletes_fields]
    rows = sorted(
        (
            {
                **{column: fields.get(column) for column in _CREATED_COLUMNS},
                "prenom": fields.get("prenom") or "",
                "gender": fields.get("gender") or "",
                "last_name_key": key[0],
                "first_name_key": key[1],
            }
            for fields, key in zip(athletes_fields, keys, strict=True)
            if key[0] is not None
        ),
        key=lambda row: (row["last_name_key"], row["first_name_key"]),
    )

    by_key: dict[IdentityKey, Athlete] = {}
    inserted_ids: set[int] = set()
    if rows:
        insert = dialect_insert(db)
        inserted = db.scalars(
            insert(Athlete)
            .values(rows)
            .on_conflict_do_nothing(index_elements=["last_name_key", "first_name_key", "homonym_rank"])
            .returning(Athlete)
        ).all()
        by_key = {(athlete.last_name_key, athlete.first_name_key): athlete for athlete in inserted}
        inserted_ids = {athlete.id for athlete in inserted}
        missing = {key for key in keys if key[0] is not None and key not in by_key}
        if missing:
            by_key.update(get_by_identity_keys_batch(db, list(missing)))

    nameless = [Athlete(**fields) for fields, key in zip(athletes_fields, keys, strict=True) if key[0] is None]
    if nameless:
        db.add_all(nameless)
        db.flush()
        inserted_ids.update(athlete.id for athlete in nameless)
    pending_nameless = iter(nameless)
    return (
        [by_key[key] if key[0] is not None else next(pending_nameless) for key in keys],
        inserted_ids,
    )


_HOMONYM_ATTEMPTS = 5


def _highest_homonym_rank(db: Session, key: IdentityKey) -> int:
    """-1 quand la clé n'a aucune fiche : la première créée est alors la principale."""
    return db.scalar(
        select(func.coalesce(func.max(Athlete.homonym_rank), -1)).where(
            Athlete.last_name_key == key[0], Athlete.first_name_key == key[1]
        )
    )


def create_homonym(db: Session, fields: dict) -> Athlete:
    """Crée un homonyme distingué de l'identité de `fields`, au rang suivant (#967).

    Le rang lu peut être pris entre-temps par un import concurrent : l'insertion
    en `ON CONFLICT DO NOTHING` retente alors au rang suivant, quelques fois.
    """
    unknown = set(fields) - set(_CREATED_COLUMNS)
    if unknown:
        raise ValueError(f"create_homonym does not write {sorted(unknown)}")
    key = athlete_identity_keys(fields.get("nom"), fields.get("prenom"))
    if key[0] is None:
        raise ValueError("an athlete without identity has no homonym")
    row = {
        **{column: fields.get(column) for column in _CREATED_COLUMNS},
        "prenom": fields.get("prenom") or "",
        "gender": fields.get("gender") or "",
        "last_name_key": key[0],
        "first_name_key": key[1],
    }
    insert = dialect_insert(db)
    rank = _highest_homonym_rank(db, key)
    for _ in range(_HOMONYM_ATTEMPTS):
        rank += 1
        created = db.scalars(
            insert(Athlete)
            .values({**row, "homonym_rank": rank})
            .on_conflict_do_nothing(index_elements=["last_name_key", "first_name_key", "homonym_rank"])
            .returning(Athlete)
        ).first()
        if created is not None:
            return created
    raise RuntimeError(f"no free homonym rank for {key} after {_HOMONYM_ATTEMPTS} attempts")


def apply_updates(db: Session, updates: Sequence[tuple[Athlete, dict[str, str]]]) -> None:
    """Applique des changements de club et de genre en un seul `executemany`,
    dans l'ordre reçu (#980).

    L'appelant les trie par id : deux imports concurrents prennent alors les
    verrous de ligne dans le même ordre, et ne peuvent plus se croiser. Une
    colonne non demandée passe `NULL` et garde sa valeur **en base**
    (`coalesce`) : la réécrire depuis l'instance en mémoire écraserait un club
    commité entre-temps par un autre import ou corrigé par un admin. L'état en
    mémoire suit, sans marquer les instances modifiées : un flush ultérieur
    n'émettrait pas un second UPDATE.
    """
    if not updates:
        return
    table = Athlete.__table__
    statement = (
        update(table)
        .where(table.c.id == bindparam("b_id"))
        .values(
            club=func.coalesce(bindparam("b_club"), table.c.club),
            gender=func.coalesce(bindparam("b_gender"), table.c.gender),
        )
    )
    db.execute(
        statement,
        [
            {"b_id": athlete.id, "b_club": fields.get("club"), "b_gender": fields.get("gender")}
            for athlete, fields in updates
        ],
    )
    for athlete, fields in updates:
        for column, value in fields.items():
            set_committed_value(athlete, column, value)


def latest_club_dates(db: Session, athlete_ids: Sequence[int]) -> dict[int, date]:
    """Date de la plus récente épreuve datée courue sous un club, par athlète (#965).

    Un libellé qui ne nomme aucun club (`is_placeholder_club`) vaut un club vide.

    Les résultats en attente de validation n'y comptent pas : une déclaration
    en quarantaine ne réécrit pas le club (#915), elle ne le fige pas non plus.
    Un relais composé non plus : sa ligne porte le club de l'équipe, rattachée
    à son premier équipier (#895), et ne dit rien du club de celui-ci (#1153).
    """
    if not athlete_ids:
        return {}
    rows = db.execute(
        select(Participation.athlete_id, Participation.club, func.max(Course.event_date))
        .join(Course, Course.id == Participation.course_id)
        .where(
            Participation.athlete_id.in_(set(athlete_ids)),
            Course.event_date.is_not(None),
            validated_clause(Participation.is_pending_validation),
            ~exists().where(ParticipationTeammate.participation_id == Participation.id),
        )
        .group_by(Participation.athlete_id, Participation.club)
    )
    latest: dict[int, date] = {}
    for athlete_id, club, event_date in rows:
        # Filtered here, SQL cannot tell a label that names no club (#2164).
        if not is_placeholder_club(club):
            latest[athlete_id] = max(event_date, latest.get(athlete_id, event_date))
    return latest


def club_is_current(event_date: date | None, latest_club_date: date | None) -> bool:
    """Vrai si le club annoncé par une épreuve du `event_date` devient le club actuel.

    Il faut que l'épreuve soit au moins aussi récente que la dernière épreuve
    datée déjà connue avec un club : sinon réimporter une vieille course
    ramènerait le club de l'époque (#965). Une épreuve sans date ne prouve
    rien, elle ne l'emporte que faute de club daté.
    """
    if latest_club_date is None:
        return True
    return event_date is not None and event_date >= latest_club_date


def resolve(
    db: Session,
    *,
    nom: str,
    prenom: str = "",
    gender: str = "",
    birth_date: date | None = None,
    club: str | None = None,
    update_existing_club: bool = True,
    event_date: date | None = None,
) -> tuple[Athlete, bool]:
    """Retourne (athlète, créé) : `créé` est True si la ligne vient d'être créée.

    `event_date` est la date de l'épreuve qui annonce `club` (`club_is_current`).

    `update_existing_club=False` : `club` ne sert qu'à une fiche neuve. Une
    déclaration en quarantaine ne doit pas réécrire la fiche d'un membre (#915).

    Le repli de réconciliation distingue un **renommage** (cible créée) d'une
    **fusion** (cible préexistante) ; ce drapeau est la seule information qui les
    sépare. `get_or_create` reste le point d'entrée quand le drapeau n'importe pas.
    """
    existing = get_by_identity_keys(db, nom, prenom)
    if existing:
        # Met à jour le club courant si l'épreuve n'est pas plus ancienne que
        # le dernier club connu (#965), et jamais si un humain l'a corrigé : une
        # correction manuelle prime sur tout import ultérieur (#439).
        if (
            update_existing_club and club and existing.club != club and not existing.club_locked
            and club_is_current(event_date, latest_club_dates(db, [existing.id]).get(existing.id))
        ):
            existing.club = club
        # Complète un sexe absent de la première source, sans jamais l'écraser (#964).
        if gender and not existing.gender:
            existing.gender = gender
        return existing, False

    athlete = Athlete(
        nom=(nom or "").strip(),
        prenom=(prenom or "").strip(),
        gender=gender or "",
        birth_date=birth_date,
        club=club,
    )
    # Hors du `try` : une autre violation en attente ne doit pas passer pour ce doublon.
    db.flush()
    try:
        with db.begin_nested():
            db.add(athlete)
            db.flush()  # peuple athlete.id sans commit (la transaction est gérée par le service)
    except IntegrityError:
        # Créée entre la lecture et l'insertion par une autre transaction.
        existing = get_by_identity_keys(db, nom, prenom)
        if existing is None:
            raise
        return existing, False
    return athlete, True


def get_or_create(
    db: Session,
    *,
    nom: str,
    prenom: str = "",
    gender: str = "",
    birth_date: date | None = None,
    club: str | None = None,
) -> Athlete:
    """Retourne l'athlète existant (dédoublonné) ou en crée un nouveau (flush pour l'id)."""
    athlete, _ = resolve(
        db, nom=nom, prenom=prenom, gender=gender, birth_date=birth_date, club=club
    )
    return athlete


# Un temps vide ou `00:00:00` vaut temps absent — sémantique partagée avec le front.
MISSING_TIME = or_(
    Participation.total_time.is_(None),
    Participation.total_time == "",
    Participation.total_time == "00:00:00",
)


def _club_record(seasons: Collection[int] = ()) -> ColumnElement[bool]:
    """Une fiche du club : son club de fiche, ou une licence rattachée pour l'une
    des `seasons`, n'importe laquelle si vide (#1231). Une ville lue en colonne
    club par une source ne retire pas un licencié des listes du club."""
    return or_(tcn_clause(Athlete.club), linked_member(Athlete.id, seasons=seasons))


def search(
    db: Session,
    *,
    name: str | None = None,
    club_only: bool = False,
    page: int = 1,
    page_size: int = 50,
    hide_pending_only: bool,
) -> list[Athlete]:
    q = db.query(Athlete)
    if name:
        q = q.filter(name_filter(name))
    if club_only:
        q = q.filter(_club_record())
    if hide_pending_only:
        q = q.filter(~pending_only(Athlete.id))
    offset = (page - 1) * page_size
    return q.order_by(Athlete.nom, Athlete.prenom).offset(offset).limit(page_size).all()


def search_admin(
    db: Session,
    *,
    search: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> list[tuple[Athlete, int]]:
    """Recherche **réservée** : identité complète et nombre de résultats (#117, FR-024).

    Ce que `search()` ne rend pas et qui manque ici : la **date de naissance** et
    le compte de participations. Sur nom + prénom + club seuls, deux vrais
    homonymes du même club sont indiscernables — et le geste censé résorber un
    doublon fusionnerait deux personnes distinctes, sans annulation possible.

    La date de naissance est une donnée personnelle : cette fonction n'a qu'un
    appelant, une route gardée par `athletes:read` (FR-025). La lecture publique
    (`search`) ne l'expose pas et ne doit pas l'exposer.
    """
    credit_rows = credits()
    result_count = func.count(credit_rows.c.participation_id)
    query = (
        db.query(Athlete, result_count)
        .outerjoin(credit_rows, credit_rows.c.athlete_id == Athlete.id)
        .group_by(Athlete.id)
    )
    if search:
        query = query.filter(name_filter(search))
    offset = (page - 1) * page_size
    rows = (
        query.order_by(Athlete.nom, Athlete.prenom).offset(offset).limit(page_size).all()
    )
    return [(athlete, participation_count) for athlete, participation_count in rows]


def credits(*criteria: ColumnElement[bool], athlete_ids: Collection[int] | None = None):
    """Couples `(participation_id, athlete_id)` : chaque athlète à qui un résultat revient.

    Le porteur (`Participation.athlete_id`) d'un résultat sans équipiers, ou
    chacun des équipiers d'un relais attribué (#894), porteur compris : aucun
    couple n'est donc compté deux fois.

    `criteria` (sur `Participation`) et `athlete_ids` filtrent **dans chaque
    branche** : PostgreSQL ne descend pas ces filtres de la requête englobante à
    travers l'anti-jointure, et lirait toute la table (#2270).
    """
    without_teammates = select(
        Participation.id.label("participation_id"),
        Participation.athlete_id.label("athlete_id"),
    ).where(~_has_teammates(Participation.id), *criteria)
    teammates = select(
        ParticipationTeammate.participation_id.label("participation_id"),
        ParticipationTeammate.athlete_id.label("athlete_id"),
    )
    if criteria:
        teammates = teammates.join(
            Participation, Participation.id == ParticipationTeammate.participation_id
        ).where(*criteria)
    if athlete_ids is not None:
        without_teammates = without_teammates.where(Participation.athlete_id.in_(athlete_ids))
        teammates = teammates.where(ParticipationTeammate.athlete_id.in_(athlete_ids))
    return union_all(without_teammates, teammates).subquery("credits")


def referenced_outside_results(athlete_id, *, volunteering: str | None = None, challenges: bool = True):
    """Vrai si la fiche `athlete_id` est référencée hors des résultats (#901).

    Bénévolats, validations de saison et comptes liés pointent vers
    `athletes.id` sans `ondelete` : une telle fiche n'est pas orpheline, même
    sans participation, et la supprimer lèverait une `ForeignKeyViolation` en
    PostgreSQL (invisible en SQLite, où les FK sont inertes). Les lignes
    Challenge aussi (#1008) : un cumul n'est pas une participation, mais il
    désigne la fiche (FK `RESTRICT`).

    `volunteering` ne compte que les bénévolats de ce statut (#1615).
    `challenges=False` pour les purges totales, qui les vident avant les fiches.
    """
    volunteer = [VolunteerAction.athlete_id == athlete_id]
    if volunteering:
        volunteer.append(VolunteerAction.status == volunteering)
    return or_(
        exists().where(*volunteer),
        exists().where(SeasonValidation.athlete_id == athlete_id),
        exists().where(User.athlete_id == athlete_id),
        *([exists().where(ChallengeResult.athlete_id == athlete_id)] if challenges else []),
    )


def _held_by_links(athlete_id):
    """Variante, demande de rattachement, club confirmé ou licencié rattaché (#1970)."""
    return or_(
        exists().where(AthleteAlias.athlete_id == athlete_id),
        exists().where(AthleteClaim.athlete_id == athlete_id),
        exists().where(AthleteKnownClub.athlete_id == athlete_id),
        exists().where(ClubMember.athlete_id == athlete_id),
    )


def kept_without_results(athlete_id, *, challenges: bool = True):
    """Vrai si la fiche `athlete_id` se conserve une fois sans résultat (#1970).

    S'ajoutent à `referenced_outside_results` la variante issue d'une fusion, la
    demande de rattachement, le club confirmé et le licencié rattaché : les trois
    premiers partiraient en cascade, le dernier serait vidé. Ils conservent la
    fiche sans la rendre publique (`pending_only`). Une paire ou un cas jugé
    (`ignored_athlete_pairs`, `ignored_identity_cases`) ne retient pas la fiche :
    au pire, un humain revoit la question.
    """
    return or_(
        referenced_outside_results(athlete_id, challenges=challenges),
        _held_by_links(athlete_id),
    )


def only_on_course(db: Session, course_id: int) -> list[int]:
    """Les athlètes dont **toutes** les participations sont sur cette épreuve (#117).

    Autrement dit : ceux que sa suppression laisserait sans aucun résultat, et
    que la purge de FR-022 emportera (une fiche conservée sans résultat, cf.
    `kept_without_results`, n'en est donc pas). Un coureur présent aussi ailleurs n'est pas
    de la liste — « inscrit à cette épreuve » et « n'a que cette épreuve » sont
    deux ensembles différents, et c'est le second que la modale annonce.

    **Lecture pure** : elle chiffre l'impact avant le geste, elle ne prépare rien.

    Même définition du crédit que `credits()`, mais écrite par épreuve : les
    crédits des autres épreuves ne sont sondés que par `NOT EXISTS`, sur les
    index `athlete_id`, sans jamais quitter la base (#1581).
    """
    entrants = union(
        select(Participation.athlete_id.label("athlete_id")).where(
            Participation.course_id == course_id, ~_has_teammates(Participation.id)
        ),
        select(ParticipationTeammate.athlete_id)
        .join(Participation, Participation.id == ParticipationTeammate.participation_id)
        .where(Participation.course_id == course_id),
    ).subquery("entrants")
    athlete_id = entrants.c.athlete_id
    elsewhere = Participation.course_id != course_id
    credited_elsewhere = or_(
        exists().where(
            Participation.athlete_id == athlete_id,
            elsewhere,
            ~_has_teammates(Participation.id),
        ),
        exists().where(
            ParticipationTeammate.athlete_id == athlete_id,
            Participation.id == ParticipationTeammate.participation_id,
            elsewhere,
        ),
    )
    query = (
        select(athlete_id)
        .where(~credited_elsewhere, ~kept_without_results(athlete_id))
        .order_by(athlete_id)
    )
    return list(db.scalars(query))


def _has_teammates(participation_id):
    teammate = aliased(ParticipationTeammate)
    return exists().where(teammate.participation_id == participation_id)


def release_emptied(db: Session, athlete_ids: list[int]) -> list[int]:
    """Parmi `athlete_ids`, les fiches qu'aucun résultat ne porte plus. Rend leurs ids.

    Celles que rien du club ne désigne (compte, demande, licencié, bénévolat,
    validation de saison, ligne Challenge) perdent leurs variantes et clubs
    confirmés, qui ne doivent pas retenir un nom anonymisé (#1906).
    """
    if not athlete_ids:
        return []
    emptied = list(db.scalars(
        select(Athlete.id).where(
            Athlete.id.in_(athlete_ids),
            ~exists().where(Participation.athlete_id == Athlete.id),
            ~exists().where(ParticipationTeammate.athlete_id == Athlete.id),
        )
    ))
    released = list(db.scalars(
        select(Athlete.id).where(
            Athlete.id.in_(emptied),
            ~referenced_outside_results(Athlete.id),
            ~exists().where(AthleteClaim.athlete_id == Athlete.id),
            ~exists().where(ClubMember.athlete_id == Athlete.id),
        )
    ))
    if released:
        db.execute(sql_delete(AthleteAlias).where(AthleteAlias.athlete_id.in_(released)))
        db.execute(sql_delete(AthleteKnownClub).where(AthleteKnownClub.athlete_id.in_(released)))
    return emptied


def left_without_results(db: Session, athlete_ids: set[int], gone: set[int]) -> tuple[set[int], set[int]]:
    """Parmi ces fiches, celles qui n'auraient plus ni résultat ni relais une fois les résultats
    `gone` partis : `(purgées, gardées pour une donnée rattachée, #901, #1970)`."""
    if not athlete_ids:
        return set(), set()
    rows = db.execute(
        select(Athlete.id, kept_without_results(Athlete.id)).where(
            Athlete.id.in_(athlete_ids),
            ~exists().where(Participation.athlete_id == Athlete.id, Participation.id.not_in(gone)),
            ~exists().where(
                ParticipationTeammate.athlete_id == Athlete.id,
                ParticipationTeammate.participation_id.not_in(gone),
            ),
        )
    ).all()
    return {i for i, kept in rows if not kept}, {i for i, kept in rows if kept}


def alias_keys(db: Session, athlete_id: int) -> set[str]:
    """Variantes connues d'une fiche, en `<nom>|<prénom>`."""
    rows = db.execute(
        select(AthleteAlias.last_name_key, AthleteAlias.first_name_key).where(AthleteAlias.athlete_id == athlete_id)
    )
    return {f"{last}|{first}" for last, first in rows}


def delete_orphans_among(db: Session, athlete_ids: list[int] | None = None) -> list[int]:
    """Supprime les athlètes sans participation, **parmi** `athlete_ids`. Rend les ids supprimés.

    Une fiche que `kept_without_results` retient (#901, #1970) est **conservée** :
    elle n'est pas orpheline.

    **`None` et `[]` ne veulent pas dire la même chose**, et la nuance porte tout
    l'intérêt de la fonction : `None` ne restreint rien (le balayage complet
    qu'appelle `delete_orphans`), `[]` désigne un ensemble vide de candidats et
    n'emporte donc personne. Les confondre ferait qu'une suppression d'épreuve
    sans orphelin purgerait tous les orphelins préexistants de la base — hors du
    périmètre du geste, et invisible au journal (#117, FR-013).
    """
    if athlete_ids is not None and not athlete_ids:
        return []
    # Un équipier de relais (#894) n'est référencé que par la liaison : il n'est
    # pas orphelin pour autant.
    query = (
        db.query(Athlete.id)
        .outerjoin(Participation, Participation.athlete_id == Athlete.id)
        .filter(Participation.id.is_(None))
        .filter(~exists().where(ParticipationTeammate.athlete_id == Athlete.id))
        .filter(~kept_without_results(Athlete.id))
    )
    if athlete_ids is not None:
        query = query.filter(Athlete.id.in_(athlete_ids))
    orphan_ids = [athlete_id for (athlete_id,) in query.all()]
    if not orphan_ids:
        return []
    # Le DELETE revérifie l'absence de participation : un import concurrent a
    # pu en insérer une entre les deux requêtes (#1100). "fetch" purge
    # l'identity map pour que get() retombe à None après suppression.
    deleted_ids = [
        athlete_id
        for (athlete_id,) in db.query(Athlete.id)
        .filter(Athlete.id.in_(orphan_ids))
        .filter(~exists().where(Participation.athlete_id == Athlete.id))
        .filter(~exists().where(ParticipationTeammate.athlete_id == Athlete.id))
        .all()
    ]
    if not deleted_ids:
        return []
    db.query(Athlete).filter(
        Athlete.id.in_(deleted_ids),
        ~exists().where(Participation.athlete_id == Athlete.id),
        ~exists().where(ParticipationTeammate.athlete_id == Athlete.id),
    ).delete(synchronize_session="fetch")
    return deleted_ids


def delete_orphans(db: Session) -> int:
    """Balaie **toute** la base et rend le nombre d'athlètes supprimés.

    Deux appelants : `rescrape_service`, **une fois** en fin de batch (jamais
    par épreuve, car un orphelin après l'épreuve A peut être ré-attaché par
    l'épreuve B), qui sérialise son entier dans `orphans_removed` ; et la
    commande `purge-orphans`, lancée par le passage planifié (#1271).
    """
    return len(delete_orphans_among(db))


def delete_unreferenced(db: Session) -> int:
    """Supprime tous les athlètes que rien ne référence hors des résultats (#384, #994).

    Appelée par `wipe_all_participations` et `wipe_all_courses`, toujours
    **après** avoir vidé `participations` : chaque athlète est alors sans
    résultat, et seules restent les fiches que `kept_without_results` retient.
    `DELETE` ensembliste à `NOT EXISTS`
    corrélés, sans liste d'ids : il ne bute pas sur le plafond PostgreSQL de
    65535 paramètres liés que franchirait `delete_orphans_among` sur une base de
    cette taille.
    """
    deleted = (
        db.query(Athlete)
        .filter(~kept_without_results(Athlete.id))
        .delete(synchronize_session=False)
    )
    db.flush()
    return deleted


def count_all(db: Session) -> int:
    """Nombre total de fiches coureur en base (#384)."""
    return db.query(func.count(Athlete.id)).scalar() or 0


def count_unreferenced(db: Session) -> int:
    """Nombre de fiches que `delete_unreferenced` purgerait une fois `participations` vidée.

    Sert à chiffrer l'impact d'une purge totale **avant** de la commettre : même
    prédicat que la purge, qui a vidé les Challenges quand elle l'applique.
    """
    return (
        db.query(func.count(Athlete.id))
        .filter(~kept_without_results(Athlete.id, challenges=False))
        .scalar()
        or 0
    )


def list_with_season_participation_count(
    db: Session,
    *,
    seasons: list[int],
    club_only: bool = False,
    federal_only: bool = False,
    q: str | None = None,
) -> list[tuple[Athlete, int, int, int, int]]:
    """Athlètes avec ≥1 participation sur `seasons`, et quatre compteurs distincts (#274, #709, #1542).

    Jointure **interne** (à la différence de `search_admin`, qui veut voir les
    athlètes à 0) : c'est elle qui exclut les athlètes sans participation sur le
    filtre demandé. `seasons` vide = pas de restriction de date (Principe V —
    neutralité par défaut), comme `season_clause` de `participation_repository`,
    réutilisée ici plutôt que recopiée. `federal_only` (#382) suit le même
    défaut neutre et la même liste d'exclusion que les fonctions `stats_*` de
    `club_stats_repository` (#76, #580) — `Course` est déjà jointe sans
    condition ici, contrairement à elles.

    **`club_only` sélectionne le roster sur `Athlete.club`, pas
    `Participation.club`** (#709, research.md D1) : deux fournisseurs ne
    publient jamais l'affiliation club sur la ligne de résultat, et le
    critère précédent (`tcn_clause(Participation.club)`) excluait de la liste
    un membre confirmé du club faute d'affiliation publiée *sur cette
    saison* — pas seulement le sous-comptait. Une licence rattachée pour l'une
    des `seasons` suffit aussi (`_club_record`, #1231).

    Trois agrégats indépendants sur les mêmes lignes jointes (research.md D2),
    chacun nommé pour ce qu'il compte : `total_count` (toute participation de
    la saison, validée ou non — identique à `list_for_athlete`, FR-001),
    `validated_count` (validées **et** statut `finisher`, FR-002),
    `club_affiliated_count` (idem **et** affiliées au club sur la ligne de
    résultat — comportement historique de cette fonction avant #709, conservé
    à l'identique, FR-003). Le filtre `finisher` (#845) évite qu'un DNS validé
    par un bénévole compte comme participation active — même règle que
    `admin_actions.season_quota`, à garder synchronisées si l'une des deux
    change.

    `federal_validated_count` (#1542) compte comme `validated_count`, restreint
    aux disciplines fédérales **quel que soit `federal_only`** : c'est l'assiette
    du barème (`admin_actions.season_quota`), que le toggle de disciplines de
    la page ne doit pas déplacer.
    """
    # Import local : participation_repository importe name_filter d'ici depuis
    # #357, un import en tête de module créerait un cycle.
    from app.repositories.participation_repository import season_clause

    is_validated = and_(
        validated_clause(Participation.is_pending_validation),
        func.lower(Participation.status) == STATUS_FINISHER,
    )
    total = func.count(Participation.id)
    validated_count = func.sum(case((is_validated, 1), else_=0))
    club_affiliated_count = func.sum(
        case((and_(is_validated, Participation.counts_for_tcn.is_(True)), 1), else_=0)
    )
    federal_validated_count = func.sum(
        case((and_(is_validated, federal_clause(Course.event_type)), 1), else_=0)
    )
    # Ids lus d'abord : en sous-requête, le test du club serait rejoué sur chaque participation.
    club_ids = db.scalars(select(Athlete.id).where(_club_record(seasons))).all() if club_only else None
    credit_rows = credits(athlete_ids=club_ids)
    query = (
        db.query(Athlete, total, validated_count, club_affiliated_count, federal_validated_count)
        .join(credit_rows, credit_rows.c.athlete_id == Athlete.id)
        .join(Participation, Participation.id == credit_rows.c.participation_id)
        .join(Course, Participation.course_id == Course.id)
        .group_by(Athlete.id)
    )
    if q and q.strip():
        query = query.filter(name_filter(q))
    if seasons:
        query = query.filter(season_clause(seasons))
    if federal_only:
        query = query.filter(federal_clause(Course.event_type))
    # Nom vide (import mal renseigné) en fin de tri, pas en tête (Edge Cases du spec) :
    # sans ce `case`, une chaîne vide précède tout nom non vide en tri lexicographique.
    empty_name_last = case((Athlete.nom == "", 1), else_=0)
    rows = query.order_by(empty_name_last, Athlete.nom, Athlete.prenom).all()
    return [
        (athlete, int(total_n), int(validated_n), int(affiliated_n), int(federal_n))
        for athlete, total_n, validated_n, affiliated_n, federal_n in rows
    ]


def update_identity(db: Session, athlete: Athlete, **fields) -> Athlete:
    """Écrit les champs d'identité fournis. **Ne vérifie pas l'unicité** — c'est
    le service qui la contrôle par lecture préalable, pour pouvoir nommer la
    fiche en conflit (#117, FR-005)."""
    for field_name, value in fields.items():
        setattr(athlete, field_name, value)
    db.flush()
    return athlete


def _relevance_rank(term: str):
    """Palier de pertinence pour `search_by_relevance` (#484) : 0 = préfixe
    exact, 1 = début de mot après un espace ou un trait d'union, 2 = sous-chaîne
    (déjà tout ce que `name_filter` matchait, sans distinction).

    Combine les conditions sur `nom` et `prenom` en un seul `case()` — évite de
    calculer un rang par champ puis un `LEAST`, absent de SQLite (mesuré : voir
    le design). `min(rang_nom, rang_prenom)` équivaut à « le palier le plus bas
    est atteint si l'une des deux conditions du palier l'est ».
    """
    t = escape_like(deaccent(term).lower())
    last_name = func.unaccent(func.lower(Athlete.nom))
    first_name = func.unaccent(func.lower(Athlete.prenom))
    prefix = or_(last_name.like(f"{t}%", escape="\\"), first_name.like(f"{t}%", escape="\\"))
    word_start = or_(
        last_name.like(f"% {t}%", escape="\\"),
        last_name.like(f"%-{t}%", escape="\\"),
        first_name.like(f"% {t}%", escape="\\"),
        first_name.like(f"%-{t}%", escape="\\"),
    )
    return case((prefix, 0), (word_start, 1), else_=2)


def _no_person_clause() -> ColumnElement[bool]:
    return or_(
        Athlete.last_name_key.is_(None),  # sans nom : ni lettre ni chiffre
        and_(Athlete.prenom == "", Athlete.nom.startswith(ANONYMOUS_PREFIX, autoescape=True)),
        *(
            func.upper(name).startswith(UNMATCHED_PREFIX, autoescape=True)
            for name in (Athlete.nom, Athlete.prenom)
        ),
    )


def stands_for_no_person(db: Session, athlete_id: int) -> bool:
    """Résultat masqué, dossard que la source n'a rattaché à personne (#2092) ou fiche sans nom."""
    return db.scalar(select(Athlete.id).where(Athlete.id == athlete_id, _no_person_clause())) is not None


def search_by_relevance(
    db: Session, *, term: str, hide_pending_only: bool, club_only: bool = False, limit: int = 12
) -> list[tuple[Athlete, int]]:
    """Classement pour la palette `⌘K` (#484, NAV-8) : pertinence puis volume.

    À la différence de `search`/`search_admin` (ordonnées `nom, prenom`), le
    tri ici est `_relevance_rank` puis le nombre de participations décroissant
    — le volume ne départage plus qu'à l'intérieur d'un même palier de
    pertinence, jamais entre deux paliers différents.

    `validated_clause` (#562) exclut les résultats en attente du **compte**,
    sans faire disparaître l'athlète : un athlète dont l'unique participation
    est pendante reste dans la palette à 0 résultat validé.

    Les fiches qui ne désignent personne (résultat masqué, ligne publiée sans nom)
    n'y sortent pas (#2092) ; `search` et `search_admin` les trouvent toujours.

    Le compte est une sous-requête corrélée à chaque athlète trouvé, pas une
    jointure sur `credits()` : PostgreSQL ne restreint pas cette union aux
    athlètes du nom et la matérialiserait en entier à chaque frappe (#1392).
    Même forme que `participation_repository.carried_by` (non importable ici,
    l'import serait circulaire) : le porteur d'un relais figure parmi ses
    équipiers, l'`IN` ne le compte qu'une fois.
    """
    direct = aliased(Participation)
    result_count = (
        select(func.count(Participation.id))
        .where(
            Participation.id.in_(
                union_all(
                    # Les membres d'une union ne se corrèlent pas d'eux-mêmes.
                    select(direct.id)
                    .where(direct.athlete_id == Athlete.id)
                    .correlate(Athlete),
                    select(ParticipationTeammate.participation_id)
                    .where(ParticipationTeammate.athlete_id == Athlete.id)
                    .correlate(Athlete),
                )
            ),
            validated_clause(Participation.is_pending_validation),
        )
        .scalar_subquery()
    )
    relevance = _relevance_rank(term)
    query = db.query(Athlete, result_count).filter(name_filter(term), ~_no_person_clause())
    if club_only:
        query = query.filter(_club_record())
    if hide_pending_only:
        query = query.filter(~pending_only(Athlete.id))
    return (
        query.order_by(relevance, result_count.desc(), Athlete.nom, Athlete.prenom)
        .limit(limit)
        .all()
    )


def _season_clause(seasons: list[int]):
    # Import local : participation_repository importe name_filter d'ici (cycle en tête de module).
    from app.repositories.participation_repository import season_clause

    return season_clause(seasons)


def _club_roster_query(
    db: Session, *, federal_only: bool, seasons: list[int] | None = None, gender: str | None = None
):
    """Bâtit la requête d'agrégation partagée par `club_roster` et `club_rank`
    (#641) : même tri, même filtrage, pour que le rang calculé au-delà de
    l'aperçu de 12 corresponde exactement à l'ordre affiché.
    """
    # Un podium de relais n'est pas un podium individuel (#894, FR-011) : le
    # relais compte dans le volume `total`, jamais dans les podiums.
    # Relais aussi quand seule l'épreuve est marquée (édition admin) : même
    # critère que `set_teammates`.
    individual = and_(Participation.is_relay.is_(False), Course.is_relay.is_(False))
    cond_overall = and_(individual, Participation.rank_overall.between(1, 3))
    # Même règle que le KPI et la liste des podiums (`core.gender`, #936).
    cond_gender = and_(individual, gender_podium_clause(Participation.rank_gender, Athlete.gender))
    cond_category = and_(individual, Participation.rank_category.between(1, 3))

    total = func.count(Participation.id)
    podiums = func.sum(case((or_(cond_overall, cond_gender, cond_category), 1), else_=0))
    podiums_overall = func.sum(case((cond_overall, 1), else_=0))
    podiums_gender = func.sum(case((cond_gender, 1), else_=0))
    podiums_category = func.sum(case((cond_category, 1), else_=0))

    credit_rows = credits(Participation.counts_for_tcn.is_(True))
    query = (
        db.query(Athlete, total, podiums, podiums_overall, podiums_gender, podiums_category)
        .join(credit_rows, credit_rows.c.athlete_id == Athlete.id)
        .join(Participation, Participation.id == credit_rows.c.participation_id)
        .join(Course, Participation.course_id == Course.id)
        .filter(validated_clause(Participation.is_pending_validation))
        .group_by(Athlete.id)
    )
    if federal_only:
        query = query.filter(federal_clause(Course.event_type))
    if seasons:
        query = query.filter(_season_clause(seasons))
    if gender:
        query = query.filter(Athlete.gender == gender)
    return query.order_by(total.desc(), podiums.desc(), Athlete.nom, Athlete.prenom), total, podiums


def club_roster(
    db: Session,
    *,
    federal_only: bool = False,
    limit: int = 12,
    seasons: list[int] | None = None,
    gender: str | None = None,
) -> list[tuple[Athlete, int, int, int, int, int]]:
    """Top athlètes du club par volume, podiums ventilés par portée (#581).

    Agrégation entièrement en SQL — aucune participation individuelle n'est
    chargée. `podiums` compte les participations avec au moins un podium
    (dédupliqué) ; `podiums_overall`/`gender`/`category` sont des compteurs
    indépendants, une même participation pouvant incrémenter les trois à la
    fois (cf. #488 côté front, comportement repris à l'identique).
    """
    query, _total, _podiums = _club_roster_query(db, federal_only=federal_only, seasons=seasons, gender=gender)
    return query.limit(limit).all()


def club_rank(
    db: Session,
    athlete_id: int,
    *,
    federal_only: bool = False,
    seasons: list[int] | None = None,
    gender: str | None = None,
) -> tuple[int, int] | None:
    """Rang (1-based) et taille du club, même ordre que `club_roster` (#641).

    Le rappel épinglé de `/club` (#504) a besoin du rang exact au-delà de
    l'aperçu de 12, sans dupliquer le tri ni charger de participation
    individuelle — `None` si l'athlète n'a aucune participation validée au
    club (absent du roster).
    """
    query, _total, _podiums = _club_roster_query(db, federal_only=federal_only, seasons=seasons, gender=gender)
    ids = [a.id for a, *_ in query.all()]
    if athlete_id not in ids:
        return None
    return ids.index(athlete_id) + 1, len(ids)


def club_composition(
    db: Session, *, federal_only: bool = False, seasons: list[int] | None = None, gender: str | None = None
) -> list[tuple[str, str | None]]:
    """Genre et catégorie d'âge du club entier, un couple par athlète (#642).

    `club_roster` plafonne à 12 (aperçu) ; ici il faut **tout le club**, mais
    sans charger chaque participation individuelle — seul le couple
    genre/catégorie compte. Le genre vient d'`Athlete` (fixe) ; la catégorie
    vient de la participation la plus **récente** (elle change de saison en
    saison), isolée par une fenêtre `row_number()` plutôt que de charger
    l'historique complet pour ne garder que son maximum côté Python — même
    sémantique que `buildRoster` (front, `lib/utils/club-aggregate.ts`).
    """
    recency_rank = (
        func.row_number()
        # `nullslast` : PostgreSQL range sinon une épreuve sans date en tête de
        # `DESC` ; `Participation.id` départage deux épreuves du même jour (#1051).
        .over(
            partition_by=Athlete.id,
            order_by=(Course.event_date.desc().nullslast(), Participation.id.desc()),
        )
        .label("rang_recence")
    )
    credit_rows = credits(Participation.counts_for_tcn.is_(True))
    ranked = (
        db.query(
            Athlete.gender.label("gender"),
            Participation.category.label("category"),
            recency_rank,
        )
        .join(credit_rows, credit_rows.c.athlete_id == Athlete.id)
        .join(Participation, Participation.id == credit_rows.c.participation_id)
        .join(Course, Participation.course_id == Course.id)
        .filter(validated_clause(Participation.is_pending_validation))
    )
    if federal_only:
        ranked = ranked.filter(federal_clause(Course.event_type))
    if seasons:
        ranked = ranked.filter(_season_clause(seasons))
    if gender:
        ranked = ranked.filter(Athlete.gender == gender)
    ranked = ranked.subquery()
    return (
        db.query(ranked.c.gender, ranked.c.category)
        .filter(ranked.c.rang_recence == 1)
        .all()
    )


# ── Fusion de deux fiches (#908) ─────────────────────────────────────────────


def lock_for_merge(db: Session, athlete_ids: Sequence[int]) -> dict[int, Athlete]:
    """Verrouille les fiches à fusionner (`FOR UPDATE`, ordre d'id) : un import qui
    les a résolues (`FOR KEY SHARE`) termine d'abord, et ses résultats suivent."""
    rows = (
        db.query(Athlete)
        .filter(Athlete.id.in_(set(athlete_ids)))
        .order_by(Athlete.id)
        .with_for_update()
        .populate_existing()
        .all()
    )
    return {athlete.id: athlete for athlete in rows}


def delete_by_id(db: Session, athlete_id: int) -> None:
    """Supprime une fiche sans passer par la cascade ORM de ses résultats, déjà repointés."""
    db.execute(sql_delete(Athlete).where(Athlete.id == athlete_id))


# ── Revue d'identité (#908, #967) ────────────────────────────────────────────


def club_records_with_two_bibs_on_a_race(db: Session) -> list[tuple[int, int]]:
    """`(athlete_id, course_id)` : une fiche portant deux dossards distincts sur une
    même épreuve individuelle, quand la fiche ou l'un de ces résultats relève du
    club. Deux lignes sans dossard ne comptent pas : rien ne prouve deux coureurs.
    Un dossard `DNS` sans temps ni rang non plus : une inscription refaite (#2154)."""
    never_started = and_(
        func.upper(func.coalesce(Participation.status, "")) == STATUS_DNS,
        Participation.rank_overall.is_(None),
        MISSING_TIME,
    )
    rows = db.execute(
        select(Athlete.id, Participation.course_id)
        .join(Course, Course.id == Participation.course_id)
        .join(Athlete, Athlete.id == Participation.athlete_id)
        .where(Course.is_relay.is_(False), Participation.is_relay.is_(False), ~never_started)
        # Grouper sur `Athlete.id` (clé primaire) laisse `_club_record` hors agrégat :
        # il ne s'évalue que sur les groupes candidats, pas sur chaque résultat.
        .group_by(Athlete.id, Participation.course_id)
        .having(
            func.count(func.distinct(Participation.bib_number)) > 1,
            or_(
                func.max(case((Participation.counts_for_tcn.is_(True), 1), else_=0)) == 1,
                _club_record(),
            ),
        )
    )
    return [tuple(row) for row in rows]


def club_related_ids(db: Session, athlete_ids: Collection[int]) -> set[int]:
    """Parmi `athlete_ids`, les fiches qui relèvent du club : la fiche ou l'un de ses résultats."""
    return set(db.scalars(
        select(Participation.athlete_id)
        .where(Participation.athlete_id.in_(athlete_ids), Participation.counts_for_tcn.is_(True))
        .distinct()
    )) | set(db.scalars(select(Athlete.id).where(Athlete.id.in_(athlete_ids), _club_record())))


def homonym_groups(db: Session) -> list[tuple[list[int], set[int]]]:
    """Les fiches d'une clé qui a des homonymes distingués, par groupe (rang croissant),
    avec celles du groupe qui relèvent du club (fiche ou l'un de ses résultats)."""
    keyed = (
        select(Athlete.last_name_key, Athlete.first_name_key)
        .where(Athlete.homonym_rank > 0)
        .distinct()
        .subquery()
    )
    members = db.execute(
        select(Athlete.id, Athlete.last_name_key, Athlete.first_name_key)
        .join(keyed, and_(
            keyed.c.last_name_key == Athlete.last_name_key, keyed.c.first_name_key == Athlete.first_name_key
        ))
        .order_by(Athlete.last_name_key, Athlete.first_name_key, Athlete.homonym_rank)
    ).all()
    if not members:
        return []
    touching = club_related_ids(db, [member.id for member in members])
    groups: dict[tuple[str, str], list[int]] = {}
    for member in members:
        groups.setdefault((member.last_name_key, member.first_name_key), []).append(member.id)
    return [(group, touching.intersection(group)) for group in groups.values()]


def _has_digit(*keys: str) -> bool:
    return any(character.isdigit() for key in keys for character in key)


def swapped_pairs(db: Session) -> list[tuple[int, int]]:
    """Paires de fiches principales dont le nom et le prénom sont inversés (#908).

    Une clé qui porte un chiffre (équipe numérotée, bouche-trou `?DOSSARD #n`,
    `Anonyme <épreuve>-<dossard>`) n'est pas une personne : la reprise les ignore,
    la revue aussi."""
    other = aliased(Athlete)
    rows = db.execute(
        select(Athlete.id, other.id, Athlete.last_name_key, Athlete.first_name_key)
        .join(other, and_(
            other.last_name_key == Athlete.first_name_key,
            other.first_name_key == Athlete.last_name_key,
            other.id > Athlete.id,
        ))
        .where(
            Athlete.homonym_rank == 0, other.homonym_rank == 0,
            Athlete.first_name_key != "", Athlete.first_name_key != Athlete.last_name_key,
        )
    )
    return [(first, second) for first, second, last, given in rows if not _has_digit(last, given)]


def concatenated_pairs(db: Session) -> list[tuple[int, int]]:
    """`(fiche découpée, fiche au nom complet sans prénom)` dont les clés se recouvrent (#908).

    Deux requêtes plutôt qu'un `OR` : chacune joint sur une égalité, que l'index
    d'expression de la concaténation sert (`ix_athletes_identity_last_first` et
    `_first_last`)."""
    whole = aliased(Athlete)
    pairs: set[tuple[int, int]] = set()
    for joined in (Athlete.last_name_key + Athlete.first_name_key, Athlete.first_name_key + Athlete.last_name_key):
        rows = db.execute(
            select(Athlete.id, whole.id, whole.last_name_key)
            .join(whole, whole.last_name_key == joined)
            .where(
                Athlete.homonym_rank == 0, whole.homonym_rank == 0,
                Athlete.first_name_key != "", whole.first_name_key == "",
            )
        )
        pairs.update((split, full) for split, full, key in rows if not _has_digit(key))
    return sorted(pairs)


def alias_collisions(db: Session) -> list[tuple[int, int]]:
    """`(fiche de la variante, fiche principale de la même clé)` : une fiche recréée
    sur une graphie qu'une fusion avait rattachée à une autre (#908)."""
    rows = db.execute(
        select(AthleteAlias.athlete_id, Athlete.id)
        .join(Athlete, and_(
            Athlete.last_name_key == AthleteAlias.last_name_key,
            Athlete.first_name_key == AthleteAlias.first_name_key,
        ))
        .where(Athlete.homonym_rank == 0, Athlete.id != AthleteAlias.athlete_id)
    )
    return [tuple(row) for row in rows]


class IdentityFacts(NamedTuple):
    """Ce qui décide d'une fusion, pour une fiche ou pour l'union de plusieurs."""
    courses: frozenset[int]
    individual_courses: frozenset[int]
    results: frozenset[int]
    accounts: int
    birth_dates: frozenset[date]
    carried: int
    team: bool
    no_person: bool
    #: A linked account, a claim or a volunteering declaration: what designates a person.
    designates: bool

    def __or__(self, other: "IdentityFacts") -> "IdentityFacts":
        return IdentityFacts(
            self.courses | other.courses, self.individual_courses | other.individual_courses,
            self.results | other.results, self.accounts + other.accounts,
            self.birth_dates | other.birth_dates, self.carried + other.carried,
            # Seules deux fiches de même nature fusionnent : la conservée donne la sienne.
            self.team, self.no_person, self.designates or other.designates,
        )


_NO_FACTS = IdentityFacts(frozenset(), frozenset(), frozenset(), 0, frozenset(), 0, False, False, False)
_FACTS_CHUNK = 5000


def identity_facts(db: Session, athlete_ids: Sequence[int]) -> dict[int, IdentityFacts]:
    """Pour chaque fiche, en quatre requêtes par tranche : ses épreuves et résultats
    (porteur ou équipier), ses épreuves individuelles, ses comptes, demandes et
    bénévolats, sa date de naissance, le nombre de résultats qu'elle porte, si c'est
    une équipe et si elle ne désigne personne."""
    ids = sorted(set(athlete_ids))
    facts: dict[int, IdentityFacts] = {}
    for start in range(0, len(ids), _FACTS_CHUNK):
        chunk = ids[start:start + _FACTS_CHUNK]
        individual = and_(Course.is_relay.is_(False), Participation.is_relay.is_(False))
        memberships = (
            select(Participation.id, Participation.course_id, Participation.athlete_id, individual, true())
            .join(Course, Course.id == Participation.course_id)
            .where(Participation.athlete_id.in_(chunk))
            .union_all(
                select(Participation.id, Participation.course_id, ParticipationTeammate.athlete_id, false(), false())
                .join(ParticipationTeammate, ParticipationTeammate.participation_id == Participation.id)
                .where(ParticipationTeammate.athlete_id.in_(chunk))
            )
        )
        courses: dict[int, set[int]] = {}
        individual_courses: dict[int, set[int]] = {}
        results: dict[int, set[int]] = {}
        carried: dict[int, int] = {}
        for participation_id, course_id, athlete_id, alone, carrier in db.execute(memberships):
            courses.setdefault(athlete_id, set()).add(course_id)
            results.setdefault(athlete_id, set()).add(participation_id)
            if alone:
                individual_courses.setdefault(athlete_id, set()).add(course_id)
            if carrier:
                carried[athlete_id] = carried.get(athlete_id, 0) + 1
        accounts = {
            athlete_id: count for athlete_id, count in db.execute(
                select(User.athlete_id, func.count()).where(User.athlete_id.in_(chunk)).group_by(User.athlete_id)
            )
        }
        declared = set(db.scalars(
            select(AthleteClaim.athlete_id).where(AthleteClaim.athlete_id.in_(chunk))
            .union(select(VolunteerAction.athlete_id).where(VolunteerAction.athlete_id.in_(chunk)))
        ))
        identities = select(
            Athlete.id, Athlete.birth_date, Athlete.nom, Athlete.prenom, _no_person_clause()
        ).where(Athlete.id.in_(chunk))
        for athlete_id, born, nom, prenom, no_person in db.execute(identities):
            facts[athlete_id] = IdentityFacts(
                frozenset(courses.get(athlete_id, ())), frozenset(individual_courses.get(athlete_id, ())),
                frozenset(results.get(athlete_id, ())), accounts.get(athlete_id, 0),
                frozenset({born} if born else ()), carried.get(athlete_id, 0), is_team_label(nom, prenom),
                bool(no_person), athlete_id in accounts or athlete_id in declared,
            )
    return facts


def merge_refusal(first: IdentityFacts, second: IdentityFacts) -> str | None:
    """Le refus que `athlete_merge.blocking_reason` prononcerait, `first` conservée."""
    if first.accounts and second.accounts:
        return "distinct_users"
    if first.individual_courses & second.individual_courses:
        return "same_course_bibs"
    if first.results & second.results:
        return "same_participation"
    if first.birth_dates and second.birth_dates and first.birth_dates != second.birth_dates:
        return "distinct_birth_dates"
    if first.team != second.team:
        return "team_and_person"
    if first.no_person and second.designates:
        return "no_person_kept"
    return None


class PairFacts(NamedTuple):
    shared_courses: list[int]
    refusal: str | None

    @property
    def blocked(self) -> bool:
        """Un refus autre qu'une épreuve commune (déjà lue dans `shared_courses`)."""
        return self.refusal in {
            "distinct_users", "same_participation", "distinct_birth_dates", "team_and_person", "no_person_kept",
        }


def pair_facts(db: Session, pairs: Sequence[tuple[int, int]]) -> dict[tuple[int, int], PairFacts]:
    """Pour chaque paire : les épreuves où les deux figurent (porteur ou équipier), et
    le refus que la fusion prononcerait dans un sens ou dans l'autre (`merge_refusal`)."""
    facts = identity_facts(db, [athlete_id for pair in pairs for athlete_id in pair])
    paired = {}
    for first, second in pairs:
        one, other = facts.get(first, _NO_FACTS), facts.get(second, _NO_FACTS)
        paired[(first, second)] = PairFacts(
            sorted(one.courses & other.courses), merge_refusal(one, other) or merge_refusal(other, one)
        )
    return paired


def review_details(db: Session, athlete_ids: Sequence[int]) -> tuple[dict[int, Athlete], list]:
    """Les fiches et tous leurs résultats, avec l'épreuve, en deux requêtes."""
    ids = set(athlete_ids)
    if not ids:
        return {}, []
    athletes = {athlete.id: athlete for athlete in db.query(Athlete).filter(Athlete.id.in_(ids))}
    results = db.execute(
        select(
            Participation.id, Participation.athlete_id, Participation.course_id, Participation.bib_number,
            Participation.category, Participation.total_time, Participation.is_relay, Participation.club,
            Course.name, Course.event_date, Course.is_relay.label("course_is_relay"),
        )
        .join(Course, Course.id == Participation.course_id)
        .where(Participation.athlete_id.in_(ids))
        # Sans date en tête, sur Postgres comme SQLite : jamais pris pour le dernier résultat.
        .order_by(Course.event_date.asc().nullsfirst(), Participation.id)
    ).all()
    return athletes, results


def with_results(db: Session, athlete_ids: Collection[int]) -> set[int]:
    """Parmi ces fiches, celles qui portent un résultat, seules ou en équipe."""
    credited = credits().c.athlete_id
    return set(db.scalars(select(credited).where(credited.in_(set(athlete_ids))).distinct()))


def member_record_ids(
    db: Session, athlete_ids: Collection[int] | None = None, *, individual_only: bool = False
) -> set[int]:
    """Les fiches de membre TCN (#1209) : un résultat qui compte pour le club, ou
    une licence rattachée. `None` : toutes les fiches.

    `individual_only` ne retient que les résultats individuels validés : un relais
    du club peut être porté par un équipier d'un autre club."""
    counted = select(Participation.athlete_id).where(Participation.counts_for_tcn.is_(True))
    if individual_only:
        counted = counted.join(Course, Course.id == Participation.course_id).where(
            Participation.is_relay.is_(False),
            Course.is_relay.is_(False),
            ~Participation.teammate_links.any(),
            validated_clause(Participation.is_pending_validation),
        )
    licensed = select(ClubMember.athlete_id).where(
        ClubMember.athlete_id.is_not(None), ClubMember.link_status.in_(LINKED)
    )
    if athlete_ids is not None:
        ids = set(athlete_ids)
        if not ids:
            return set()
        counted = counted.where(Participation.athlete_id.in_(ids))
        licensed = licensed.where(ClubMember.athlete_id.in_(ids))
    return set(db.scalars(counted.distinct())) | set(db.scalars(licensed.distinct()))


def club_labels_by_athlete(
    db: Session, athlete_ids: Collection[int] | None = None, *, exclude_participation_id: int | None = None
) -> dict[int, dict[str, int]]:
    """Libellé de club → nombre de résultats individuels validés, par fiche (#1209).

    `None` borne la lecture aux fiches qui portent au moins deux libellés
    normalisés distincts : la revue `multi_club` n'a pas à charger les autres."""
    individual = (
        Participation.club.is_not(None),
        Participation.is_relay.is_(False),
        Course.is_relay.is_(False),
        validated_clause(Participation.is_pending_validation),
    )
    query = (
        select(Participation.athlete_id, Participation.club, func.count(Participation.id))
        .join(Course, Course.id == Participation.course_id)
        .where(*individual)
        .group_by(Participation.athlete_id, Participation.club)
    )
    if athlete_ids is not None:
        ids = set(athlete_ids)
        if not ids:
            return {}
        query = query.where(Participation.athlete_id.in_(ids))
        if exclude_participation_id is not None:
            query = query.where(Participation.id != exclude_participation_id)
    else:
        several = (
            select(Participation.athlete_id)
            .join(Course, Course.id == Participation.course_id)
            .where(*individual)
            .group_by(Participation.athlete_id)
            .having(func.count(func.distinct(_normalize_sql(Participation.club))) > 1)
        )
        query = query.where(Participation.athlete_id.in_(several))
    labels: dict[int, dict[str, int]] = {}
    for athlete_id, club, results in db.execute(query):
        labels.setdefault(athlete_id, {})[club] = results
    return labels


def homonyms_of(db: Session, keys: Collection[IdentityKey]) -> dict[IdentityKey, list[Athlete]]:
    """Les homonymes distingués de chaque clé (rang ≥ 1), du plus ancien au plus
    récent, en une requête. Une clé sans homonyme est absente du résultat."""
    wanted = set(keys)
    if not wanted:
        return {}
    homonyms: dict[IdentityKey, list[Athlete]] = {}
    for athlete in db.scalars(
        select(Athlete)
        .where(tuple_(Athlete.last_name_key, Athlete.first_name_key).in_(wanted), Athlete.homonym_rank > 0)
        .order_by(Athlete.homonym_rank)
    ):
        homonyms.setdefault((athlete.last_name_key, athlete.first_name_key), []).append(athlete)
    return homonyms


def get_many(db: Session, athlete_ids: Sequence[int]) -> dict[int, Athlete]:
    ids = set(athlete_ids)
    if not ids:
        return {}
    return {athlete.id: athlete for athlete in db.query(Athlete).filter(Athlete.id.in_(ids))}


# ── Reprise des doublons existants (#906) ────────────────────────────────────


def comma_named(db: Session) -> list[Athlete]:
    """Les fiches dont le nom ou le prénom porte une virgule (« NOM, Prénom » mal découpé)."""
    return (
        db.query(Athlete)
        .filter(or_(Athlete.nom.contains(","), Athlete.prenom.contains(",")))
        .order_by(Athlete.id)
        .all()
    )


def homonyms_without_principal(db: Session) -> list[int]:
    """Les homonymes distingués dont la clé n'a plus de fiche principale."""
    principal = aliased(Athlete)
    return list(db.scalars(
        select(Athlete.id)
        .where(
            Athlete.homonym_rank > 0,
            ~exists().where(
                principal.last_name_key == Athlete.last_name_key,
                principal.first_name_key == Athlete.first_name_key,
                principal.homonym_rank == 0,
            ),
        )
        .order_by(Athlete.id)
    ))


def relay_only(db: Session, athlete_ids: Sequence[int]) -> set[int]:
    """Les fiches qui ne portent que des résultats de relais : des équipes, pas des personnes."""
    ids = set(athlete_ids)
    if not ids:
        return set()
    relay = or_(Course.is_relay.is_(True), Participation.is_relay.is_(True))
    rows = db.execute(
        select(Participation.athlete_id)
        .join(Course, Course.id == Participation.course_id)
        .where(Participation.athlete_id.in_(ids))
        .group_by(Participation.athlete_id)
        .having(func.min(case((relay, 1), else_=0)) == 1)
    )
    return {athlete_id for (athlete_id,) in rows}


def homonyms_with_their_principal(db: Session) -> list[tuple[int, int]]:
    """`(fiche principale, homonyme distingué)` de même clé, par homonyme croissant :
    les doublons rangés par la migration de #907, et les homonymes de #967."""
    principal = aliased(Athlete)
    rows = db.execute(
        select(principal.id, Athlete.id)
        .join(principal, and_(
            principal.last_name_key == Athlete.last_name_key,
            principal.first_name_key == Athlete.first_name_key,
            principal.homonym_rank == 0,
        ))
        .where(Athlete.homonym_rank > 0)
        .order_by(Athlete.id)
    )
    return [tuple(row) for row in rows]



def list_identities(db: Session) -> list[tuple[int, str, str]]:
    """`(id, nom, prenom)` de toutes les fiches : la clé d'opposition (#334) se calcule en Python."""
    return [tuple(row) for row in db.query(Athlete.id, Athlete.nom, Athlete.prenom)]


def delete(db: Session, athlete: Athlete) -> None:
    db.delete(athlete)
    db.flush()


def genderless_evidence(db: Session) -> list[tuple[int, str | None, dict | None]]:
    """`(athlete_id, catégorie, ligne brute)` des résultats portés par une fiche sans sexe (#1201)."""
    return (
        db.query(Participation.athlete_id, Participation.category, Participation.raw_data)
        .join(Athlete, Athlete.id == Participation.athlete_id)
        .filter(or_(Athlete.gender.is_(None), Athlete.gender == ""))
        .order_by(Participation.athlete_id, Participation.id)
        .all()
    )


def set_genders(db: Session, genders: dict[int, str]) -> None:
    """Pose le sexe de chaque fiche, en lot."""
    if genders:
        db.execute(
            update(Athlete),
            [{"id": athlete_id, "gender": gender} for athlete_id, gender in genders.items()],
        )
