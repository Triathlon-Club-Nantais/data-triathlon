"""La décision d'accès : qui porte quoi, et l'organisation garde-t-elle un admin.

**Elle relit la base à chaque appel, et ne met rien en cache** (FR-016). C'est
ce qui rend l'édition d'un rôle effective à la **requête suivante** de tous ses
porteurs, sans reconnexion — et ce qu'un cache, si petit soit-il, rendrait faux :
« c'est effectif tout de suite » deviendrait « au bout d'un moment ». Seule
nuance : `effective_permissions(attributions=…)` (#625) laisse un appelant qui a
déjà lu ces lignes **dans le même appel HTTP** les réutiliser plutôt que de les
relire une seconde fois — ce n'est pas un cache inter-requêtes, la donnée reste
un fetch tout frais de cette requête-ci, seulement partagé plutôt que dupliqué.
Voir sa docstring pour la borne exacte de cette exception.
"""
import logging
from contextlib import contextmanager
from datetime import date

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import permissions
from app.core.exceptions import DomainError, NotFoundError
from app.core.permissions import Permission
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.user import SYSTEM_USER_EMAIL, User
from app.models.user_role import UserRole
from app.repositories import (
    allowed_email_repository,
    role_repository,
    training_session_repository,
    user_repository,
    user_role_repository,
)
from app.services import audit

logger = logging.getLogger(__name__)


class UnknownPermissionError(DomainError):
    """Un code **soumis** n'est pas de l'inventaire."""

    status_code = 422
    message = "Ce pouvoir n'existe pas."


class NoOrganisationError(DomainError):
    status_code = 422
    message = "Aucune organisation n'existe."


def existing_organisation(db: Session, organisation_id: int | None) -> int:
    """Le club visé — celui demandé s'il existe, le seul en base sinon.

    **L'existence est vérifiée**, et ce n'est pas une précaution de style :
    `core/database.py` n'émet aucun `PRAGMA foreign_keys=ON`, donc un
    `organisation_id` fantaisiste passerait en SQLite (développement et toute la
    suite de tests) et lèverait une violation de clé étrangère non attrapée en
    PostgreSQL. Un chemin d'écriture exposé qui diverge entre les deux moteurs
    est le pire des trois états possibles. Partagé par les groupes et les rôles
    (#1096).

    Passe par `role_repository`, où vivent les accesseurs d'`Organisation`
    depuis #115. Les redéclarer ailleurs en ferait une seconde définition de
    « quel club » — exactement le genre de divergence que le dépôt paie
    ailleurs (`is_tcn`, #76).
    """
    if organisation_id is not None:
        if role_repository.get_organisation(db, organisation_id) is None:
            raise NoOrganisationError("Ce club n'existe pas.")
        return organisation_id

    organisation = role_repository.default_organisation(db)
    if organisation is None:
        raise NoOrganisationError()
    return organisation.id


class SlugTakenError(DomainError):
    status_code = 409
    message = "Un rôle porte déjà cet identifiant dans cette portée."


class SystemRoleError(DomainError):
    status_code = 409
    message = "Ce rôle est livré avec l'application et ne peut pas être supprimé."


class RoleInUseError(DomainError):
    status_code = 409
    message = "Ce rôle est encore porté. Retirez-le d'abord."


class RoleOutOfScopeError(DomainError):
    status_code = 422
    message = "Ce rôle est propre à une autre organisation."


class PrivilegeEscalationError(DomainError):
    """Nul n'accorde un pouvoir qu'il ne porte pas (FR-011).

    Le message ne nomme **pas** le pouvoir en cause, au même titre que le 403 de
    la garde (FR-019).
    """

    status_code = 403
    message = "Vous ne pouvez pas accorder un pouvoir que vous ne portez pas."


class SystemAccountRoleError(DomainError):
    """Le compte système des bénévoles ne se connecte jamais (#1112).

    Un rôle administrateur posé dessus satisferait l'invariant du dernier
    administrateur sans personne pour ouvrir le back-office.
    """

    status_code = 409
    message = "Le compte système des bénévoles ne peut porter aucun rôle."


class LastAdministratorError(DomainError):
    """L'état d'arrivée laisserait l'organisation sans administrateur (FR-032).

    409 et non 403 : l'appelant *est* administrateur, sa requête est bien
    formée, c'est le **résultat** qui est interdit.
    """

    status_code = 409
    message = "Cette opération laisserait l'installation sans aucun administrateur."


