from datetime import date

import pytest

from app.models.athlete import Athlete
from app.models.club_member import ClubMember
from app.models.participation import ParticipationTeammate
from app.repositories import athlete_repository, course_repository, participation_repository
from app.services.opposition_service import anonymous_name


def test_get_or_create_creates_then_dedups(db_session):
    a1 = athlete_repository.get_or_create(db_session, nom="DUPONT", prenom="Jean")
    assert a1.id is not None

    # Même identité, casse différente → même athlète
    a2 = athlete_repository.get_or_create(db_session, nom="dupont", prenom="jean")
    assert a2.id == a1.id


def test_birth_date_no_longer_splits_the_identity(db_session):
    """#900 : une date posée par un admin ne doit pas faire créer une seconde fiche."""
    dated = athlete_repository.get_or_create(
        db_session, nom="MARTIN", prenom="Paul", birth_date=date(1990, 1, 1)
    )
    again = athlete_repository.get_or_create(db_session, nom="MARTIN", prenom="Paul")
    assert again.id == dated.id


def test_get_or_create_updates_current_club(db_session):
    a1 = athlete_repository.get_or_create(db_session, nom="DURAND", prenom="Lucie", club="TCN")
    a2 = athlete_repository.get_or_create(
        db_session, nom="DURAND", prenom="Lucie", club="Triathlon Club Nantais"
    )
    assert a2.id == a1.id
    assert a2.club == "Triathlon Club Nantais"


def test_resolve_backfills_empty_gender(db_session):
    """#964: a record created without gender takes the one a later import gives."""
    athlete = athlete_repository.get_or_create(db_session, nom="SANSEXE", prenom="Alex")
    assert athlete.gender == ""

    again, created = athlete_repository.resolve(
        db_session, nom="SANSEXE", prenom="Alex", gender="F"
    )

    assert created is False
    assert again.gender == "F"


def test_resolve_never_overwrites_known_gender(db_session):
    """#964: an already set gender is left untouched."""
    athlete_repository.get_or_create(db_session, nom="GENRE", prenom="Lou", gender="M")

    again, _ = athlete_repository.resolve(db_session, nom="GENRE", prenom="Lou", gender="F")

    assert again.gender == "M"


def test_une_fiche_nee_d_un_import_suit_l_import(db_session):
    """#439, INV-2 — le drapeau naît faux : sans correction humaine, rien ne change."""
    athlete = athlete_repository.get_or_create(
        db_session, nom="NOUVEAU", prenom="Nino", club="TCN"
    )
    assert athlete.club_locked is False


def test_resolve_ne_reecrit_pas_un_club_verrouille(db_session):
    """#439, INV-1 — la correction humaine prime sur tout import ultérieur.

    C'est le seul point d'application de l'invariant : `resolve` est le seul
    écrivain de `Athlete.club` après création, donc aucun chemin d'import ne peut
    le contourner.
    """
    athlete = athlete_repository.get_or_create(
        db_session, nom="VERROU", prenom="Vera", club="ASPTT NANTES"
    )
    athlete.club_locked = True
    db_session.flush()

    de_nouveau, cree = athlete_repository.resolve(
        db_session, nom="VERROU", prenom="Vera", club="TRI CLUB NANTAIS"
    )

    assert cree is False
    assert de_nouveau.club == "ASPTT NANTES"


def _dated_participation(db_session, athlete, club: str, event_date: date | None, name: str):
    course = course_repository.get_or_create(
        db_session, name=name, event_date=event_date, event_type="triathlon-m",
        provider="klikego", source_url=f"https://www.klikego.com/resultats/{name}/1",
    )
    participation_repository.create(
        db_session, athlete_id=athlete.id, course_id=course.id, club=club, status="finisher",
    )
    db_session.flush()


def test_resolve_keeps_the_club_of_a_more_recent_race(db_session):
    """#965: a race older than the latest known club does not move it back."""
    athlete = athlete_repository.get_or_create(db_session, nom="ANCIEN", prenom="Alma", club="TCN")
    _dated_participation(db_session, athlete, "TCN", date(2026, 9, 6), "recente")

    again, _ = athlete_repository.resolve(
        db_session, nom="ANCIEN", prenom="Alma", club="CARQUEFOU", event_date=date(2024, 5, 4)
    )

    assert again.club == "TCN"


def test_resolve_follows_a_race_at_least_as_recent(db_session):
    """#965: same day or later, the new club becomes the current one."""
    athlete = athlete_repository.get_or_create(db_session, nom="SUIT", prenom="Sam", club="CARQUEFOU")
    _dated_participation(db_session, athlete, "CARQUEFOU", date(2024, 5, 4), "ancienne")

    again, _ = athlete_repository.resolve(
        db_session, nom="SUIT", prenom="Sam", club="TCN", event_date=date(2024, 5, 4)
    )

    assert again.club == "TCN"


def test_resolve_does_not_let_an_undated_race_override_a_dated_club(db_session):
    """#965: without a date, nothing says the race is the latest one."""
    athlete = athlete_repository.get_or_create(db_session, nom="SANSDATE", prenom="Sol", club="TCN")
    _dated_participation(db_session, athlete, "TCN", date(2026, 9, 6), "datee")

    again, _ = athlete_repository.resolve(db_session, nom="SANSDATE", prenom="Sol", club="AUTRE")

    assert again.club == "TCN"


def test_latest_club_dates_ignores_clubless_and_pending_rows(db_session):
    athlete = athlete_repository.get_or_create(db_session, nom="DATES", prenom="Dan")
    _dated_participation(db_session, athlete, "TCN", date(2025, 6, 1), "avec-club")
    _dated_participation(db_session, athlete, "", date(2026, 6, 1), "sans-club")
    _dated_participation(db_session, athlete, "TCN", None, "sans-date")
    pending_course = course_repository.get_or_create(
        db_session, name="attente", event_date=date(2026, 7, 1), event_type="triathlon-m",
        provider="manual", source_url="",
    )
    participation_repository.create(
        db_session, athlete_id=athlete.id, course_id=pending_course.id, club="AUTRE",
        status="finisher", is_pending_validation=True,
    )
    db_session.flush()

    assert athlete_repository.latest_club_dates(db_session, [athlete.id]) == {athlete.id: date(2025, 6, 1)}


def test_latest_club_dates_ignores_composed_relay_rows(db_session):
    """#1153: a composed row carries the team club, not the first teammate's."""
    athlete = athlete_repository.get_or_create(db_session, nom="RELAIS", prenom="Rae")
    mate = athlete_repository.get_or_create(db_session, nom="EQUIPIER", prenom="Eli")
    _dated_participation(db_session, athlete, "TCN", date(2025, 6, 1), "solo")
    relay_course = course_repository.get_or_create(
        db_session, name="relais", event_date=date(2026, 6, 1), event_type="triathlon-s",
        provider="manual", source_url="",
    )
    relay = participation_repository.create(
        db_session, athlete_id=athlete.id, course_id=relay_course.id, club="TEAM", status="finisher",
    )
    participation_repository.replace_teammates(db_session, relay, [athlete.id, mate.id])

    assert athlete_repository.latest_club_dates(db_session, [athlete.id]) == {athlete.id: date(2025, 6, 1)}


def test_search_by_name(db_session):
    athlete_repository.get_or_create(db_session, nom="LEROY", prenom="Anne", club="TCN")
    athlete_repository.get_or_create(db_session, nom="MOREAU", prenom="Eric", club="TCN")
    db_session.flush()

    found = athlete_repository.search(db_session, name="lero", hide_pending_only=False)
    assert [a.nom for a in found] == ["LEROY"]


def test_search_par_prenom_nom(db_session):
    """« prénom nom » : chaque mot doit matcher nom **ou** prénom (#357)."""
    athlete_repository.get_or_create(db_session, nom="DUPONT", prenom="Jean")
    athlete_repository.get_or_create(db_session, nom="MARTIN", prenom="Paul")
    db_session.flush()

    found = athlete_repository.search(db_session, name="Jean Dupont", hide_pending_only=False)

    assert [a.nom for a in found] == ["DUPONT"]


def test_search_par_nom_prenom(db_session):
    """L'ordre des mots ne compte pas : « nom prénom » trouve aussi."""
    athlete_repository.get_or_create(db_session, nom="DUPONT", prenom="Jean")
    db_session.flush()

    found = athlete_repository.search(db_session, name="Dupont Jean", hide_pending_only=False)

    assert [a.nom for a in found] == ["DUPONT"]


def test_search_par_prenom_nom_accentue(db_session):
    """Nom accentué + deux mots : « Sébastien Lemée » trouve « LEMÉE »."""
    athlete_repository.get_or_create(db_session, nom="LEMÉE", prenom="Sébastien")
    db_session.flush()

    found = athlete_repository.search(db_session, name="sebastien lemee", hide_pending_only=False)

    assert [a.nom for a in found] == ["LEMÉE"]


def test_search_avec_terme_tout_espaces_ne_rend_rien(db_session):
    """`name="   "` ne doit pas dégénérer en absence de filtre (revue #365)."""
    athlete_repository.get_or_create(db_session, nom="DUPONT", prenom="Jean")
    db_session.flush()

    found = athlete_repository.search(db_session, name="   ", hide_pending_only=False)

    assert found == []


def test_search_admin_avec_terme_tout_espaces_ne_rend_rien(db_session):
    """Même garde côté recherche gardée (revue #365)."""
    athlete_repository.get_or_create(db_session, nom="DUPONT", prenom="Jean")
    db_session.flush()

    resultats = athlete_repository.search_admin(db_session, search="   ")

    assert resultats == []


def test_search_admin_par_prenom_nom(db_session):
    """La recherche gardée passe aussi par le filtre mot à mot (#357)."""
    athlete_repository.get_or_create(db_session, nom="DUPONT", prenom="Jean")
    athlete_repository.get_or_create(db_session, nom="DUPONT", prenom="Marie")
    db_session.flush()

    resultats = athlete_repository.search_admin(db_session, search="jean dupont")

    assert [a.prenom for a, _ in resultats] == ["Jean"]


def test_get_or_create_dedup_noms_accentues(db_session):
    """`lower()` de SQLite ignore les accents majuscules ('LEMÉE' → 'lemÉe').

    Sans fonction Unicode-aware, chaque import recréait un athlète accentué.
    """
    a1 = athlete_repository.get_or_create(db_session, nom="LEMÉE", prenom="Sébastien")
    a2 = athlete_repository.get_or_create(db_session, nom="LEMÉE", prenom="Sébastien")
    assert a2.id == a1.id


def test_get_or_create_dedup_accents_casse_mixte(db_session):
    a1 = athlete_repository.get_or_create(db_session, nom="LEMÉE", prenom="Sébastien")
    a2 = athlete_repository.get_or_create(db_session, nom="lemée", prenom="sébastien")
    assert a2.id == a1.id


def test_resolve_signale_creation_puis_reutilisation(db_session):
    a1, cree1 = athlete_repository.resolve(db_session, nom="ROUX", prenom="Alexis")
    assert cree1 is True
    a2, cree2 = athlete_repository.resolve(db_session, nom="ROUX", prenom="Alexis")
    assert cree2 is False
    assert a2.id == a1.id


def _course_avec_participation(db_session, nom_athlete):
    from app.repositories import course_repository, participation_repository

    course = course_repository.get_or_create(
        db_session, name="Tri", event_date=None, event_type="triathlon-m",
        source_url="https://k/x", provider="klikego",
    )
    athlete = athlete_repository.get_or_create(db_session, nom=nom_athlete, prenom="X")
    db_session.flush()
    participation_repository.create(
        db_session, athlete_id=athlete.id, course_id=course.id, bib_number="1",
    )
    db_session.flush()
    return athlete


def test_delete_orphans_supprime_les_sans_participation(db_session):
    rattache = _course_avec_participation(db_session, "RATTACHE")
    orphelin = athlete_repository.get_or_create(db_session, nom="ORPHELIN", prenom="O")
    db_session.flush()

    n = athlete_repository.delete_orphans(db_session)

    assert n == 1
    assert athlete_repository.get(db_session, orphelin.id) is None
    assert athlete_repository.get(db_session, rattache.id) is not None


def test_delete_orphans_no_op_sur_base_saine(db_session):
    """Garde de non-régression : 0 orphelin aujourd'hui → la règle n'emporte rien."""
    _course_avec_participation(db_session, "RATTACHE")

    assert athlete_repository.delete_orphans(db_session) == 0


def _epreuve(db_session, nom_epreuve):
    from app.repositories import course_repository

    course = course_repository.get_or_create(
        db_session, name=nom_epreuve, event_date=None, event_type="triathlon-m",
        source_url=f"https://k/{nom_epreuve}", provider="klikego",
    )
    db_session.flush()
    return course


def _inscrit(db_session, athlete, course, dossard="1"):
    from app.repositories import participation_repository

    participation_repository.create(
        db_session, athlete_id=athlete.id, course_id=course.id, bib_number=dossard
    )
    db_session.flush()


def test_only_on_course_ne_rend_que_les_exclusifs(db_session):
    """FR-026 — ceux que la suppression de cette épreuve laisserait sans rien.

    Un coureur présent aussi ailleurs n'est **pas** menacé : c'est toute la
    différence entre « inscrit à cette épreuve » et « n'a que cette épreuve ».
    """
    cible = _epreuve(db_session, "Cible")
    autre = _epreuve(db_session, "Autre")
    exclusif = athlete_repository.get_or_create(db_session, nom="EXCLUSIF", prenom="E")
    partage = athlete_repository.get_or_create(db_session, nom="PARTAGE", prenom="P")
    ailleurs = athlete_repository.get_or_create(db_session, nom="AILLEURS", prenom="A")
    db_session.flush()
    _inscrit(db_session, exclusif, cible, "1")
    _inscrit(db_session, partage, cible, "2")
    _inscrit(db_session, partage, autre, "2")
    _inscrit(db_session, ailleurs, autre, "3")

    menaces = athlete_repository.only_on_course(db_session, cible.id)

    assert menaces == [exclusif.id]


def test_only_on_course_ne_modifie_rien(db_session):
    """La route d'impact est une lecture : elle chiffre, elle ne prépare pas."""
    cible = _epreuve(db_session, "Cible")
    athlete = athlete_repository.get_or_create(db_session, nom="INTACT", prenom="I")
    db_session.flush()
    _inscrit(db_session, athlete, cible)

    athlete_repository.only_on_course(db_session, cible.id)

    assert athlete_repository.get(db_session, athlete.id) is not None


def test_delete_orphans_among_ne_touche_que_les_ids_fournis(db_session):
    vise = athlete_repository.get_or_create(db_session, nom="VISE", prenom="V")
    hors_liste = athlete_repository.get_or_create(db_session, nom="HORSLISTE", prenom="H")
    db_session.flush()

    supprimes = athlete_repository.delete_orphans_among(db_session, [vise.id])

    assert supprimes == [vise.id]
    assert athlete_repository.get(db_session, vise.id) is None
    assert athlete_repository.get(db_session, hors_liste.id) is not None


def test_delete_orphans_among_epargne_un_id_encore_rattache(db_session):
    """Fourni ≠ orphelin : la fonction vérifie, elle n'obéit pas aveuglément."""
    course = _epreuve(db_session, "Course")
    rattache = athlete_repository.get_or_create(db_session, nom="RATTACHE2", prenom="R")
    db_session.flush()
    _inscrit(db_session, rattache, course)

    supprimes = athlete_repository.delete_orphans_among(db_session, [rattache.id])

    assert supprimes == []
    assert athlete_repository.get(db_session, rattache.id) is not None


def test_delete_orphans_among_sans_ids_balaie_toute_la_base(db_session):
    """`None` = pas de restriction — c'est ce que `delete_orphans()` appelle."""
    orphelin = athlete_repository.get_or_create(db_session, nom="ORPHELIN2", prenom="O")
    db_session.flush()

    supprimes = athlete_repository.delete_orphans_among(db_session)

    assert supprimes == [orphelin.id]


def test_delete_orphans_among_sur_liste_vide_ne_balaie_rien(db_session):
    """Le piège du `None` : `[]` veut dire « aucun candidat », pas « tous ».

    Sans cette distinction, une suppression d'épreuve sans orphelin emporterait
    tous les orphelins préexistants de la base.
    """
    orphelin = athlete_repository.get_or_create(db_session, nom="ORPHELIN3", prenom="O")
    db_session.flush()

    supprimes = athlete_repository.delete_orphans_among(db_session, [])

    assert supprimes == []
    assert athlete_repository.get(db_session, orphelin.id) is not None


def test_delete_orphans_garde_son_contrat_d_entier(db_session):
    """Non-régression de `rescrape_service` : `orphans_removed` reste un `int`."""
    athlete_repository.get_or_create(db_session, nom="ORPHELIN4", prenom="O")
    db_session.flush()

    resultat = athlete_repository.delete_orphans(db_session)

    assert isinstance(resultat, int)
    assert resultat == 1


def test_search_admin_rend_l_identite_complete_et_le_compte(db_session):
    """FR-024 — de quoi départager deux homonymes avant un geste sans retour."""
    course = _epreuve(db_session, "Pour compter")
    jean = athlete_repository.get_or_create(
        db_session, nom="DUPONT", prenom="Jean", birth_date=date(1988, 3, 2), club="TCN"
    )
    db_session.flush()
    _inscrit(db_session, jean, course, "1")

    resultats = athlete_repository.search_admin(db_session, search="dupont")

    assert len(resultats) == 1
    athlete, nombre = resultats[0]
    assert athlete.nom == "DUPONT"
    assert athlete.birth_date == date(1988, 3, 2)
    assert athlete.club == "TCN"
    assert nombre == 1


def test_search_admin_distingue_deux_homonymes_par_leur_compte(db_session):
    """Le cas d'usage réel : deux fiches, même nom, même club, à départager."""
    course = _epreuve(db_session, "Homonymes")
    autre = _epreuve(db_session, "Homonymes 2")
    from app.models.athlete import Athlete

    prolifique = athlete_repository.get_or_create(db_session, nom="MARTIN", prenom="Paul", club="TCN")
    rare = Athlete(nom="MARTIN", prenom="Paul", club="TCN", homonym_rank=1)
    db_session.add(rare)
    db_session.flush()
    _inscrit(db_session, prolifique, course, "1")
    _inscrit(db_session, prolifique, autre, "1")
    _inscrit(db_session, rare, course, "2")

    par_id = {a.id: n for a, n in athlete_repository.search_admin(db_session, search="martin")}

    assert par_id[prolifique.id] == 2
    assert par_id[rare.id] == 1