def _is_superuser(db: Session, user: User, organisation_id: int | None) -> bool:
    return any(
        attribution.role.is_superuser
        for attribution in user_role_repository.list_for_user(
            db, user.id, organisation_id=organisation_id
        )
    )


def effective_permissions(
    db: Session,
    user: User,
    *,
    organisation_id: int | None = None,
    attributions: list[UserRole] | None = None,
) -> frozenset[str]:
    """Les codes que cet utilisateur porte réellement — **union** de ses rôles.

    Deux bornes, et chacune est une décision :

    - **Un superutilisateur porte le catalogue**, ni plus ni moins. C'est cette
      égalité qui rend un code périmé retirable par tout le monde : s'il portait
      « tout », y compris l'inconnu, la non-amplification ne pourrait jamais
      autoriser sa purge (FR-011).
    - **Un code absent de l'inventaire n'accorde rien** (FR-042). Un pouvoir
      retiré par une livraison laisse des lignes inertes ; elles ne cassent rien
      et ne donnent rien.

    Un compte désactivé ne porte rien : la décision est aussi appelée hors HTTP
    (CLI), où aucune session ne l'a filtré en amont.

    `attributions`, si fourni, évite un second aller-retour DB — passer les
    lignes déjà chargées par l'appelant (#625 : `GET /auth/me` les tient déjà
    par `user.roles`) plutôt que de laisser cette fonction les relire.
    **Non revérifié contre `organisation_id`** : à l'appelant de garantir que
    les deux sont cohérents (les lignes fournies doivent déjà être celles que
    ce filtre aurait rendues), sans quoi le résultat porterait silencieusement
    sur la mauvaise portée.
    """
    if not user.is_active:
        return frozenset()
    if attributions is None:
        attributions = user_role_repository.list_for_user(
            db, user.id, organisation_id=organisation_id
        )
    if any(attribution.role.is_superuser for attribution in attributions):
        return permissions.CODES
    return frozenset(
        link.permission_code
        for attribution in attributions
        for link in attribution.role.permissions
        if permissions.is_known(link.permission_code)
    )


def has_permission(
    db: Session,
    user: User,
    code: Permission | str,
    *,
    organisation_id: int | None = None,
) -> bool:
    """Cet utilisateur porte-t-il ce pouvoir **précis** ?

    La question est posée dans ce sens et jamais « quels codes porte-t-il ? » :
    c'est ce qui rend les lignes périmées inertes par construction.

    Le court-circuit superutilisateur est **antérieur** à l'inventaire, et c'est
    la promesse de FR-014 : un pouvoir livré demain est franchi demain, sans
    migration ni recochage — même si le catalogue de ce processus l'ignore
    encore.

    Un seul appel à `list_for_user` (#625) : `_is_superuser` puis
    `effective_permissions` le relisaient chacun, jusqu'à trois appels pour une
    décision qui n'en réclame qu'un — `list_for_user` elle-même reste trois
    `SELECT` (`UserRole`, `Role`, `RolePermission` en `selectinload`), fixes
    quel que soit le nombre de rôles portés, jamais un par rôle.
    """
    if not user.is_active:
        return False
    attributions = user_role_repository.list_for_user(
        db, user.id, organisation_id=organisation_id
    )
    if any(attribution.role.is_superuser for attribution in attributions):
        return True
    return str(code) in effective_permissions(
        db, user, organisation_id=organisation_id, attributions=attributions
    )


def count_active_superusers(db: Session, organisation_id: int) -> int:
    """Combien de comptes actifs franchissent tout dans cette organisation."""
    return user_role_repository.count_active_superusers(db, organisation_id)


def is_superuser(db: Session, user: User, *, organisation_id: int | None = None) -> bool:
    """Ce compte franchit-il tout ? `is_superuser` ne se compose pas (FR-010)."""
    return user.is_active and _is_superuser(db, user, organisation_id)


# --- Composition des rôles (US3) --------------------------------------------


def _codes(role: Role) -> tuple[list[str], list[str]]:
    """Les codes du rôle, séparés en `(de l'inventaire, périmés)`."""
    held = sorted(link.permission_code for link in role.permissions)
    known = [code for code in held if permissions.is_known(code)]
    stale = [code for code in held if not permissions.is_known(code)]
    return known, stale