def test_search_admin_compte_zero_sans_participation(db_session):
    """Une fiche vide doit rester visible : c'est souvent celle qu'on corrige."""
    athlete_repository.get_or_create(db_session, nom="SANSRESULTAT", prenom="S")
    db_session.flush()

    resultats = athlete_repository.search_admin(db_session, search="sansresultat")

    assert [n for _, n in resultats] == [0]


def test_search_admin_cherche_aussi_dans_le_prenom(db_session):
    athlete_repository.get_or_create(db_session, nom="LEROY", prenom="Anne-Sophie")
    db_session.flush()

    assert len(athlete_repository.search_admin(db_session, search="sophie")) == 1


# ── list_with_season_participation_count (issue #274) ───────────────────────


def _epreuve_datee(db_session, nom_epreuve, event_date):
    from app.repositories import course_repository

    course = course_repository.get_or_create(
        db_session, name=nom_epreuve, event_date=event_date, event_type="triathlon-m",
        source_url=f"https://k/{nom_epreuve}", provider="klikego",
    )
    db_session.flush()
    return course


def _inscrit_club(db_session, athlete, course, dossard, club="TCN"):
    from app.repositories import participation_repository

    participation_repository.create(
        db_session, athlete_id=athlete.id, course_id=course.id, bib_number=dossard, club=club,
    )
    db_session.flush()


def test_saison_ne_rend_que_les_athletes_avec_participation_dessus(db_session):
    """FR-002 — jointure interne : 0 participation sur la saison ⇒ absent, pas à 0."""
    course_2025 = _epreuve_datee(db_session, "Saison 2025", date(2025, 10, 1))
    course_2024 = _epreuve_datee(db_session, "Saison 2024", date(2024, 10, 1))
    actif = athlete_repository.get_or_create(db_session, nom="ACTIF", prenom="A", club="TCN")
    ancien = athlete_repository.get_or_create(db_session, nom="ANCIEN", prenom="A", club="TCN")
    db_session.flush()
    _inscrit_club(db_session, actif, course_2025, "1")
    _inscrit_club(db_session, ancien, course_2024, "1")

    resultats = athlete_repository.list_with_season_participation_count(
        db_session, seasons=[2025], club_only=False
    )

    assert [a.nom for a, *_ in resultats] == ["ACTIF"]


def test_saison_compte_les_participations_de_l_athlete_sur_la_saison(db_session):
    course1 = _epreuve_datee(db_session, "Une", date(2025, 9, 15))
    course2 = _epreuve_datee(db_session, "Deux", date(2026, 3, 1))
    athlete = athlete_repository.get_or_create(db_session, nom="PROLIFIQUE", prenom="P", club="TCN")
    db_session.flush()
    _inscrit_club(db_session, athlete, course1, "1")
    _inscrit_club(db_session, athlete, course2, "2")

    resultats = athlete_repository.list_with_season_participation_count(
        db_session, seasons=[2025], club_only=False
    )

    assert resultats == [(athlete, 2, 2, 2, 2)]


def test_saison_club_only_filtre_sur_le_club_de_lathlete_pas_de_la_participation(db_session):
    """#709 (issue) — la sélection du roster porte sur `Athlete.club` (comme
    `search()`), pas sur `Participation.club` : un membre confirmé du club
    reste dans la liste même si le fournisseur ne publie pas l'affiliation
    club sur la ligne de résultat (research.md D1)."""
    course = _epreuve_datee(db_session, "Filtre club", date(2025, 9, 15))
    membre = athlete_repository.get_or_create(db_session, nom="MEMBRE", prenom="M", club="Triathlon Club Nantais")
    exterieur = athlete_repository.get_or_create(db_session, nom="EXTERIEUR", prenom="E", club="Un Autre Club")
    db_session.flush()
    # Ni l'un ni l'autre n'a d'affiliation club publiée sur la ligne de résultat.
    _inscrit_club(db_session, membre, course, "1", club=None)
    _inscrit_club(db_session, exterieur, course, "2", club=None)

    resultats = athlete_repository.list_with_season_participation_count(
        db_session, seasons=[2025], club_only=True
    )

    assert [a.nom for a, *_ in resultats] == ["MEMBRE"]


def test_saison_trois_compteurs_distincts(db_session):
    """#709 (issue) — total réel / validées / affiliées club sont trois
    agrégats indépendants sur les mêmes lignes (research.md D2)."""
    from app.repositories import participation_repository

    course_affiliee = _epreuve_datee(db_session, "Affiliée club", date(2025, 9, 15))
    course_sans_affiliation = _epreuve_datee(db_session, "Sans affiliation", date(2025, 10, 1))
    course_en_attente = _epreuve_datee(db_session, "En attente", date(2025, 11, 1))
    athlete = athlete_repository.get_or_create(
        db_session, nom="MULTI", prenom="M", club="Triathlon Club Nantais"
    )
    db_session.flush()
    # Validée + affiliée club.
    _inscrit_club(db_session, athlete, course_affiliee, "1", club="Triathlon Club Nantais")
    # Validée mais sans affiliation club publiée par le fournisseur.
    _inscrit_club(db_session, athlete, course_sans_affiliation, "2", club=None)
    # En attente de validation (compte dans le total réel, pas dans les deux autres).
    participation_repository.create(
        db_session,
        athlete_id=athlete.id,
        course_id=course_en_attente.id,
        bib_number="3",
        club="Triathlon Club Nantais",
        is_pending_validation=True,
    )
    db_session.flush()

    resultats = athlete_repository.list_with_season_participation_count(
        db_session, seasons=[2025], club_only=True
    )

    assert len(resultats) == 1
    _, total, validees, affiliees_club, _federales = resultats[0]
    assert (total, validees, affiliees_club) == (3, 2, 1)


def test_saison_federal_validated_count_ignores_federal_only_and_counts_like_the_quota(db_session):
    """#1542: the quota counter counts validated finishers in federal disciplines
    only, whatever `federal_only` says. A trail, a validated DNS and a pending
    result do not count."""
    from app.repositories import course_repository, participation_repository

    athlete = athlete_repository.get_or_create(db_session, nom="QUOTA", prenom="Q", club="TCN")
    db_session.flush()
    _inscrit_club(db_session, athlete, _epreuve_datee(db_session, "Tri A", date(2025, 9, 15)), "1")
    _inscrit_club(db_session, athlete, _epreuve_datee(db_session, "Tri B", date(2025, 10, 15)), "2")
    trail = course_repository.get_or_create(
        db_session, name="Trail", event_date=date(2025, 11, 1), event_type="trail",
        source_url="https://k/trail", provider="klikego",
    )
    db_session.flush()
    _inscrit_club(db_session, athlete, trail, "3")
    participation_repository.create(
        db_session, athlete_id=athlete.id, bib_number="4", status="DNS",
        course_id=_epreuve_datee(db_session, "Tri DNS", date(2025, 12, 1)).id,
    )
    participation_repository.create(
        db_session, athlete_id=athlete.id, bib_number="5", is_pending_validation=True,
        course_id=_epreuve_datee(db_session, "Tri pending", date(2026, 1, 1)).id,
    )
    db_session.flush()

    (_, total, validated, _, federal), = athlete_repository.list_with_season_participation_count(
        db_session, seasons=[2025]
    )
    (_, _, validated_filtered, _, federal_filtered), = athlete_repository.list_with_season_participation_count(
        db_session, seasons=[2025], federal_only=True
    )

    assert (total, validated, federal) == (5, 3, 2)
    assert (validated_filtered, federal_filtered) == (2, 2)


def test_saison_trie_par_nom_puis_prenom(db_session):
    course = _epreuve_datee(db_session, "Tri", date(2025, 9, 15))
    zebre = athlete_repository.get_or_create(db_session, nom="ZEBRE", prenom="Z", club="TCN")
    alpha = athlete_repository.get_or_create(db_session, nom="ALPHA", prenom="A", club="TCN")
    db_session.flush()
    _inscrit_club(db_session, zebre, course, "1")
    _inscrit_club(db_session, alpha, course, "2")

    resultats = athlete_repository.list_with_season_participation_count(
        db_session, seasons=[2025], club_only=False
    )

    assert [a.nom for a, *_ in resultats] == ["ALPHA", "ZEBRE"]


def test_saison_nom_vide_en_fin_de_tri(db_session):
    """Edge Cases du spec — un nom mal renseigné ne fait pas échouer le tri,
    et ne se retrouve pas non plus en tête d'une liste alphabétique."""
    course = _epreuve_datee(db_session, "Nom vide", date(2025, 9, 15))
    sans_nom = athlete_repository.get_or_create(db_session, nom="", prenom="X", club="TCN")
    alpha = athlete_repository.get_or_create(db_session, nom="ALPHA", prenom="A", club="TCN")
    db_session.flush()
    _inscrit_club(db_session, sans_nom, course, "1")
    _inscrit_club(db_session, alpha, course, "2")

    resultats = athlete_repository.list_with_season_participation_count(
        db_session, seasons=[2025], club_only=False
    )

    assert [a.nom for a, *_ in resultats] == ["ALPHA", ""]


def test_saison_vide_sans_seasons_ne_filtre_pas_la_date(db_session):
    """`seasons=[]` (neutre, Principe V) : toutes saisons confondues, pas de résultat vide."""
    course = _epreuve_datee(db_session, "Neutre", date(2020, 9, 15))
    athlete = athlete_repository.get_or_create(db_session, nom="TOUTESSAISONS", prenom="T", club="TCN")
    db_session.flush()
    _inscrit_club(db_session, athlete, course, "1")

    resultats = athlete_repository.list_with_season_participation_count(
        db_session, seasons=[], club_only=False
    )

    assert [a.nom for a, *_ in resultats] == ["TOUTESSAISONS"]


def test_count_all_compte_toute_la_base(db_session):
    athlete_repository.get_or_create(db_session, nom="DUPONT", prenom="Jean")
    athlete_repository.get_or_create(db_session, nom="MARTIN", prenom="Paul")
    db_session.flush()

    assert athlete_repository.count_all(db_session) == 2


def test_saison_dns_valide_ne_compte_pas_dans_validees_ni_affiliees_club(db_session):
    """#845 — un DNS validé par un bénévole ne doit pas compter comme
    participation active, ni dans `validated_count` ni dans
    `club_affiliated_count` (même règle que `season_quota`, cf. `admin_actions.py`)."""
    from app.repositories import participation_repository

    course = _epreuve_datee(db_session, "Avec DNS", date(2025, 9, 15))
    athlete = athlete_repository.get_or_create(db_session, nom="ABSENT", prenom="A", club="TCN")
    db_session.flush()
    participation_repository.create(
        db_session,
        athlete_id=athlete.id,
        course_id=course.id,
        bib_number="1",
        club="TCN",
        status="DNS",
    )
    db_session.flush()

    resultats = athlete_repository.list_with_season_participation_count(
        db_session, seasons=[2025], club_only=False
    )

    assert len(resultats) == 1
    _, total, validees, affiliees_club, _federales = resultats[0]
    assert (total, validees, affiliees_club) == (1, 0, 0)


def test_saison_federal_only_retire_les_disciplines_hors_federation(db_session):
    """#382 — même défaut neutre (`federal_only=False`) et même liste d'exclusion que #76."""
    from app.repositories import course_repository

    course_tri = _epreuve_datee(db_session, "Triathlon", date(2025, 9, 15))
    course_trail = course_repository.get_or_create(
        db_session, name="Trail", event_date=date(2025, 9, 20), event_type="trail",
        source_url="https://k/Trail", provider="klikego",
    )
    db_session.flush()
    triathlete = athlete_repository.get_or_create(db_session, nom="TRIATHLETE", prenom="T", club="TCN")
    traileur = athlete_repository.get_or_create(db_session, nom="TRAILEUR", prenom="T", club="TCN")
    db_session.flush()
    _inscrit_club(db_session, triathlete, course_tri, "1")
    _inscrit_club(db_session, traileur, course_trail, "2")

    resultats = athlete_repository.list_with_season_participation_count(
        db_session, seasons=[2025], club_only=False, federal_only=True
    )

    assert [a.nom for a, *_ in resultats] == ["TRIATHLETE"]


# ── search_by_relevance (issue #484, NAV-8) ───────────────────────────────


def test_search_by_relevance_classe_prefixe_avant_sous_chaine_malgre_le_volume(db_session):
    """Preuve de terrain NAV-8 (audit § 5) : un préfixe exact bat toujours une
    sous-chaîne en milieu de nom, quel que soit le volume de courses."""
    prefixe = athlete_repository.get_or_create(db_session, nom="HERRMANN", prenom="Mathieu")
    milieu = athlete_repository.get_or_create(db_session, nom="CHERRUEAU", prenom="Yves")
    db_session.flush()
    _inscrit(db_session, prefixe, _epreuve(db_session, "P1"), "1")
    for i in range(5):
        _inscrit(db_session, milieu, _epreuve(db_session, f"P-milieu-{i}"), "1")
    db_session.commit()

    resultats = athlete_repository.search_by_relevance(db_session, term="herr", hide_pending_only=False)

    assert [a.nom for a, _ in resultats] == ["HERRMANN", "CHERRUEAU"]


def test_search_by_relevance_classe_les_trois_paliers(db_session):
    """0 = préfixe exact, 1 = début de mot (après espace/trait d'union), 2 = sous-chaîne."""
    athlete_repository.get_or_create(db_session, nom="HERRMANN", prenom="Anna")
    athlete_repository.get_or_create(db_session, nom="DUBOIS-HERRY", prenom="Alex")
    athlete_repository.get_or_create(db_session, nom="CHERRUEAU", prenom="Yves")
    db_session.flush()

    resultats = athlete_repository.search_by_relevance(db_session, term="herr", hide_pending_only=False)

    assert [a.nom for a, _ in resultats] == ["HERRMANN", "DUBOIS-HERRY", "CHERRUEAU"]


def test_search_by_relevance_departage_par_volume_dans_un_meme_palier(db_session):
    """Deux préfixes exacts : le volume reste le départage à l'intérieur d'un
    même palier — « avant le volume » ne s'applique qu'entre paliers différents."""
    peu_couru = athlete_repository.get_or_create(db_session, nom="HERRMANN", prenom="Mathieu")
    tres_couru = athlete_repository.get_or_create(db_session, nom="HERRY", prenom="Yves")
    db_session.flush()
    _inscrit(db_session, peu_couru, _epreuve(db_session, "P1"), "1")
    for i in range(5):
        _inscrit(db_session, tres_couru, _epreuve(db_session, f"P-herry-{i}"), "1")
    db_session.commit()

    resultats = athlete_repository.search_by_relevance(db_session, term="herr", hide_pending_only=False)

    assert [a.nom for a, _ in resultats] == ["HERRY", "HERRMANN"]


def test_search_by_relevance_respecte_club_only(db_session):
    athlete_repository.get_or_create(
        db_session, nom="HERRMANN", prenom="Mathieu", club="Triathlon Club Nantais"
    )
    athlete_repository.get_or_create(
        db_session, nom="HERRY", prenom="Yves", club="Un Autre Club"
    )
    db_session.flush()

    resultats = athlete_repository.search_by_relevance(db_session, term="herr", club_only=True, hide_pending_only=False)

    assert [a.nom for a, _ in resultats] == ["HERRMANN"]


def test_search_by_relevance_respecte_la_limite(db_session):
    for i in range(3):
        athlete_repository.get_or_create(db_session, nom=f"HERR{i}", prenom="A")
    db_session.flush()

    resultats = athlete_repository.search_by_relevance(db_session, term="herr", limit=2, hide_pending_only=False)

    assert len(resultats) == 2


def _relevance_data(db_session):
    """Every visibility rule of the palette at once (#2266)."""

    def athlete(nom, prenom, **kwargs):
        record = Athlete(nom=nom, prenom=prenom, **kwargs)
        db_session.add(record)
        db_session.flush()
        return record

    courses = [_epreuve(db_session, f"R{i}") for i in range(4)]

    def results(record, count, **kwargs):
        return [
            _part(db_session, record, courses[i], f"{record.id}-{i}", **kwargs)
            for i in range(count)
        ]

    results(athlete("MARTIN", "Paul"), 1)
    results(athlete("MARTIN", "Paul", homonym_rank=1), 3)
    results(athlete("MARTIN", "Jean"), 1)
    results(athlete("MARTEL", "Zoé"), 1)
    athlete("MARIN", "Sans Résultat")
    results(athlete("MARPENDING", "Seule"), 2, is_pending_validation=True)
    mixed = athlete("MARMIXTE", "Lou")
    results(mixed, 1)
    _part(db_session, mixed, courses[1], "mixed-pending", is_pending_validation=True)
    opposed = athlete(anonymous_name(999, "1", 999), "")
    results(opposed, 2)
    results(athlete("LEMÉE", "Éloïse"), 2)
    results(athlete("LE-MARCHAND", "Jean"), 4)

    # Team results: the carrier listed among the teammates counts once, a carrier
    # left out of them still counts, a pending team result counts for nobody.
    carrier = athlete("MARCARRIER", "Ana")
    mate = athlete("MARMATE", "Bob")
    outsider = athlete("MAROUTSIDER", "Cyd")
    teams = [
        (carrier, (carrier, mate), courses[0], False),
        (outsider, (mate,), courses[1], False),
        (carrier, (carrier, mate), courses[2], True),
    ]
    for number, (holder, members, course, pending) in enumerate(teams):
        result = _part(
            db_session, holder, course, f"team-{number}",
            is_relay=True, is_pending_validation=pending,
        )
        db_session.add_all(
            ParticipationTeammate(participation_id=result.id, athlete_id=m.id, position=i)
            for i, m in enumerate(members)
        )
    db_session.commit()


_ALL_MAR = [
    ("MARTIN Paul", 3),
    ("LE-MARCHAND Jean", 4),
    ("MARMATE Bob", 2),
    ("MARCARRIER Ana", 1),
    ("MARMIXTE Lou", 1),
    ("MAROUTSIDER Cyd", 1),
    ("MARTEL Zoé", 1),
    ("MARTIN Jean", 1),
    ("MARTIN Paul", 1),
    ("MARIN Sans Résultat", 0),
]