def role_view(db: Session, role: Role, *, holders: int | None = None) -> dict:
    """La forme rendue par l'API, `contracts/admin-api.md`.

    `holders`, si fourni, évite un `count_holders` par rôle (#625) — un appelant
    qui rend une **liste** de rôles le précalcule en une requête agrégée
    (`role_repository.count_holders_by_role`) plutôt que de laisser cette
    fonction interroger une fois par rôle.
    """
    known, stale = _codes(role)
    return {
        "id": role.id,
        "organisation_id": role.organisation_id,
        "slug": role.slug,
        "name": role.name,
        "description": role.description,
        "is_system": role.is_system,
        "is_superuser": role.is_superuser,
        "permissions": known,
        "stale_permissions": stale,
        "holders": holders if holders is not None else role_repository.count_holders(db, role.id),
    }


def _validate_submitted_codes(codes: list[str]) -> None:
    """Tout code **soumis** doit être de l'inventaire — 422 sinon.

    C'est le seul écrivain, et c'est pourquoi une clé étrangère ne protégerait
    rien : il valide déjà contre le catalogue.
    """
    unknown = sorted({code for code in codes if not permissions.is_known(code)})
    if unknown:
        raise UnknownPermissionError(
            f"Pouvoir inconnu : {', '.join(unknown)}."
        )


def assert_may_grant(
    db: Session, actor: User, codes: set[str], *, organisation_id: int | None = None
) -> None:
    """FR-011 — nul n'accorde ni ne retire un pouvoir qu'il ne porte pas lui-même.

    **L'intersection avec l'inventaire n'est pas une précaution, c'est la
    condition de réversibilité.** Sans elle, un code périmé — que personne ne
    porte, pas même un superutilisateur dont les pouvoirs effectifs *sont*
    l'inventaire — ne serait retirable par personne : le rôle qui en traîne un
    deviendrait immodifiable, et `is_system` ou attribué, indélébile. Un
    nettoyage de code ordinaire suffirait à geler un rôle définitivement.
    """
    requested = codes & permissions.CODES
    missing = requested - effective_permissions(
        db, actor, organisation_id=organisation_id
    )
    if missing:
        logger.warning(
            "Privilege escalation refused: user %s lacks %s",
            actor.id,
            ",".join(sorted(missing)),
        )
        raise PrivilegeEscalationError()


def assert_may_set_superuser(db: Session, actor: User, *, organisation_id=None) -> None:
    """FR-010 — `is_superuser` n'est posable **ni retirable** que par qui le porte."""
    if not is_superuser(db, actor, organisation_id=organisation_id):
        raise PrivilegeEscalationError(
            "Seul un administrateur peut poser ou retirer ce caractère."
        )


def assert_may_assign_roles(db: Session, actor: User) -> None:
    """`roles:assign` — **donner ou lever** un rôle, quel que soit le guichet.

    La non-amplification borne ce qu'on donne ; elle ne dit jamais qu'on a le
    droit de donner. Les deux ressources de #115 posaient la question par leur
    garde de route ; le choix d'un rôle initial (#239) se fait sur une route
    gardée par `allowed_emails:manage`, et sans ceci ce pouvoir unique — dont le
    plafond assumé était « fermer n'importe quel compte » — vaudrait aussi
    « distribuer des rôles à tout compte à naître ».

    Posée **avant** de résoudre le rôle : un identifiant inconnu doit rendre 403
    à qui n'attribue pas, jamais 404. Le couple 404/201 balaie sinon le
    catalogue des rôles pour qui n'a même pas `roles:read`.
    """
    if not has_permission(db, actor, permissions.P.ROLES_ASSIGN):
        logger.warning("Role assignment refused: user %s lacks roles:assign", actor.id)
        raise PrivilegeEscalationError("Vous ne pouvez pas attribuer de rôle.")


def assert_may_hand_over(db: Session, actor: User, role: Role) -> None:
    """Les deux contrôles que **tout** changement de mains d'un rôle doit passer.

    Un seul point d'entrée, et c'est le but : `grant_role`, `revoke_role` et le
    choix d'un rôle initial (#239) les portaient séparément, et le troisième
    chemin a été ajouté sans le second — la façon exacte dont ces règles se
    perdent. La prochaine façon de faire changer un rôle de mains appellera
    ceci, ou n'appellera rien du tout de visible.
    """
    known, _ = _codes(role)
    assert_may_grant(db, actor, set(known))
    assert_may_distribute_superuser(db, actor, role)


def assert_may_distribute_superuser(db: Session, actor: User, role: Role) -> None:
    """FR-010 au moment où le rôle **change de mains**, et pas seulement d'attributs.

    `assert_may_grant` ne compare que des codes, et le rôle `admin` semé n'en
    porte **aucun** : il atteint tout par `is_superuser` (migration
    `f6a7b8c9d0e1`). Un porteur de `roles:assign` franchissait donc un contrôle
    qui n'avait rien à comparer, et distribuait l'administration entière — à
    quiconque et à lui-même.

    Le retrait passe par la même garde : destituer un administrateur est un
    geste d'administrateur. L'invariant du dernier administrateur ne le
    couvrait pas — il garde le *dernier*, pas l'avant-dernier.

    Comme les deux appels de `assert_may_set_superuser` qu'elle prolonge, elle
    ne restreint pas la question à une organisation : le caractère
    superutilisateur y est déjà jugé sur l'ensemble des rôles portés.
    """
    if role.is_superuser:
        assert_may_set_superuser(db, actor)


def role_assignable_in(role: Role, organisation_id: int) -> bool:
    """FR-008 — un rôle propre à A n'est pas attribuable dans B.

    Prédicat **et** garde, parce que les deux appelants n'ont pas le même
    recours : l'attribution refuse en 422, l'application du rôle initial
    journalise et passe (personne, à la connexion, à qui rendre une erreur).
    Deux formulations de la règle divergeraient au premier ajustement.
    """
    return role.organisation_id is None or role.organisation_id == organisation_id


def assert_role_assignable_in(db: Session, role: Role, organisation_id: int) -> None:
    """FR-008, levée. Contrôle de **service** : la règle croise deux tables,
    aucun SQL portable ne l'exprime. Dit ici plutôt que de laisser croire à une
    contrainte."""
    if not role_assignable_in(role, organisation_id):
        raise RoleOutOfScopeError()


def assert_organisation_keeps_an_admin(db: Session, organisation_id: int) -> None:
    """L'invariant, jugé sur l'**état d'arrivée** — après `flush`, avant `commit`.

    On ne garde pas les *chemins* : retirer une attribution, supprimer un rôle,
    décocher `is_superuser`, désactiver un compte — et chaque nouvelle façon
    d'éditer les droits en ouvrira une cinquième. Une seule définition, et le
    cinquième chemin ajouté demain est couvert sans qu'on y pense (FR-032).

    À n'appeler **que** sur une organisation qui en avait un avant l'opération :
    voir `preserving_admins`.
    """
    if count_active_superusers(db, organisation_id) == 0:
        raise LastAdministratorError()


@contextmanager
def preserving_admins(db: Session, organisation_id: int | None = None):
    """Encadre une opération et refuse qu'elle **fasse perdre** le dernier admin.

    La nuance « faire perdre » n'est pas cosmétique : sur une installation neuve,
    personne n'est encore administrateur. Un invariant qui jugerait le seul état
    d'arrivée y refuserait *toute* opération — y compris celles qui n'ont aucun
    rapport avec les superutilisateurs — et l'installation serait figée avant
    même d'avoir servi. On compare donc avant et après.

    `organisation_id` à `None` couvre **toutes** les organisations : un rôle
    global est superutilisateur partout, le décocher ou le supprimer peut
    verrouiller un club autre que celui d'où l'on agit.
    """
    targets = (
        [organisation_id]
        if organisation_id is not None
        else [organisation.id for organisation in role_repository.list_organisations(db)]
    )
    before = {target: count_active_superusers(db, target) for target in targets}
    yield
    db.flush()
    for target, count in before.items():
        if count > 0:
            assert_organisation_keeps_an_admin(db, target)