@pytest.mark.parametrize(
    ("term", "hide_pending_only", "expected"),
    [
        # Word start (LE-MARCHAND) comes after every prefix, whatever its volume.
        ("mar", True, [_ALL_MAR[0], *_ALL_MAR[2:], _ALL_MAR[1]]),
        (
            "mar",
            False,
            [_ALL_MAR[0], *_ALL_MAR[2:-1], _ALL_MAR[-1], ("MARPENDING Seule", 0), _ALL_MAR[1]],
        ),
        ("jean mar", True, [("LE-MARCHAND Jean", 4), ("MARTIN Jean", 1)]),
        ("LEMEE eloise", True, [("LEMÉE Éloïse", 2)]),
        ("lemée", True, [("LEMÉE Éloïse", 2)]),
        ("marpending", True, []),
        ("marpending", False, [("MARPENDING Seule", 0)]),
        ("anonyme", False, []),
        ("introuvable", False, []),
    ],
)
def test_search_by_relevance_results_and_order(db_session, term, hide_pending_only, expected):
    _relevance_data(db_session)

    found = athlete_repository.search_by_relevance(
        db_session, term=term, hide_pending_only=hide_pending_only, limit=50
    )

    assert [(f"{a.nom} {a.prenom}", n) for a, n in found] == expected


# ── club_roster (issue #581) ───────────────────────────────────────────────


def _course(db_session, nom, event_type="triathlon-m"):
    return course_repository.get_or_create(
        db_session, name=nom, event_date=date(2026, 5, 16), event_type=event_type
    )


def _part(db_session, athlete, course, bib, **kwargs):
    kwargs.setdefault("club", "TCN")
    kwargs.setdefault("status", "finisher")
    return participation_repository.create(
        db_session, athlete_id=athlete.id, course_id=course.id, bib_number=bib, **kwargs
    )


def test_club_roster_trie_par_volume_puis_podiums_puis_nom(db_session):
    alice = athlete_repository.get_or_create(db_session, nom="ALICE", prenom="A", club="TCN")
    bob = athlete_repository.get_or_create(db_session, nom="BOB", prenom="B", club="TCN")
    c1 = _course(db_session, "C1")
    c2 = _course(db_session, "C2")
    _part(db_session, alice, c1, "1", rank_overall=1)
    _part(db_session, alice, c2, "2")
    _part(db_session, bob, c1, "3", rank_overall=2)
    db_session.flush()

    lignes = athlete_repository.club_roster(db_session)

    assert [a.nom for a, *_ in lignes] == ["ALICE", "BOB"]
    alice_row = lignes[0]
    assert alice_row[1:] == (2, 1, 1, 0, 0)  # count, podiums, overall, gender, category


def test_club_roster_ventile_les_podiums_par_portee_independamment(db_session):
    # Une seule participation, podium sur les trois portées à la fois
    # (cas mesuré Hadrien à Mesquer, #488) : les trois compteurs de portée
    # s'incrémentent chacun, `podiums` (dédupliqué) ne compte qu'une fois.
    # Genre posé : un podium de genre ne compte que pour `M` ou `F` (#936).
    ath = athlete_repository.get_or_create(db_session, nom="MULTI", prenom="M", club="TCN", gender="M")
    course = _course(db_session, "C")
    _part(db_session, ath, course, "1", rank_overall=2, rank_category=1, rank_gender=2)
    db_session.flush()

    (a, count, podiums, po, pg, pc) = athlete_repository.club_roster(db_session)[0]
    assert (count, podiums, po, pg, pc) == (1, 1, 1, 1, 1)


def test_club_roster_exclut_hors_club(db_session):
    exterieur = athlete_repository.get_or_create(db_session, nom="DEHORS", prenom="D", club="Un Autre Club")
    course = _course(db_session, "C")
    _part(db_session, exterieur, course, "1", club="Un Autre Club")
    db_session.flush()

    assert athlete_repository.club_roster(db_session) == []


def test_club_roster_respecte_federal_only(db_session):
    ath = athlete_repository.get_or_create(db_session, nom="TRAILEUR", prenom="T", club="TCN")
    course = _course(db_session, "Trail", event_type="trail")
    _part(db_session, ath, course, "1")
    db_session.flush()

    assert athlete_repository.club_roster(db_session, federal_only=False) != []
    assert athlete_repository.club_roster(db_session, federal_only=True) == []


def test_club_roster_plafonne_a_limit(db_session):
    course = _course(db_session, "C")
    for i in range(3):
        ath = athlete_repository.get_or_create(db_session, nom=f"N{i}", prenom="P", club="TCN")
        _part(db_session, ath, course, str(i))
    db_session.flush()

    assert len(athlete_repository.club_roster(db_session, limit=2)) == 2


# ── club_composition (issue #642) ───────────────────────────────────────────


def test_club_composition_compte_un_genre_par_athlete(db_session):
    alice = athlete_repository.get_or_create(
        db_session, nom="ALICE", prenom="A", gender="F", club="TCN"
    )
    bob = athlete_repository.get_or_create(
        db_session, nom="BOB", prenom="B", gender="M", club="TCN"
    )
    course = _course(db_session, "C")
    _part(db_session, alice, course, "1")
    _part(db_session, bob, course, "2")
    db_session.flush()

    lignes = athlete_repository.club_composition(db_session)

    assert sorted(lignes) == sorted([("F", None), ("M", None)])


def test_club_composition_prend_la_categorie_de_la_derniere_participation(db_session):
    ath = athlete_repository.get_or_create(db_session, nom="ALICE", prenom="A", club="TCN")
    ancienne = course_repository.get_or_create(
        db_session, name="Ancienne", event_date=date(2024, 5, 16), event_type="triathlon-m"
    )
    recente = course_repository.get_or_create(
        db_session, name="Récente", event_date=date(2026, 5, 16), event_type="triathlon-m"
    )
    _part(db_session, ath, ancienne, "1", category="V1")
    _part(db_session, ath, recente, "2", category="V2")
    db_session.flush()

    lignes = athlete_repository.club_composition(db_session)

    assert lignes == [(ath.gender, "V2")]


def test_club_composition_ranks_undated_races_last_on_every_dialect(db_session):
    """PostgreSQL puts NULLs first on DESC: the order must say NULLS LAST (#1051)."""
    from sqlalchemy import event

    ath = athlete_repository.get_or_create(db_session, nom="BRUNO", prenom="B", club="TCN")
    datee = course_repository.get_or_create(
        db_session, name="Datée", event_date=date(2024, 5, 16), event_type="triathlon-m"
    )
    sans_date = course_repository.get_or_create(
        db_session, name="Sans date", event_date=None, event_type="triathlon-m"
    )
    _part(db_session, ath, datee, "1", category="V1")
    _part(db_session, ath, sans_date, "2", category="V9")
    db_session.flush()

    requetes: list[str] = []

    def _noter(conn, cursor, statement, parameters, context, executemany):
        requetes.append(statement)

    engine = db_session.get_bind()
    event.listen(engine, "before_cursor_execute", _noter)
    try:
        lignes = athlete_repository.club_composition(db_session)
    finally:
        event.remove(engine, "before_cursor_execute", _noter)

    assert lignes == [(ath.gender, "V1")]
    fenetre = next(r for r in requetes if "row_number()" in r)
    assert "courses.event_date DESC NULLS LAST" in fenetre


def test_club_composition_exclut_hors_club(db_session):
    exterieur = athlete_repository.get_or_create(
        db_session, nom="DEHORS", prenom="D", club="Un Autre Club"
    )
    course = _course(db_session, "C")
    _part(db_session, exterieur, course, "1", club="Un Autre Club")
    db_session.flush()

    assert athlete_repository.club_composition(db_session) == []


def test_club_composition_respecte_federal_only(db_session):
    ath = athlete_repository.get_or_create(db_session, nom="TRAILEUR", prenom="T", club="TCN")
    course = _course(db_session, "Trail", event_type="trail")
    _part(db_session, ath, course, "1")
    db_session.flush()

    assert athlete_repository.club_composition(db_session, federal_only=False) != []
    assert athlete_repository.club_composition(db_session, federal_only=True) == []


# ── club_rank (issue #641) ──────────────────────────────────────────────────


def test_club_rank_renvoie_le_rang_et_le_total_au_dela_de_laperçu(db_session):
    course = _course(db_session, "C")
    alice = athlete_repository.get_or_create(db_session, nom="ALICE", prenom="A", club="TCN")
    bob = athlete_repository.get_or_create(db_session, nom="BOB", prenom="B", club="TCN")
    carl = athlete_repository.get_or_create(db_session, nom="CARL", prenom="C", club="TCN")
    for i in range(3):
        _part(db_session, alice, course, f"a{i}")
    for i in range(2):
        _part(db_session, bob, course, f"b{i}")
    _part(db_session, carl, course, "c0")
    db_session.flush()

    assert athlete_repository.club_rank(db_session, bob.id) == (2, 3)


def test_club_rank_restreint_le_classement_aux_saisons(db_session):
    ancienne = course_repository.get_or_create(
        db_session, name="Ancienne", event_date=date(2025, 5, 10), event_type="triathlon-m"
    )
    recente = _course(db_session, "Recente")
    alice = athlete_repository.get_or_create(db_session, nom="ALICE", prenom="A", club="TCN")
    bob = athlete_repository.get_or_create(db_session, nom="BOB", prenom="B", club="TCN")
    for i in range(3):
        _part(db_session, alice, ancienne, f"a{i}")
    _part(db_session, bob, recente, "b0")
    db_session.flush()

    assert athlete_repository.club_rank(db_session, bob.id) == (2, 2)
    assert athlete_repository.club_rank(db_session, bob.id, seasons=[2025]) == (1, 1)
    assert athlete_repository.club_rank(db_session, alice.id, seasons=[2025]) is None


def test_club_rank_renvoie_none_hors_roster(db_session):
    alice = athlete_repository.get_or_create(db_session, nom="ALICE", prenom="A", club="TCN")

    assert athlete_repository.club_rank(db_session, alice.id) is None


def test_club_rank_respecte_federal_only(db_session):
    ath = athlete_repository.get_or_create(db_session, nom="TRAILEUR", prenom="T", club="TCN")
    course = _course(db_session, "Trail", event_type="trail")
    _part(db_session, ath, course, "1")
    db_session.flush()

    assert athlete_repository.club_rank(db_session, ath.id, federal_only=False) == (1, 1)
    assert athlete_repository.club_rank(db_session, ath.id, federal_only=True) is None


# ── get_by_identity_keys_batch (#706, #907) ─────────────────────────────────


def test_get_by_identity_keys_batch_retrouve_toutes_les_cles_en_une_requete(db_session):
    a1 = athlete_repository.get_or_create(db_session, nom="DUPONT", prenom="Jean")
    a2 = athlete_repository.get_or_create(db_session, nom="MARTIN", prenom="Paul")
    db_session.flush()

    found = athlete_repository.get_by_identity_keys_batch(db_session, [("dupont", "jean"), ("martin", "paul")])

    assert found == {("dupont", "jean"): a1, ("martin", "paul"): a2}


def test_get_by_identity_keys_batch_omet_les_cles_absentes(db_session):
    athlete_repository.get_or_create(db_session, nom="DUPONT", prenom="Jean")
    db_session.flush()

    found = athlete_repository.get_by_identity_keys_batch(
        db_session, [("dupont", "jean"), ("inconnu", "personne")]
    )

    assert list(found.keys()) == [("dupont", "jean")]


def test_get_by_identity_keys_batch_sans_cle_ne_requete_rien(db_session):
    assert athlete_repository.get_by_identity_keys_batch(db_session, []) == {}


# ── create_batch (#706) ──────────────────────────────────────────────────────


def test_create_batch_rend_la_fiche_existante_d_une_identite_deja_connue(db_session):
    """#981 : une création concurrente déjà commitée n'est ni un doublon ni une erreur."""
    existante = athlete_repository.get_or_create(db_session, nom="LETORT", prenom="Léo", club="TCN")
    db_session.commit()

    created, inserted = athlete_repository.create_batch(
        db_session, [{"nom": "LETORT", "prenom": "Leo"}, {"nom": "NOUVEAU", "prenom": "Nino"}]
    )

    assert created[0] is existante
    assert created[1].nom == "NOUVEAU" and created[1].id is not None
    assert inserted == {created[1].id}
    assert len(athlete_repository.search(db_session, page_size=50, hide_pending_only=False)) == 2


def test_create_batch_rend_une_seule_fiche_pour_deux_graphies_du_meme_appel(db_session):
    created, inserted = athlete_repository.create_batch(
        db_session, [{"nom": "LETORT", "prenom": "Léo"}, {"nom": "letort", "prenom": "LEO"}]
    )

    assert created[0] is created[1]
    assert inserted == {created[0].id}


def test_create_batch_refuse_un_champ_qu_il_n_ecrit_pas(db_session):
    import pytest

    with pytest.raises(ValueError, match="club_locked"):
        athlete_repository.create_batch(db_session, [{"nom": "X", "prenom": "Y", "club_locked": True}])


def test_create_homonym_takes_the_next_rank(db_session):
    """#967 : un homonyme distingué prend le rang suivant de sa clé."""
    principal = athlete_repository.get_or_create(db_session, nom="MARTIN", prenom="Thomas")

    first = athlete_repository.create_homonym(db_session, {"nom": "MARTIN", "prenom": "Thomas", "club": "A"})
    second = athlete_repository.create_homonym(db_session, {"nom": "Martin", "prenom": "THOMAS"})

    assert (principal.homonym_rank, first.homonym_rank, second.homonym_rank) == (0, 1, 2)
    assert first.club == "A"


def test_create_homonym_retries_when_the_rank_is_taken(db_session, monkeypatch):
    """Un import concurrent a pris le rang lu : l'insertion retente au suivant."""
    from app.models.athlete import Athlete

    athlete_repository.get_or_create(db_session, nom="MARTIN", prenom="Thomas")
    db_session.add(Athlete(nom="MARTIN", prenom="Thomas", homonym_rank=1))
    db_session.flush()
    lectures = iter([0, 1])
    monkeypatch.setattr(athlete_repository, "_highest_homonym_rank", lambda db, key: next(lectures))

    homonym = athlete_repository.create_homonym(db_session, {"nom": "MARTIN", "prenom": "Thomas"})

    assert homonym.homonym_rank == 2


def test_create_batch_garde_les_fiches_sans_identite_distinctes(db_session):
    created, _ = athlete_repository.create_batch(db_session, [{"nom": "?", "prenom": ""}, {"nom": "-", "prenom": ""}])

    assert created[0].id != created[1].id


def test_create_batch_cree_toutes_les_fiches_et_leur_id_est_peuple(db_session):
    created, _ = athlete_repository.create_batch(
        db_session,
        [
            {"nom": "NOUVEAU", "prenom": "Nino", "club": "TCN"},
            {"nom": "AUTRE", "prenom": "Alice", "gender": "F"},
        ],
    )

    assert [a.nom for a in created] == ["NOUVEAU", "AUTRE"]
    assert all(a.id is not None for a in created)
    assert created[0].club == "TCN"
    assert created[1].gender == "F"


def test_create_batch_liste_vide_ne_cree_rien(db_session):
    assert athlete_repository.create_batch(db_session, []) == ([], set())


def _relais_attribue(db_session):
    course = course_repository.get_or_create(
        db_session, name="Relais", event_date=date(2026, 6, 1), event_type="triathlon-s",
        is_relay=True,
    )
    jean = athlete_repository.get_or_create(db_session, nom="DUPONT", prenom="Jean", club="TCN")
    paul = athlete_repository.get_or_create(db_session, nom="MARTIN", prenom="Paul", club="TCN")
    participation = _part(db_session, jean, course, "7", is_relay=True)
    participation_repository.replace_teammates(db_session, participation, [jean.id, paul.id])
    return course, jean, paul


def test_delete_orphans_among_epargne_un_equipier_de_relais(db_session):
    _, _, paul = _relais_attribue(db_session)

    assert athlete_repository.delete_orphans_among(db_session, [paul.id]) == []


def test_only_on_course_compte_un_equipier_de_relais(db_session):
    course, jean, paul = _relais_attribue(db_session)

    assert athlete_repository.only_on_course(db_session, course.id) == sorted([jean.id, paul.id])


def _only_on_course_fixture(db_session):
    """Every shape `only_on_course` must tell apart, keyed by the expected verdict."""
    from app.models.volunteer_action import VolunteerAction

    target = _course(db_session, "Target")
    other = _course(db_session, "Other")
    people = {
        name: athlete_repository.get_or_create(db_session, nom=name, prenom="X")
        for name in (
            "SOLO", "TWICE", "SHARED", "LEADER", "MATE_SOLO_ELSEWHERE",
            "SOLO_MATE_ELSEWHERE", "HOLDER_ONLY_ELSEWHERE", "HOLDER_ONLY_HERE",
            "MATE_OF_UNCREDITED", "ONLY_ELSEWHERE", "VOLUNTEER", "STRANGER",
        )
    }
    db_session.flush()
    _part(db_session, people["SOLO"], target, "1")
    _part(db_session, people["TWICE"], target, "2")
    _part(db_session, people["TWICE"], target, "3")
    _part(db_session, people["SHARED"], target, "4")
    _part(db_session, people["SHARED"], other, "4")
    relay_here = _part(db_session, people["LEADER"], target, "5", is_relay=True)
    participation_repository.replace_teammates(
        db_session, relay_here, [people["LEADER"].id, people["MATE_SOLO_ELSEWHERE"].id]
    )
    _part(db_session, people["MATE_SOLO_ELSEWHERE"], other, "5")
    _part(db_session, people["SOLO_MATE_ELSEWHERE"], target, "6")
    relay_elsewhere = _part(db_session, people["ONLY_ELSEWHERE"], other, "6", is_relay=True)
    participation_repository.replace_teammates(
        db_session, relay_elsewhere, [people["ONLY_ELSEWHERE"].id, people["SOLO_MATE_ELSEWHERE"].id]
    )
    # The holder of a composed relay is credited only if listed among the teammates.
    _part(db_session, people["HOLDER_ONLY_ELSEWHERE"], target, "7")
    uncredited_elsewhere = _part(
        db_session, people["HOLDER_ONLY_ELSEWHERE"], other, "7b", is_relay=True
    )
    participation_repository.replace_teammates(
        db_session, uncredited_elsewhere, [people["ONLY_ELSEWHERE"].id]
    )
    uncredited_here = _part(db_session, people["HOLDER_ONLY_HERE"], target, "8", is_relay=True)
    participation_repository.replace_teammates(
        db_session, uncredited_here, [people["MATE_OF_UNCREDITED"].id]
    )
    _part(db_session, people["VOLUNTEER"], target, "9")
    db_session.add(VolunteerAction(athlete_id=people["VOLUNTEER"].id, season=2026))
    db_session.flush()
    return target, people


def test_only_on_course_tells_every_credit_shape_apart(db_session):
    target, people = _only_on_course_fixture(db_session)

    expected = ["SOLO", "TWICE", "LEADER", "HOLDER_ONLY_ELSEWHERE", "MATE_OF_UNCREDITED"]
    assert athlete_repository.only_on_course(db_session, target.id) == sorted(
        people[name].id for name in expected
    )