def create_role(
    db: Session,
    actor: User,
    *,
    slug: str,
    name: str,
    description: str = "",
    organisation_id: int | None = None,
    codes: list[str],
    superuser: bool = False,
) -> Role:
    _validate_submitted_codes(codes)
    assert_may_grant(db, actor, set(codes))
    if superuser:
        assert_may_set_superuser(db, actor)
    if organisation_id is not None:
        existing_organisation(db, organisation_id)
    if role_repository.find_in_scope(
        db, slug=slug, organisation_id=organisation_id
    ) is not None:
        raise SlugTakenError()

    try:
        # **Le point de reprise entoure l'écriture**, et non un `flush`
        # d'après-coup : `role_repository.create` flushe lui-même, donc
        # l'`IntegrityError` était levée *avant* d'entrer dans ce `try` et
        # remontait nue — 500 au lieu du 409 promis. C'est l'index partiel
        # `WHERE organisation_id IS NULL` qui tranche ce que la lecture préalable
        # laisse passer sous concurrence, et il faut donc l'attraper là où il
        # parle. Le `SAVEPOINT` rattrape sans perdre la transaction, là où le
        # `db.rollback()` d'avant aurait emporté tout ce qui précédait.
        with db.begin_nested():
            role = role_repository.create(
                db,
                slug=slug,
                name=name,
                description=description,
                organisation_id=organisation_id,
                is_superuser=superuser,
            )
    except IntegrityError as collision:
        # Seule la collision d'unicité est un slug pris : une autre violation
        # remonte telle quelle plutôt que de se déguiser en 409 (#1096).
        if "unique" not in str(collision.orig).lower():
            raise
        raise SlugTakenError() from collision

    for code in dict.fromkeys(codes):
        role.permissions.append(RolePermission(permission_code=code))
    db.flush()

    logger.info(
        "Role created: actor=%s role=%s codes=%s superuser=%s",
        actor.id,
        role.slug,
        ",".join(sorted(codes)) or "-",
        superuser,
    )
    audit.record(
        db, actor.id, action="role.create", entity_type="role", entity_id=role.id,
        payload={
            "slug": role.slug,
            "organisation_id": organisation_id,
            "permissions": sorted(set(codes)),
            "superuser": superuser,
        },
    )
    return role


def update_role(
    db: Session,
    actor: User,
    role: Role,
    *,
    name: str | None = None,
    description: str | None = None,
    codes: list[str] | None = None,
    superuser: bool | None = None,
) -> Role:
    """Modifie un rôle. `codes` **remplace** l'ensemble des pouvoirs.

    Un rôle `is_system` est parfaitement modifiable : livré ne veut pas dire figé
    (FR-006). Seule sa suppression est refusée.
    """
    before_view = _role_audit_view(role)
    if codes is not None:
        _validate_submitted_codes(codes)
        before = {link.permission_code for link in role.permissions}
        # La différence **symétrique** : ajouter et retirer relèvent de la même
        # règle. Un éditeur qui pourrait désarmer un rôle sans en porter les
        # pouvoirs contournerait la non-amplification par la sortie.
        assert_may_grant(db, actor, before ^ set(codes))

    with preserving_admins(db, role.organisation_id):
        if superuser is not None and superuser != role.is_superuser:
            assert_may_set_superuser(db, actor)
            role.is_superuser = superuser

        if name is not None:
            role.name = name
        if description is not None:
            role.description = description
        if codes is not None:
            role.permissions.clear()
            db.flush()
            for code in dict.fromkeys(codes):
                role.permissions.append(RolePermission(permission_code=code))

    drop_ineligible_coaches(db)
    logger.info(
        "Role updated: actor=%s role=%s codes=%s superuser=%s",
        actor.id,
        role.slug,
        ",".join(sorted(codes)) if codes is not None else "unchanged",
        role.is_superuser,
    )
    audit.record(
        db, actor.id, action="role.update", entity_type="role", entity_id=role.id,
        payload={"slug": role.slug, "before": before_view, "after": _role_audit_view(role)},
    )
    return role


def _role_audit_view(role: Role) -> dict:
    """Ce qu'une modification de rôle peut changer, pour le journal (#935)."""
    return {
        "name": role.name,
        "description": role.description,
        "permissions": sorted(link.permission_code for link in role.permissions),
        "superuser": role.is_superuser,
    }