def test_only_on_course_runs_a_single_query(db_session):
    """#1581: the other courses' credits stay in the database."""
    from sqlalchemy import event

    target, _ = _only_on_course_fixture(db_session)
    statements = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    engine = db_session.get_bind()
    event.listen(engine, "after_cursor_execute", capture)
    try:
        athlete_repository.only_on_course(db_session, target.id)
    finally:
        event.remove(engine, "after_cursor_execute", capture)

    assert len(statements) == 1, statements


def test_club_roster_credite_chaque_equipier_d_un_relais(db_session):
    _relais_attribue(db_session)
    db_session.flush()

    comptes = {a.nom: count for a, count, *_ in athlete_repository.club_roster(db_session)}

    assert comptes == {"DUPONT": 1, "MARTIN": 1}


def test_club_roster_ne_compte_pas_un_podium_de_relais_parmi_les_podiums_individuels(db_session):
    """#894, spec FR-011 : le relais reste compté en volume, pas en podiums."""
    course, jean, _ = _relais_attribue(db_session)
    relais = participation_repository.list_for_course(db_session, course.id)[0]
    relais.rank_overall = 2
    db_session.flush()

    lignes = {a.nom: rest for a, *rest in athlete_repository.club_roster(db_session)}

    assert lignes["DUPONT"] == [1, 0, 0, 0, 0]
    assert lignes["MARTIN"] == [1, 0, 0, 0, 0]


def test_compte_de_saison_credite_un_equipier_de_relais(db_session):
    """#894 — même base que `list_for_athlete` et `season_quota` (#845)."""
    _relais_attribue(db_session)
    db_session.flush()

    lignes = athlete_repository.list_with_season_participation_count(db_session, seasons=[])

    assert {a.nom: total for a, total, *_ in lignes} == {"DUPONT": 1, "MARTIN": 1}


def test_recherche_compte_le_relais_d_un_equipier(db_session):
    _relais_attribue(db_session)
    db_session.flush()

    ((athlete, compte),) = athlete_repository.search_by_relevance(db_session, term="MARTIN", hide_pending_only=False)

    assert (athlete.nom, compte) == ("MARTIN", 1)


def test_club_rank_trouve_un_equipier_de_relais(db_session):
    _, _, paul = _relais_attribue(db_session)
    db_session.flush()

    assert athlete_repository.club_rank(db_session, paul.id) is not None


def test_club_composition_compte_chaque_equipier_de_relais(db_session):
    _relais_attribue(db_session)
    db_session.flush()

    assert len(athlete_repository.club_composition(db_session)) == 2


def test_club_roster_excludes_a_podium_when_only_the_course_is_a_relay(db_session):
    """Revue #1001 : une épreuve marquée relais à la main, résultat au drapeau
    `is_relay` faux, compte toujours comme relais (FR-011)."""
    course, _, _ = _relais_attribue(db_session)
    relais = participation_repository.list_for_course(db_session, course.id)[0]
    relais.is_relay = False
    relais.rank_overall = 1
    db_session.flush()

    lignes = {a.nom: rest for a, *rest in athlete_repository.club_roster(db_session)}

    assert lignes["DUPONT"] == [1, 0, 0, 0, 0]
    assert lignes["MARTIN"] == [1, 0, 0, 0, 0]


def test_search_admin_counts_a_relay_for_a_non_carrier_teammate(db_session):
    _relais_attribue(db_session)
    db_session.flush()

    ((athlete, compte),) = athlete_repository.search_admin(db_session, search="MARTIN")

    assert (athlete.nom, compte) == ("MARTIN", 1)



def test_orphan_delete_rechecks_participations_at_delete_time(db_session, monkeypatch):
    """A participation inserted between the SELECT and the DELETE keeps its athlete (#1100)."""
    from app.models.athlete import Athlete

    orphelin = athlete_repository.get_or_create(db_session, nom="SEUL", prenom="S", club="TCN")
    course = course_repository.get_or_create(
        db_session, name="Tri", event_date=date(2026, 5, 16), event_type="triathlon-m"
    )
    db_session.flush()
    requete_select = type(db_session.query(Athlete.id))
    all_original = requete_select.all

    def _select_puis_insertion_concurrente(self):
        lignes = all_original(self)
        if not getattr(_select_puis_insertion_concurrente, "fait", False):
            _select_puis_insertion_concurrente.fait = True
            _part(db_session, orphelin, course, "1")
            db_session.flush()
        return lignes

    monkeypatch.setattr(requete_select, "all", _select_puis_insertion_concurrente)

    athlete_repository.delete_orphans(db_session)

    assert db_session.get(Athlete, orphelin.id) is not None



def test_apply_updates_never_writes_back_a_column_it_was_not_asked_to_change(db_session):
    """#980, revue : une mise à jour du seul genre ne doit pas réécrire le club
    lu en début d'import, qu'un import concurrent ou un admin a pu changer."""
    from sqlalchemy import text

    from app.models.athlete import Athlete

    athlete = athlete_repository.get_or_create(db_session, nom="CONC", prenom="Urrent", club="ANCIEN")
    db_session.flush()
    # Écriture concurrente, en SQL brut : l'instance en mémoire garde « ANCIEN ».
    db_session.execute(text("UPDATE athletes SET club = 'NOUVEAU' WHERE id = :id"), {"id": athlete.id})

    athlete_repository.apply_updates(db_session, [(athlete, {"gender": "F"})])

    db_session.expire_all()
    relu = db_session.get(Athlete, athlete.id)
    assert (relu.club, relu.gender) == ("NOUVEAU", "F")


def test_every_write_path_stores_the_identity_keys(db_session):
    """#907 : les clés suivent le nom et le prénom quel que soit le chemin d'écriture."""
    created = athlete_repository.get_or_create(db_session, nom="LE GLOANIC", prenom="Léo")
    [batched], _ = athlete_repository.create_batch(db_session, [{"nom": "L'APPARTIEN", "prenom": ""}])
    assert (created.last_name_key, created.first_name_key, created.homonym_rank) == ("legloanic", "leo", 0)
    assert (batched.last_name_key, batched.first_name_key) == ("lappartien", "")


def test_renaming_an_athlete_recomputes_its_keys(db_session):
    athlete = athlete_repository.get_or_create(db_session, nom="RONFLE", prenom="Maeva")
    athlete_repository.update_identity(db_session, athlete, nom="RONFLÉ", prenom="Maëva-Lou")
    assert (athlete.last_name_key, athlete.first_name_key) == ("ronfle", "maevalou")


def test_the_batch_lookup_returns_only_principal_records(db_session):
    from app.models.athlete import Athlete

    principal = athlete_repository.get_or_create(
        db_session, nom="MARTIN", prenom="Paul", birth_date=date(1990, 1, 1)
    )
    db_session.add(Athlete(nom="MARTIN", prenom="Paul", homonym_rank=1))
    db_session.flush()

    found = athlete_repository.get_by_identity_keys_batch(db_session, [("martin", "paul"), (None, None)])

    assert found == {("martin", "paul"): principal}


def test_fallback_finds_swapped_and_concatenated_records(db_session):
    swapped = athlete_repository.get_or_create(db_session, nom="ALEXANDER", prenom="Moriarty")
    split = athlete_repository.get_or_create(db_session, nom="DUPONT", prenom="Jean")
    concatenated = athlete_repository.get_or_create(db_session, nom="DURAND PAUL", prenom="")

    matches, ambiguous = athlete_repository.find_fallback_matches(
        db_session, [("moriarty", "alexander"), ("dupontjean", ""), ("durand", "paul"), ("inconnu", "x")]
    )

    assert matches == {
        ("moriarty", "alexander"): swapped, ("dupontjean", ""): split, ("durand", "paul"): concatenated
    }
    assert ambiguous == {}


def test_fallback_refuses_to_guess_between_several_records(db_session):
    first = athlete_repository.get_or_create(db_session, nom="DUPONT", prenom="Jean")
    second = athlete_repository.get_or_create(db_session, nom="JEAN", prenom="Dupont")

    matches, ambiguous = athlete_repository.find_fallback_matches(db_session, [("dupontjean", "")])

    assert matches == {}
    assert ambiguous == {("dupontjean", ""): sorted([first.id, second.id])}


def test_a_name_without_identity_stores_no_key(db_session):
    athlete = athlete_repository.get_or_create(db_session, nom="?", prenom="")
    assert (athlete.last_name_key, athlete.first_name_key) == (None, None)


def test_get_all_ranks_by_identity_keys_returns_homonyms_too(db_session):
    principal = Athlete(nom="MARTIN", prenom="Anne")
    homonym = Athlete(nom="Martin", prenom="Anne", homonym_rank=1)
    other = Athlete(nom="DURAND", prenom="Paul")
    db_session.add_all([principal, homonym, other])
    db_session.flush()

    found = athlete_repository.get_all_ranks_by_identity_keys(
        db_session, [("martin", "anne"), ("absent", "x"), (None, None)]
    )

    assert sorted(a.id for a in found[("martin", "anne")]) == sorted([principal.id, homonym.id])
    assert ("absent", "x") not in found


def _course_k(db, name, *, is_relay=False):
    return course_repository.get_or_create(
        db, name=name, event_date=date(2026, 5, 16), event_type="triathlon-m", is_relay=is_relay
    )


def _record(db, nom="MARTIN", prenom="Thomas", **fields) -> Athlete:
    athlete = Athlete(nom=nom, prenom=prenom, **fields)
    db.add(athlete)
    db.flush()
    return athlete


def test_member_records_carry_a_tcn_result_or_a_linked_licence(db_session):
    counted, licensed, outsider, pending = (_record(db_session, n) for n in ("A", "B", "C", "D"))
    participation_repository.create(
        db_session, athlete_id=counted.id, course_id=_course_k(db_session, "Tri A").id, club="TCN"
    )
    db_session.add(ClubMember(season=2026, nom="B", prenom="Thomas", athlete_id=licensed.id,
                              link_status="auto", source="fftri"))
    db_session.add(ClubMember(season=2026, nom="D", prenom="Thomas", athlete_id=pending.id,
                              link_status="ambiguous", source="fftri"))
    db_session.flush()

    assert athlete_repository.member_record_ids(db_session) == {counted.id, licensed.id}
    assert athlete_repository.member_record_ids(db_session, [counted.id, outsider.id]) == {counted.id}


def test_club_labels_count_validated_individual_results(db_session):
    athlete = _record(db_session)
    for name, club in (("Tri A", "TCN"), ("Tri B", "Vendôme Triathlon"), ("Tri C", "Vendôme Triathlon")):
        participation_repository.create(
            db_session, athlete_id=athlete.id, course_id=_course_k(db_session, name).id, club=club
        )
    participation_repository.create(
        db_session, athlete_id=athlete.id, course_id=_course_k(db_session, "Relais", is_relay=True).id,
        club="Relais Club", is_relay=True,
    )
    participation_repository.create(
        db_session, athlete_id=athlete.id, course_id=_course_k(db_session, "Tri D").id,
        club="En attente", is_pending_validation=True,
    )
    single = _record(db_session, "SEUL")
    participation_repository.create(
        db_session, athlete_id=single.id, course_id=_course_k(db_session, "Tri A").id, club="TCN"
    )

    assert athlete_repository.club_labels_by_athlete(db_session, [athlete.id]) == {
        athlete.id: {"TCN": 1, "Vendôme Triathlon": 2},
    }
    assert set(athlete_repository.club_labels_by_athlete(db_session)) == {athlete.id}


def test_homonyms_of_a_key_are_listed_by_rank(db_session):
    principal = _record(db_session)
    second = athlete_repository.create_homonym(db_session, {"nom": "MARTIN", "prenom": "Thomas"})
    third = athlete_repository.create_homonym(db_session, {"nom": "MARTIN", "prenom": "Thomas"})
    athlete_repository.create_homonym(db_session, {"nom": "DURAND", "prenom": "Léa"})
    other = athlete_repository.create_homonym(db_session, {"nom": "DURAND", "prenom": "Léa"})

    homonyms = athlete_repository.homonyms_of(db_session, [("martin", "thomas"), ("durand", "lea"), ("x", "y")])

    assert {key: [a.id for a in found] for key, found in homonyms.items()} == {
        ("martin", "thomas"): [second.id, third.id], ("durand", "lea"): [other.id],
    }
    assert principal.homonym_rank == 0


def test_pair_facts_refuse_a_team_and_a_person_like_the_merge_does(db_session):
    """#1192 : la revue des identités et la reprise jugent comme `athlete_merge.blocking_reason`."""
    person = Athlete(nom="DANIEL", prenom="Jacques")
    team = Athlete(nom="JACQUES", prenom="& DANIEL")
    other_team = Athlete(nom="JACQUES /", prenom="DANIEL", homonym_rank=1)
    db_session.add_all([person, team, other_team])
    db_session.flush()

    facts = athlete_repository.pair_facts(db_session, [(person.id, team.id), (team.id, other_team.id)])

    assert facts[(person.id, team.id)].refusal == "team_and_person"
    assert facts[(person.id, team.id)].blocked
    assert facts[(team.id, other_team.id)].refusal is None


# ── Licencié rattaché, club de fiche quelconque (#1231) ─────────────────────


def _licence(db, athlete, season):
    db.add(ClubMember(season=season, nom=athlete.nom, prenom=athlete.prenom, athlete_id=athlete.id,
                      link_status="auto", source="fftri"))
    db.flush()


def _city_records(db_session):
    """Deux fiches au club de fiche « ville », dont une seule licenciée pour la saison 2025."""
    course = _epreuve_datee(db_session, "Licence", date(2026, 3, 1))
    licensed = _record(db_session, "LICENCIE", club="LE PERREUX-SUR-MARNE (94170)")
    outsider = _record(db_session, "VOISIN", club="LE PERREUX-SUR-MARNE (94170)")
    _inscrit_club(db_session, licensed, course, "1", club=None)
    _inscrit_club(db_session, outsider, course, "2", club=None)
    _licence(db_session, licensed, 2025)
    return licensed, outsider


def _season_names(db_session, seasons):
    return [a.nom for a, *_ in athlete_repository.list_with_season_participation_count(
        db_session, seasons=seasons, club_only=True
    )]


def test_saison_club_only_lists_a_licensed_member_whatever_the_record_club(db_session):
    _city_records(db_session)

    assert _season_names(db_session, [2025]) == ["LICENCIE"]
    assert _season_names(db_session, []) == ["LICENCIE"]


def test_saison_club_only_needs_a_licence_for_the_requested_season(db_session):
    licensed, _outsider = _city_records(db_session)
    _inscrit_club(db_session, licensed, _epreuve_datee(db_session, "Avant", date(2024, 10, 1)), "3", club=None)

    assert _season_names(db_session, [2024]) == []


def test_club_search_lists_a_licensed_member_whatever_the_record_club(db_session):
    _city_records(db_session)

    assert [a.nom for a in athlete_repository.search(db_session, club_only=True, hide_pending_only=False)] == ["LICENCIE"]
    assert [a.nom for a, _ in athlete_repository.search_by_relevance(
        db_session, term="i", club_only=True, hide_pending_only=False
    )] == ["LICENCIE"]


def test_club_roster_and_rank_list_a_licensed_member_whatever_the_record_club(db_session):
    from app.repositories import tcn_count_repository

    licensed, outsider = _city_records(db_session)
    tcn_count_repository.recompute_counts_for_tcn(db_session)

    assert [a.nom for a, *_ in athlete_repository.club_roster(db_session)] == ["LICENCIE"]
    assert athlete_repository.club_rank(db_session, licensed.id) == (1, 1)
    assert athlete_repository.club_rank(db_session, outsider.id) is None


def test_search_by_relevance_counts_a_relay_once_for_its_carrier(db_session):
    _relais_attribue(db_session)
    db_session.flush()

    ((athlete, compte),) = athlete_repository.search_by_relevance(db_session, term="DUPONT", hide_pending_only=False)

    assert (athlete.nom, compte) == ("DUPONT", 1)


def test_search_by_relevance_counts_only_the_matched_athletes_participations(db_session):
    """#1392: the count is correlated to each matched athlete, so PostgreSQL reads
    their participations through the athlete_id indexes instead of materialising
    every credit of the table."""
    from sqlalchemy import event

    statements = []
    engine = db_session.get_bind()

    def capture(conn, cursor, statement, *args):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", capture)
    try:
        athlete_repository.search_by_relevance(db_session, term="herr", hide_pending_only=False)
    finally:
        event.remove(engine, "before_cursor_execute", capture)

    (sql,) = [s for s in statements if "participation_teammates" in s]
    assert "participation_teammates.athlete_id = athletes.id" in sql, sql
    assert "participations_1.athlete_id = athletes.id" in sql, sql
    assert "participation_teammates, athletes" not in sql, sql


@pytest.mark.parametrize(("nom", "prenom"), [
    (anonymous_name(12, "34", 1), ""),
    (anonymous_name(12, None, 34), ""),
    ("Anonyme 1234-34", ""),
    ("?DOSSARD #9934", ""),
    ("", "?Dossard #9934"),
    ("?DOSSARD", "#9934"),
    ("#9934", "?Dossard"),
])
def test_search_by_relevance_leaves_out_records_that_stand_for_no_person(db_session, nom, prenom):
    athlete_repository.get_or_create(db_session, nom=nom, prenom=prenom)

    assert athlete_repository.search_by_relevance(db_session, term="34", hide_pending_only=False) == []
    assert [a.nom for a, _ in athlete_repository.search_admin(db_session, search="34")] == [nom]


@pytest.mark.parametrize(("nom", "prenom"), [
    ("ANONYME", "Camille"), ("Anonyme Testeur", "Camille"), ("TESTANONYME", ""), ("Anonyme", ""),
])
def test_search_by_relevance_still_finds_a_person_named_anonyme(db_session, nom, prenom):
    athlete_repository.get_or_create(db_session, nom=nom, prenom=prenom)

    ((athlete, _),) = athlete_repository.search_by_relevance(db_session, term="anonyme", hide_pending_only=False)
    assert athlete.nom == nom


def test_search_by_relevance_applies_its_limit_after_leaving_records_out(db_session):
    for bib in range(3):
        athlete_repository.get_or_create(db_session, nom=anonymous_name(1, str(bib), 0), prenom="")
    athlete_repository.get_or_create(db_session, nom="ZELIE 1", prenom="Camille")

    ((athlete, _),) = athlete_repository.search_by_relevance(db_session, term="1", limit=1, hide_pending_only=False)
    assert athlete.nom == "ZELIE 1"