def delete_role(db: Session, actor: User, role: Role) -> None:
    if role.is_system:
        raise SystemRoleError()
    holder_count = role_repository.count_holders(db, role.id)
    if holder_count:
        # Le nombre est **dans le message** : « conflit » ne se corrige pas.
        raise RoleInUseError(
            f"Ce rôle est porté par {holder_count} utilisateur"
            f"{'s' if holder_count > 1 else ''}. Retirez-le d'abord."
        )
    # Même refus pour les adresses qui le posent à l'inscription (#239) : sans
    # lui, la clé étrangère céderait en PostgreSQL et serait **inerte** en
    # SQLite — un même geste, deux comportements.
    address_count = allowed_email_repository.count_by_role(db, role.id)
    if address_count:
        raise RoleInUseError(
            f"Ce rôle est donné à l'inscription de {address_count} adresse"
            f"{'s' if address_count > 1 else ''} autorisée"
            f"{'s' if address_count > 1 else ''}. Retirez-le d'abord de ces adresses."
        )
    role_id, view = role.id, {"slug": role.slug, **_role_audit_view(role)}
    with preserving_admins(db, role.organisation_id):
        logger.info("Role deleted: actor=%s role=%s", actor.id, role.slug)
        role_repository.delete(db, role)
    audit.record(db, actor.id, action="role.delete", entity_type="role", entity_id=role_id, payload=view)


def grant_role(
    db: Session, actor: User, *, user: User, role: Role, organisation_id: int
) -> None:
    """Attribue un rôle. Idempotent (FR-012)."""
    if user.email == SYSTEM_USER_EMAIL:
        raise SystemAccountRoleError()
    existing_organisation(db, organisation_id)
    assert_role_assignable_in(db, role, organisation_id)
    assert_may_hand_over(db, actor, role)

    _, created = user_role_repository.grant(
        db, user_id=user.id, role_id=role.id, organisation_id=organisation_id
    )
    db.flush()
    logger.info(
        "Role granted: actor=%s target_user=%s role=%s new=%s",
        actor.id,
        user.id,
        role.slug,
        created,
    )
    audit.record(
        db, actor.id, action="role.grant", entity_type="user", entity_id=user.id,
        payload={
            "role": role.slug, "email": user.email,
            "organisation_id": organisation_id, "created": created,
        },
    )


def revoke_role(
    db: Session, actor: User, *, user: User, role: Role, organisation_id: int
) -> None:
    """Retire un rôle. Idempotent, et **soumis à l'invariant** (FR-032)."""
    existing_organisation(db, organisation_id)
    assert_may_hand_over(db, actor, role)

    with preserving_admins(db, organisation_id):
        user_role_repository.revoke(
            db, user_id=user.id, role_id=role.id, organisation_id=organisation_id
        )
    drop_ineligible_coaches(db)
    logger.info(
        "Role revoked: actor=%s target_user=%s role=%s", actor.id, user.id, role.slug
    )
    audit.record(
        db, actor.id, action="role.revoke", entity_type="user", entity_id=user.id,
        payload={"role": role.slug, "email": user.email, "organisation_id": organisation_id},
    )


def drop_ineligible_coaches(db: Session) -> None:
    """Après tout geste qui peut retirer `jeunes:write` (#1957) : les séances du jour et
    à venir perdent l'encadrant qui ne l'a plus, les séances passées le gardent.

    Rôle retiré, rôle modifié, compte désactivé. La suppression d'un rôle porté
    est refusée, et celle d'un compte emporte déjà ses encadrements.
    """
    db.flush()
    eligible = user_role_repository.list_active_holders(db, permissions.P.YOUTH_WRITE.code)
    training_session_repository.remove_coaches_except(
        db, [user.id for user in eligible], since=date.today()
    )


def user_view(db: Session, user: User) -> dict:
    return _user_view(user, user_role_repository.list_for_user(db, user.id))


def users_view(db: Session) -> list[dict]:
    """Tous les comptes, en un nombre de requêtes fixe (#1393)."""
    attributions = user_role_repository.list_by_user(db)
    return [
        _user_view(user, attributions.get(user.id, []))
        for user in user_repository.list_all(db)
    ]


def _user_view(user: User, attributions: list[UserRole]) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "display_name": user.display_name,
        "is_active": user.is_active,
        "is_system_account": user.email == SYSTEM_USER_EMAIL,
        "roles": [
            {
                "id": attribution.role.id,
                "slug": attribution.role.slug,
                "name": attribution.role.name,
                "organisation_id": attribution.organisation_id,
            }
            for attribution in attributions
        ],
        "created_at": user.created_at,
    }


def get_role_or_404(db: Session, role_id: int) -> Role:
    role = role_repository.get(db, role_id)
    if role is None:
        raise NotFoundError("Ce rôle n'existe pas.")
    return role
