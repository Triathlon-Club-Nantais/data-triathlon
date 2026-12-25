"""Les gestes correctifs d'un administrateur (#117).

Le fil de tous ces tests : **un refus ne laisse aucune trace, ni en base ni au
journal** (FR-015), et **une demande sans effet n'est pas un geste** (FR-012).
"""
import threading
import time
from datetime import date

import pytest

from app.core.config import Settings
from app.core.exceptions import DomainError, DuplicateError, NotFoundError
from app.core.time import utcnow
from app.models.athlete_alias import AthleteAlias
from app.models.result_claim import STATUS_PENDING, ResultClaim
from app.repositories import (
    admin_action_log_repository,
    athlete_repository,
    course_repository,
    course_source_repository,
    participation_repository,
    user_repository,
    volunteer_action_repository,
)
from app.scrapers.base import FanoutTrace, ScrapedResult
from app.services import (
    admin_actions,
    course_locks,
    course_rescrape_service,
    deadlock,
    import_dispatch,
    sse_relay,
)


@pytest.fixture
def auteur(db_session):
    user = user_repository.create(db_session, email="admin@exemple.fr")
    db_session.flush()
    return user


def _epreuve(db_session, nom="Triathlon de Nantes", event_date=date(2026, 5, 17), event_type="triathlon-m"):
    course = course_repository.get_or_create(
        db_session,
        name=nom,
        event_date=event_date,
        event_type=event_type,
        source_url=f"https://k/{nom}",
        provider="klikego",
    )
    db_session.flush()
    return course


def _coureur(db_session, nom, prenom="Coureur", birth_date=None, club=None):
    athlete = athlete_repository.get_or_create(
        db_session, nom=nom, prenom=prenom, birth_date=birth_date, club=club
    )
    db_session.flush()
    return athlete


def _inscrit(db_session, athlete, course, dossard="1"):
    ligne = participation_repository.create(
        db_session, athlete_id=athlete.id, course_id=course.id, bib_number=dossard
    )
    db_session.flush()
    return ligne


def _journal(db_session, entity_type, entity_id):
    return admin_action_log_repository.list_for_entity(
        db_session, entity_type=entity_type, entity_id=entity_id
    )


# --- Supprimer une épreuve (US1) --------------------------------------------


def test_delete_course_emporte_ses_resultats(db_session, auteur):
    course = _epreuve(db_session)
    _inscrit(db_session, _coureur(db_session, "UN"), course, "1")
    _inscrit(db_session, _coureur(db_session, "DEUX"), course, "2")
    course_id = course.id

    admin_actions.delete_course(db_session, course_id=course_id, user_id=auteur.id)

    assert course_repository.get(db_session, course_id) is None
    assert participation_repository.count_for_course(db_session, course_id) == 0


def test_delete_course_purge_les_fiches_devenues_vides(db_session, auteur):
    """FR-022 — mais **seulement** celles qui perdent leur dernier résultat."""
    cible = _epreuve(db_session, "Cible")
    autre = _epreuve(db_session, "Autre", date(2026, 6, 1))
    exclusif = _coureur(db_session, "EXCLUSIF")
    partage = _coureur(db_session, "PARTAGE")
    _inscrit(db_session, exclusif, cible, "1")
    _inscrit(db_session, partage, cible, "2")
    _inscrit(db_session, partage, autre, "2")

    admin_actions.delete_course(db_session, course_id=cible.id, user_id=auteur.id)

    assert athlete_repository.get(db_session, exclusif.id) is None
    assert athlete_repository.get(db_session, partage.id) is not None


def test_delete_course_consigne_le_geste(db_session, auteur):
    """FR-013 — la trace nomme l'épreuve : un identifiant mort ne désigne rien."""
    course = _epreuve(db_session)
    exclusif = _coureur(db_session, "EXCLUSIF")
    _inscrit(db_session, exclusif, course, "1")
    course_id, exclusif_id = course.id, exclusif.id

    admin_actions.delete_course(db_session, course_id=course_id, user_id=auteur.id)

    entrees = _journal(db_session, "course", course_id)
    assert len(entrees) == 1
    entree = entrees[0]
    assert entree.action == "course.delete"
    assert entree.user_id == auteur.id
    assert entree.payload["name"] == "Triathlon de Nantes"
    assert entree.payload["participations_deleted"] == 1
    assert entree.payload["athletes_purged"] == [exclusif_id]


def test_delete_course_sur_epreuve_inexistante_refuse_et_n_ecrit_rien(db_session, auteur):
    from app.models.admin_action_log import AdminActionLog

    with pytest.raises(NotFoundError):
        admin_actions.delete_course(db_session, course_id=4242, user_id=auteur.id)

    assert db_session.query(AdminActionLog).count() == 0


def test_delete_course_n_emporte_aucun_orphelin_preexistant(db_session, auteur):
    """Le geste reste dans son périmètre : il ne fait pas le ménage de la base.

    Un orphelin antérieur, sans rapport avec l'épreuve, doit survivre — sinon la
    trace du geste devient fausse et la suppression déborde de ce qu'elle annonce.
    """
    course = _epreuve(db_session)
    _inscrit(db_session, _coureur(db_session, "INSCRIT"), course, "1")
    orphelin_anterieur = _coureur(db_session, "ORPHELIN-ANTERIEUR")

    admin_actions.delete_course(db_session, course_id=course.id, user_id=auteur.id)

    assert athlete_repository.get(db_session, orphelin_anterieur.id) is not None


# --- L'ampleur annoncée est l'ampleur réelle (SC-007) ------------------------


def test_l_impact_annonce_est_exactement_ce_qui_est_supprime(db_session, auteur):
    """SC-007 — le test qui empêche les deux définitions de diverger.

    L'impact et la purge doivent venir de la même fonction de repository. S'ils
    divergent, la modale de confirmation ment sur un geste sans retour arrière.
    """
    cible = _epreuve(db_session, "Cible")
    autre = _epreuve(db_session, "Autre", date(2026, 6, 1))
    for indice in range(3):
        _inscrit(db_session, _coureur(db_session, f"EXCLUSIF{indice}"), cible, str(indice))
    partage = _coureur(db_session, "PARTAGE")
    _inscrit(db_session, partage, cible, "9")
    _inscrit(db_session, partage, autre, "9")
    avant = athlete_repository.search(db_session, page_size=500, hide_pending_only=False)

    impact = admin_actions.course_deletion_impact(db_session, course_id=cible.id)
    admin_actions.delete_course(db_session, course_id=cible.id, user_id=auteur.id)

    apres = athlete_repository.search(db_session, page_size=500, hide_pending_only=False)
    assert impact["participations"] == 4
    assert impact["athletes"] == 3
    assert len(avant) - len(apres) == impact["athletes"]


def test_l_impact_ne_modifie_rien(db_session, auteur):
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "INTACT")
    _inscrit(db_session, coureur, course, "1")

    admin_actions.course_deletion_impact(db_session, course_id=course.id)

    assert course_repository.get(db_session, course.id) is not None
    assert athlete_repository.get(db_session, coureur.id) is not None
    assert participation_repository.count_for_course(db_session, course.id) == 1


def test_l_impact_sur_epreuve_inexistante_refuse(db_session):
    with pytest.raises(NotFoundError):
        admin_actions.course_deletion_impact(db_session, course_id=4242)


# --- Rattacher un résultat (US2) --------------------------------------------


def _duo(db_session):
    course = _epreuve(db_session, "Rattachement")
    source = _coureur(db_session, "SOURCE")
    cible = _coureur(db_session, "CIBLE")
    ligne = _inscrit(db_session, source, course, "1")
    return course, source, cible, ligne


def test_reassign_deplace_le_resultat(db_session, auteur):
    course, source, cible, ligne = _duo(db_session)

    admin_actions.reassign_participation(
        db_session, participation_id=ligne.id, athlete_id=cible.id, user_id=auteur.id
    )

    assert participation_repository.get(db_session, ligne.id).athlete_id == cible.id
    assert [p.id for p in participation_repository.list_for_athlete(db_session, cible.id)] == [
        ligne.id
    ]


def test_reassign_purge_la_fiche_source_devenue_vide(db_session, auteur):
    course, source, cible, ligne = _duo(db_session)
    source_id = source.id

    admin_actions.reassign_participation(
        db_session, participation_id=ligne.id, athlete_id=cible.id, user_id=auteur.id
    )

    assert athlete_repository.get(db_session, source_id) is None


def test_reassign_epargne_une_source_encore_pourvue(db_session, auteur):
    course, source, cible, ligne = _duo(db_session)
    autre = _epreuve(db_session, "Autre", date(2026, 7, 1))
    _inscrit(db_session, source, autre, "1")
    source_id = source.id

    admin_actions.reassign_participation(
        db_session, participation_id=ligne.id, athlete_id=cible.id, user_id=auteur.id
    )

    assert athlete_repository.get(db_session, source_id) is not None


def test_reassign_consigne_l_origine_et_la_destination(db_session, auteur):
    """AC3 — une trace qui ne dirait pas d'où vient le résultat serait illisible."""
    course, source, cible, ligne = _duo(db_session)
    source_id, cible_id = source.id, cible.id

    admin_actions.reassign_participation(
        db_session, participation_id=ligne.id, athlete_id=cible_id, user_id=auteur.id
    )

    entrees = _journal(db_session, "participation", ligne.id)
    assert len(entrees) == 1
    assert entrees[0].action == "participation.reassign"
    assert entrees[0].payload["from_athlete_id"] == source_id
    assert entrees[0].payload["to_athlete_id"] == cible_id
    assert entrees[0].payload["athletes_purged"] == [source_id]


def test_reassign_vers_un_coureur_deja_classe_refuse(db_session, auteur):
    """FR-006 — sinon la même personne apparaît deux fois au classement."""
    from app.core.exceptions import DuplicateError

    course, source, cible, ligne = _duo(db_session)
    _inscrit(db_session, cible, course, "2")

    with pytest.raises(DuplicateError):
        admin_actions.reassign_participation(
            db_session, participation_id=ligne.id, athlete_id=cible.id, user_id=auteur.id
        )

    assert participation_repository.get(db_session, ligne.id).athlete_id == source.id


def test_reassign_vers_un_coureur_inconnu_refuse(db_session, auteur):
    course, source, cible, ligne = _duo(db_session)

    with pytest.raises(NotFoundError):
        admin_actions.reassign_participation(
            db_session, participation_id=ligne.id, athlete_id=4242, user_id=auteur.id
        )

    assert participation_repository.get(db_session, ligne.id).athlete_id == source.id


def test_reassign_d_un_resultat_inconnu_refuse(db_session, auteur):
    with pytest.raises(NotFoundError):
        admin_actions.reassign_participation(
            db_session, participation_id=4242, athlete_id=1, user_id=auteur.id
        )


def test_reassign_vers_le_coureur_deja_porteur_ne_consigne_rien(db_session, auteur):
    """FR-012 — une demande qui ne change rien n'est pas un geste.

    Elle réussit (l'état voulu est l'état atteint), mais le journal ne se
    remplit pas de non-événements.
    """
    course, source, cible, ligne = _duo(db_session)

    admin_actions.reassign_participation(
        db_session, participation_id=ligne.id, athlete_id=source.id, user_id=auteur.id
    )

    assert participation_repository.get(db_session, ligne.id).athlete_id == source.id
    assert _journal(db_session, "participation", ligne.id) == []


# --- Supprimer un résultat (#439, US2) --------------------------------------


def _resultat_complet(db_session):
    """Un résultat renseigné : le journal doit permettre de le relire entier."""
    course = _epreuve(db_session, "Suppression", date(2026, 3, 8))
    athlete = _coureur(db_session, "EFFACE", "Éva")
    ligne = participation_repository.create(
        db_session,
        athlete_id=athlete.id,
        course_id=course.id,
        bib_number="17",
        club="TCN",
        rank_overall=12,
        total_time="01:59:00",
    )
    db_session.flush()
    return course, athlete, ligne


def test_delete_participation_retire_la_ligne(db_session, auteur):
    course, athlete, ligne = _resultat_complet(db_session)

    admin_actions.delete_participation(
        db_session, participation_id=ligne.id, user_id=auteur.id
    )

    assert participation_repository.get(db_session, ligne.id) is None


def test_delete_participation_decremente_les_compteurs_denormalises(db_session, auteur):
    """#623 — la ligne comptait (club TCN, non pendante) : les deux
    compteurs de son épreuve doivent redescendre à zéro avec elle."""
    course, _athlete, ligne = _resultat_complet(db_session)
    course.participation_count, course.tcn_count = 1, 1

    admin_actions.delete_participation(db_session, participation_id=ligne.id, user_id=auteur.id)

    db_session.refresh(course)
    assert course.participation_count == 0
    assert course.tcn_count == 0


def test_delete_participation_pendante_ne_touche_pas_les_compteurs(db_session, auteur):
    """Une participation en attente (#270) n'était déjà dans aucun agrégat
    public — la supprimer n'en retire donc aucun."""
    course = _epreuve(db_session, "Suppression pendante", date(2026, 3, 8))
    athlete = _coureur(db_session, "PENDANT", "Léa")
    ligne = participation_repository.create(
        db_session, athlete_id=athlete.id, course_id=course.id, bib_number="1",
        club="TCN", is_pending_validation=True,
    )
    db_session.flush()

    admin_actions.delete_participation(db_session, participation_id=ligne.id, user_id=auteur.id)

    db_session.refresh(course)
    assert course.participation_count == 0
    assert course.tcn_count == 0


def test_delete_participation_consigne_de_quoi_relire_ce_qui_a_disparu(db_session, auteur):
    """FR-013 — une trace qui ne dirait pas *quoi* a disparu ne prouve rien.

    Le résultat n'existe plus : le journal est la seule mémoire du classement, du
    temps et du coureur concernés. Le `payload` se construit donc **avant** la
    suppression.
    """
    course, athlete, ligne = _resultat_complet(db_session)
    course_id, athlete_id, ligne_id = course.id, athlete.id, ligne.id

    admin_actions.delete_participation(
        db_session, participation_id=ligne_id, user_id=auteur.id
    )

    entrees = _journal(db_session, "participation", ligne_id)
    assert len(entrees) == 1
    assert entrees[0].action == "participation.delete"
    assert entrees[0].payload["athlete_id"] == athlete_id
    assert entrees[0].payload["course_id"] == course_id
    assert entrees[0].payload["course_name"] == "Suppression"
    assert entrees[0].payload["rank_overall"] == 12
    assert entrees[0].payload["total_time"] == "01:59:00"


def test_delete_participation_ne_purge_pas_la_fiche_devenue_vide(db_session, auteur):
    """FR-012, D5 — divergence **assumée** avec `reassign_participation`.

    Un rattachement laisse derrière lui une fiche née d'une erreur, qui n'a
    jamais rien couru : la purger est la fin du geste. Ici, la fiche est celle
    d'un coureur réel dont on retire un résultat erroné — la supprimer
    dépasserait ce qui a été demandé.
    """
    course, athlete, ligne = _resultat_complet(db_session)
    athlete_id = athlete.id

    admin_actions.delete_participation(
        db_session, participation_id=ligne.id, user_id=auteur.id
    )

    assert athlete_repository.get(db_session, athlete_id) is not None


def test_delete_participation_d_un_resultat_inconnu_refuse_et_n_ecrit_rien(db_session, auteur):
    with pytest.raises(NotFoundError):
        admin_actions.delete_participation(db_session, participation_id=4242, user_id=auteur.id)

    assert _journal(db_session, "participation", 4242) == []


# --- Corriger un coureur (US3) ----------------------------------------------


def test_update_athlete_refuse_de_renommer_vers_une_personne_opposee(db_session, auteur):
    """#334 : la correction de fiche est le dernier chemin manuel vers une identité opposée."""
    from app.core.identity import identity_hash
    from app.repositories import opposition_repository
    from app.services.opposition_service import OpposedIdentityError

    coureur = _coureur(db_session, "DUPOND", "Jean")
    opposition_repository.create(
        db_session, identity_hash=identity_hash("Dupont", "Jean"), requested_on=date(2026, 9, 1),
        applied_by_user_id=None,
    )

    with pytest.raises(OpposedIdentityError):
        admin_actions.update_athlete(
            db_session, athlete_id=coureur.id, fields={"nom": "DUPONT"}, user_id=auteur.id
        )


def test_update_athlete_ecrit_les_champs_fournis(db_session, auteur):
    coureur = _coureur(db_session, "DUPOND", "jean")

    admin_actions.update_athlete(
        db_session,
        athlete_id=coureur.id,
        fields={"nom": "DUPONT", "birth_date": date(1988, 3, 2)},
        user_id=auteur.id,
    )

    relu = athlete_repository.get(db_session, coureur.id)
    assert relu.nom == "DUPONT"
    assert relu.birth_date == date(1988, 3, 2)
    assert relu.prenom == "jean"  # non fourni, donc non touché (PATCH strict)


def test_update_athlete_preserve_l_historique(db_session, auteur):
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "DUPOND")
    _inscrit(db_session, coureur, course, "1")

    admin_actions.update_athlete(
        db_session, athlete_id=coureur.id, fields={"nom": "DUPONT"}, user_id=auteur.id
    )

    assert len(participation_repository.list_for_athlete(db_session, coureur.id)) == 1


def test_update_athlete_consigne_l_avant_et_l_apres(db_session, auteur):
    coureur = _coureur(db_session, "DUPOND")

    admin_actions.update_athlete(
        db_session, athlete_id=coureur.id, fields={"nom": "DUPONT"}, user_id=auteur.id
    )

    entrees = _journal(db_session, "athlete", coureur.id)
    assert entrees[0].action == "athlete.update"
    assert entrees[0].payload["before"]["nom"] == "DUPOND"
    assert entrees[0].payload["after"]["nom"] == "DUPONT"


def test_update_athlete_refuse_un_doublon_en_le_nommant(db_session, auteur):
    """AC2 — le message désigne la fiche en conflit, et rien n'est modifié."""
    from app.core.exceptions import DuplicateError

    existant = _coureur(db_session, "DUPONT", "Jean", birth_date=date(1988, 3, 2))
    a_corriger = _coureur(db_session, "DUPOND", "Jean", birth_date=date(1988, 3, 2))

    with pytest.raises(DuplicateError) as capture:
        admin_actions.update_athlete(
            db_session, athlete_id=a_corriger.id, fields={"nom": "DUPONT"}, user_id=auteur.id
        )

    assert str(existant.id) in str(capture.value)
    assert athlete_repository.get(db_session, a_corriger.id).nom == "DUPOND"
    assert _journal(db_session, "athlete", a_corriger.id) == []


def test_update_athlete_sur_coureur_inconnu_refuse(db_session, auteur):
    with pytest.raises(NotFoundError):
        admin_actions.update_athlete(
            db_session, athlete_id=4242, fields={"nom": "X"}, user_id=auteur.id
        )


def test_update_athlete_sans_changement_ne_consigne_rien(db_session, auteur):
    """Même règle que le rattachement : une demande sans effet n'est pas un geste."""
    coureur = _coureur(db_session, "DUPONT", "Jean")

    admin_actions.update_athlete(
        db_session, athlete_id=coureur.id, fields={"nom": "DUPONT"}, user_id=auteur.id
    )

    assert _journal(db_session, "athlete", coureur.id) == []


def test_corriger_le_club_verrouille_la_colonne(db_session, auteur):
    """#439, INV-3 — la correction manuelle prime ensuite sur tout import.

    Le verrou est la contrepartie assumée du geste : sans lui, le prochain import
    de n'importe quelle épreuve où le coureur figure avec l'ancien libellé
    réécrirait la correction, en silence.
    """
    coureur = _coureur(db_session, "MUTE", "Marc", club="ASPTT NANTES")

    admin_actions.update_athlete(
        db_session,
        athlete_id=coureur.id,
        fields={"club": "TRI CLUB NANTAIS"},
        user_id=auteur.id,
    )

    relu = athlete_repository.get(db_session, coureur.id)
    assert relu.club == "TRI CLUB NANTAIS"
    assert relu.club_locked is True


def test_corriger_l_identite_seule_ne_verrouille_pas_le_club(db_session, auteur):
    """#439, INV-4 — le verrou qualifie la colonne `club`, pas la fiche."""
    coureur = _coureur(db_session, "DUPOND", "Jean", club="ASPTT NANTES")

    admin_actions.update_athlete(
        db_session, athlete_id=coureur.id, fields={"nom": "DUPONT"}, user_id=auteur.id
    )

    assert athlete_repository.get(db_session, coureur.id).club_locked is False


def test_corriger_le_club_vers_la_meme_valeur_n_est_pas_un_geste(db_session, auteur):
    """Ni journal, ni verrou : une demande sans effet n'a rien corrigé.

    Poser le verrou ici changerait durablement le comportement des imports sur la
    foi d'un geste qui n'a rien changé.
    """
    coureur = _coureur(db_session, "IDEM", "Ida", club="TCN")

    admin_actions.update_athlete(
        db_session, athlete_id=coureur.id, fields={"club": "TCN"}, user_id=auteur.id
    )

    relu = athlete_repository.get(db_session, coureur.id)
    assert relu.club_locked is False
    assert _journal(db_session, "athlete", coureur.id) == []


def test_le_journal_porte_le_club_dans_ses_instantanes(db_session, auteur):
    coureur = _coureur(db_session, "TRACE", "Théo", club="ASPTT NANTES")

    admin_actions.update_athlete(
        db_session, athlete_id=coureur.id, fields={"club": None}, user_id=auteur.id
    )

    entree = _journal(db_session, "athlete", coureur.id)[0]
    assert entree.payload["before"]["club"] == "ASPTT NANTES"
    assert entree.payload["after"]["club"] is None


def test_corriger_le_club_actuel_ne_touche_aucun_club_de_resultat(db_session, auteur):
    """FR-013 — le club d'un résultat est celui **de l'époque**, une autre donnée.

    Le réécrire réviserait l'histoire : un coureur passé de l'ASPTT au TCN a bien
    couru sous les couleurs de l'ASPTT ce jour-là.
    """
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "MUTATION", "Mila", club="ASPTT NANTES")
    ligne = participation_repository.create(
        db_session,
        athlete_id=coureur.id,
        course_id=course.id,
        bib_number="12",
        club="ASPTT NANTES",
    )
    db_session.flush()

    admin_actions.update_athlete(
        db_session,
        athlete_id=coureur.id,
        fields={"club": "TRI CLUB NANTAIS"},
        user_id=auteur.id,
    )

    assert participation_repository.get(db_session, ligne.id).club == "ASPTT NANTES"


# --- Corriger une épreuve (US4) ---------------------------------------------


def test_update_course_ecrit_les_champs_fournis(db_session, auteur):
    course = _epreuve(db_session, "Tri de Nates")

    admin_actions.update_course(
        db_session,
        course_id=course.id,
        fields={"name": "Triathlon de Nantes"},
        user_id=auteur.id,
    )

    assert course_repository.get(db_session, course.id).name == "Triathlon de Nantes"


def test_update_course_marks_a_changed_event_type_as_manual(db_session, auteur):
    course = _epreuve(db_session)
    assert course.event_type_origin == "classified"

    admin_actions.update_course(
        db_session, course_id=course.id, fields={"name": "Autre nom"}, user_id=auteur.id
    )
    assert course.event_type_origin == "classified"

    admin_actions.update_course(
        db_session, course_id=course.id, fields={"event_type": "duathlon-s"}, user_id=auteur.id
    )
    assert course.event_type_origin == "manual"


def test_saving_an_unchanged_type_confirms_a_fallback_course(db_session, auteur):
    course = _epreuve(db_session)
    course.event_type_origin = "fallback"
    db_session.flush()

    admin_actions.update_course(
        db_session,
        course_id=course.id,
        fields={"event_type": course.event_type},
        user_id=auteur.id,
    )

    db_session.refresh(course)
    assert course.event_type_origin == "manual"


def test_saving_an_unchanged_type_leaves_a_classified_course_alone(db_session, auteur):
    course = _epreuve(db_session)

    admin_actions.update_course(
        db_session,
        course_id=course.id,
        fields={"event_type": course.event_type},
        user_id=auteur.id,
    )

    db_session.refresh(course)
    assert course.event_type_origin == "classified"


def test_update_course_redating_clears_the_weather(db_session, auteur):
    """#1468 : corriger la date redemande la météo du vrai jour."""
    course = _epreuve(db_session, event_date=date(2025, 6, 1))
    course.latitude, course.longitude = 47.2, -1.55
    course_repository.save_weather(
        db_session, course, temperature_c=21.0, wind_kmh=10.0, precipitation_mm=0.0
    )

    admin_actions.update_course(
        db_session, course_id=course.id, fields={"event_date": date(2025, 9, 14)}, user_id=auteur.id
    )

    assert course.weather_temperature_c is None
    assert course in course_repository.list_missing_weather(db_session, dated_before=date(2026, 1, 1))


def test_update_course_without_date_change_keeps_the_weather(db_session, auteur):
    course = _epreuve(db_session, event_date=date(2025, 6, 1))
    course.latitude, course.longitude = 47.2, -1.55
    course_repository.save_weather(
        db_session, course, temperature_c=21.0, wind_kmh=10.0, precipitation_mm=0.0
    )

    admin_actions.update_course(
        db_session,
        course_id=course.id,
        fields={"name": "Triathlon de Nantes 2", "event_date": date(2025, 6, 1)},
        user_id=auteur.id,
    )

    assert course.weather_temperature_c == 21.0
    assert course.weather_fetched_at is not None


def test_update_course_ne_touche_aucun_resultat(db_session, auteur):
    """FR-023 — temps, rangs, statut et rattachements identiques avant/après."""
    course = _epreuve(db_session, "Tri de Nates")
    coureur = _coureur(db_session, "COUREUR")
    ligne = _inscrit(db_session, coureur, course, "1")
    ligne.total_time = "01:23:45"
    ligne.rank_overall = 7
    db_session.flush()

    admin_actions.update_course(
        db_session,
        course_id=course.id,
        fields={"name": "Triathlon de Nantes", "event_type": "triathlon-s"},
        user_id=auteur.id,
    )

    relu = participation_repository.get(db_session, ligne.id)
    assert relu.athlete_id == coureur.id
    assert relu.total_time == "01:23:45"
    assert relu.rank_overall == 7
    assert relu.status == "finisher"


def test_update_course_refuse_un_doublon_en_le_nommant(db_session, auteur):
    """FR-021 — le quadruplet (nom, date, type, relais) est la clé d'unicité."""
    from app.core.exceptions import DuplicateError

    existante = _epreuve(db_session, "Triathlon de Nantes", date(2026, 5, 17))
    a_corriger = _epreuve(db_session, "Tri de Nates", date(2026, 5, 17))

    with pytest.raises(DuplicateError) as capture:
        admin_actions.update_course(
            db_session,
            course_id=a_corriger.id,
            fields={"name": "Triathlon de Nantes"},
            user_id=auteur.id,
        )

    assert str(existante.id) in str(capture.value)
    assert course_repository.get(db_session, a_corriger.id).name == "Tri de Nates"


def test_update_course_consigne_l_avant_et_l_apres(db_session, auteur):
    course = _epreuve(db_session, "Tri de Nates")

    admin_actions.update_course(
        db_session,
        course_id=course.id,
        fields={"name": "Triathlon de Nantes"},
        user_id=auteur.id,
    )

    entrees = _journal(db_session, "course", course.id)
    assert entrees[0].action == "course.update"
    assert entrees[0].payload["before"]["name"] == "Tri de Nates"
    assert entrees[0].payload["after"]["name"] == "Triathlon de Nantes"


def test_update_course_sur_epreuve_inconnue_refuse(db_session, auteur):
    with pytest.raises(NotFoundError):
        admin_actions.update_course(
            db_session, course_id=4242, fields={"name": "X"}, user_id=auteur.id
        )


# --- Re-scraper une épreuve à la demande (#118) -----------------------------


def _settings() -> Settings:
    return Settings(cache_ttl_in_progress_seconds=600, cache_ttl_finished_seconds=2592000)


@pytest.fixture
def scrape(monkeypatch):
    """Arme le chronométreur entrant — patron de `test_course_source_switch_api.py`."""
    appels: list[str] = []

    def armer(resultats_ou_exception):
        def _scrape(url, **kwargs):
            appels.append(url)
            if isinstance(resultats_ou_exception, Exception):
                raise resultats_ou_exception
            return resultats_ou_exception, FanoutTrace(heats_enumerated=1)

        monkeypatch.setattr(import_dispatch, "registry_scrape_event_all", _scrape)
        return appels

    return armer


def _resultat(course, bib, nom, *, event_name=None, prenom="Jean", total_time="01:59:00"):
    return ScrapedResult(
        source_url=course.source_url,
        provider="klikego",
        athlete_name=nom,
        athlete_firstname=prenom,
        bib_number=bib,
        event_name=event_name if event_name is not None else course.name,
        event_date=course.event_date,
        event_type=course.event_type,
        total_time=total_time,
    )


def _rescrapes(db_session, course_id):
    return [
        entree
        for entree in _journal(db_session, "course", course_id)
        if entree.action == "course.rescrape"
    ]


def _attendre_les_fils_de_fond(avant: set[threading.Thread], timeout=10.0) -> None:
    """Attend la fin des threads lancés depuis `avant` (le thread de travail de
    `sse_relay`, FR-011) : `db_session` n'est lu qu'ensuite. Le lire pendant que
    ce thread l'écrit faisait partager une même connexion SQLite à deux threads,
    qui s'y bloquaient parfois pour de bon et figeaient la suite."""
    for fil in set(threading.enumerate()) - avant:
        fil.join(timeout)
        assert not fil.is_alive(), f"{fil.name} n'a pas terminé en {timeout} s"


def test_rescrape_upsert_purge_les_orphelins_et_consigne_le_geste(db_session, auteur, scrape):
    """T003 — chemin heureux : upsert par dossard, purge d'orphelin, journal."""
    course = _epreuve(db_session)
    depart = _coureur(db_session, "DEPART")
    reste = _coureur(db_session, "RESTE")
    _inscrit(db_session, depart, course, "1")
    _inscrit(db_session, reste, course, "2")
    db_session.commit()
    # Le dossard 1 change de titulaire chez le chronométreur (réconciliation
    # d'identité) : DEPART n'a alors plus aucune participation → purgé.
    scrape([
        _resultat(course, "1", "NOUVEAU"),
        # Même prénom que `_coureur` (défaut "Coureur") : sinon la réconciliation
        # d'identité (nom + prénom) traiterait RESTE comme un homonyme différent
        # et créerait une seconde fiche, faussant `orphans_removed`.
        _resultat(course, "2", "RESTE", prenom="Coureur", total_time="02:10:00"),
    ])

    events = list(course_rescrape_service.iter_rescrape_course(
        db_session, course_id=course.id, user_id=auteur.id, settings=_settings()
    ))

    assert events[-1]["phase"] == "done"
    assert events[-1]["orphans_removed"] == 1
    assert participation_repository.count_for_course(db_session, course.id) == 2
    assert athlete_repository.get(db_session, depart.id) is None
    assert athlete_repository.get(db_session, reste.id) is not None
    entrees = _rescrapes(db_session, course.id)
    assert len(entrees) == 1
    assert entrees[0].payload["athletes_purged"] == 1
    assert entrees[0].payload["source_url"] == course.source_url


def test_rescrape_refuse_zero_resultat_et_ne_modifie_rien(db_session, auteur, scrape):
    """T005 — FR-009."""
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "INTACT")
    _inscrit(db_session, coureur, course, "1")
    db_session.commit()
    scrape([])

    events = list(course_rescrape_service.iter_rescrape_course(
        db_session, course_id=course.id, user_id=auteur.id, settings=_settings()
    ))

    assert events[-1]["phase"] == "error"
    assert "aucun résultat" in events[-1]["message"].lower()
    assert participation_repository.count_for_course(db_session, course.id) == 1
    assert _rescrapes(db_session, course.id) == []


def test_rescrape_refuse_une_epreuve_divergente_et_ne_modifie_rien(db_session, auteur, scrape):
    """T006 — FR-009."""
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "INTACT")
    _inscrit(db_session, coureur, course, "1")
    db_session.commit()
    scrape([_resultat(course, "9", "AUTRE", event_name="Une tout autre épreuve")])

    events = list(course_rescrape_service.iter_rescrape_course(
        db_session, course_id=course.id, user_id=auteur.id, settings=_settings()
    ))

    assert events[-1]["phase"] == "error"
    assert "Une tout autre épreuve" in events[-1]["message"]
    assert participation_repository.count_for_course(db_session, course.id) == 1
    assert _rescrapes(db_session, course.id) == []


def test_rescrape_accepts_a_manually_corrected_event_type(db_session, auteur, scrape):
    """#1745 : le scrape classe autrement l'épreuve corrigée, le rescrape l'accepte."""
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "RESTE")
    _inscrit(db_session, coureur, course, "1")
    db_session.commit()
    scraped = _resultat(course, "1", "RESTE", prenom="Coureur")
    admin_actions.update_course(
        db_session, course_id=course.id, fields={"event_type": "duathlon-s"}, user_id=auteur.id
    )
    db_session.commit()
    scrape([scraped])

    events = list(course_rescrape_service.iter_rescrape_course(
        db_session, course_id=course.id, user_id=auteur.id, settings=_settings()
    ))

    assert events[-1]["phase"] == "done", events[-1]
    assert course.event_type == "duathlon-s"
    assert participation_repository.count_for_course(db_session, course.id) == 1


def test_rescrape_emet_un_battement_pendant_une_phase_de_scraping_lente(
    db_session, auteur, monkeypatch,
):
    """#731 — même faille que #705 côté import public : un fan-out lent
    (Klikego, 30-40 s, documenté dans le code) laisse ce flux totalement
    silencieux assez longtemps pour qu'un proxy d'infra (Vercel/Render) coupe
    la connexion avant `done`. Contrat : passé `sse_relay.HEARTBEAT_INTERVAL_SECONDS`
    sans event métier, le générateur émet la sentinelle `sse_relay.HEARTBEAT`."""
    course = _epreuve(db_session)
    _inscrit(db_session, _coureur(db_session, "INTACT"), course, "1")
    db_session.commit()
    monkeypatch.setattr(sse_relay, "HEARTBEAT_INTERVAL_SECONDS", 0.05)

    def _scrape_lent(url, **kwargs):
        time.sleep(0.6)
        return [_resultat(course, "1", "NOUVEAU")], FanoutTrace(heats_enumerated=1)

    monkeypatch.setattr(import_dispatch, "registry_scrape_event_all", _scrape_lent)

    events = list(course_rescrape_service.iter_rescrape_course(
        db_session, course_id=course.id, user_id=auteur.id, settings=_settings()
    ))

    assert sse_relay.HEARTBEAT in events
    assert events[-1]["phase"] == "done"


def test_rescrape_termine_et_commite_malgre_un_client_qui_arrete_de_lire(
    db_session, auteur, scrape,
):
    """T007 — FR-011 : le thread de fond persiste même si le générateur est
    abandonné à mi-flux (les deux premiers events seuls sont consommés).

    `db_session` n'est lu qu'une fois le thread de fond terminé : le lire
    pendant qu'il l'écrit faisait partager une connexion SQLite à deux threads,
    qui s'y bloquaient parfois pour de bon (suite figée, ~3 % des exécutions
    sous charge). En production, le générateur qui pilote le thread ne touche
    jamais `db` en parallèle de lui (cf. `_stream_rescrape`)."""
    course = _epreuve(db_session)
    db_session.commit()
    scrape([_resultat(course, "1", "NOUVEAU")])

    avant = set(threading.enumerate())
    gen = course_rescrape_service.iter_rescrape_course(
        db_session, course_id=course.id, user_id=auteur.id, settings=_settings()
    )
    for i, _event in enumerate(gen):
        if i >= 1:
            break  # le client cesse de lire — `gen` n'est plus jamais itéré

    _attendre_les_fils_de_fond(avant)
    assert participation_repository.count_for_course(db_session, course.id) == 1
    assert len(_rescrapes(db_session, course.id)) == 1


def test_rescrape_ajoute_les_dossards_manquants_sans_dupliquer(db_session, auteur, scrape):
    """T016 — US2 : rejouer un import partiel complète sans dupliquer."""
    course = _epreuve(db_session)
    deja_la = _coureur(db_session, "DEJA-LA")
    _inscrit(db_session, deja_la, course, "1")
    db_session.commit()
    scrape([
        _resultat(course, "1", "DEJA-LA"),
        _resultat(course, "2", "MANQUANT"),
    ])

    events = list(course_rescrape_service.iter_rescrape_course(
        db_session, course_id=course.id, user_id=auteur.id, settings=_settings()
    ))

    assert events[-1]["phase"] == "done"
    assert participation_repository.count_for_course(db_session, course.id) == 2
    dossards = sorted(
        p.bib_number for p in participation_repository.list_for_course(db_session, course.id)
    )
    assert dossards == ["1", "2"]


def _epreuve_verrouillee(monkeypatch, *course_ids):
    """Simule une autre transaction qui tient ces épreuves (#982). Le verrou réel
    est un verrou consultatif PostgreSQL, éprouvé à deux sessions dans
    `test_repositories/test_lock_repository.py`."""
    from app.repositories import lock_repository

    tenues = set(course_ids)
    monkeypatch.setattr(lock_repository, "try_lock_course", lambda _db, cid: cid not in tenues)


def test_rescrape_refuse_un_second_declenchement_sur_la_meme_course(db_session, auteur, monkeypatch):
    """T017 — FR-007/SC-005, premier volet : même course, refusé."""
    course = _epreuve(db_session)
    db_session.commit()
    _epreuve_verrouillee(monkeypatch, course.id)

    with pytest.raises(course_locks.CourseRescrapeAlreadyRunningError):
        course_rescrape_service.iter_rescrape_course(
            db_session, course_id=course.id, user_id=auteur.id, settings=_settings()
        )


def test_rescrape_sur_une_autre_course_n_est_pas_bloque(db_session, auteur, scrape, monkeypatch):
    """T017 — second volet : le refus ne porte que sur la même course."""
    course_a = _epreuve(db_session, "Course A", date(2026, 5, 17))
    course_b = _epreuve(db_session, "Course B", date(2026, 5, 18))
    db_session.commit()
    scrape([_resultat(course_b, "1", "X")])

    _epreuve_verrouillee(monkeypatch, course_a.id)
    events = list(course_rescrape_service.iter_rescrape_course(
        db_session, course_id=course_b.id, user_id=auteur.id, settings=_settings()
    ))
    assert events[-1]["phase"] == "done"


def test_rescrape_sur_course_sans_source_active_est_un_not_found(db_session, auteur):
    """G4 — saisie manuelle ou épreuve dont on n'a rattaché que des passives :
    rien à re-scraper, refus explicite plutôt qu'un flux qui ne ferait rien."""
    course = course_repository.get_or_create(
        db_session, name="Saisie manuelle", event_date=date(2026, 6, 1),
        event_type="triathlon-m",
    )
    db_session.commit()

    with pytest.raises(NotFoundError):
        course_rescrape_service.iter_rescrape_course(
            db_session, course_id=course.id, user_id=auteur.id, settings=_settings()
        )


def test_rescrape_sur_course_inconnue_est_un_not_found(db_session, auteur):
    with pytest.raises(NotFoundError):
        course_rescrape_service.iter_rescrape_course(
            db_session, course_id=4242, user_id=auteur.id, settings=_settings()
        )


# --- Basculer la source active d'une épreuve (#285, #624) -------------------
#
# Décision D2 de #275 : le remplacement est **total**, jamais un upsert par
# dossard — sans quoi le classement resterait le mélange de deux
# chronométreurs que l'epic existe pour supprimer. Depuis #624, la bascule
# partage son mécanisme SSE (thread dédié, verrou de concurrence) avec le
# re-scrape à la demande ci-dessus : les deux écrivent les participations de
# la même course, et un verrou distinct les laisserait courir en parallèle.


def _epreuve_deux_sources(db_session, nom="Triathlon de Mesquer", event_date=date(2026, 5, 16)):
    """L'épreuve, son active `k`, sa passive `b` — pour la bascule."""
    course = _epreuve(db_session, nom, event_date)
    passive = course_source_repository.add(
        db_session, course=course, url=f"https://b/{nom}", provider="breizhchrono"
    )
    db_session.flush()
    return course, passive


def _resultat_bascule(course, passive, bib, nom, *, event_name=None, prenom="Jean"):
    """Un résultat publié par la source **entrante** — jamais `course.source_url`,
    l'actuelle active : c'est `_resultat` (rescrape) qui suppose l'inverse."""
    return ScrapedResult(
        source_url=passive.url,
        provider=passive.provider,
        athlete_name=nom,
        athlete_firstname=prenom,
        bib_number=bib,
        event_name=event_name if event_name is not None else course.name,
        event_date=course.event_date,
        event_type=course.event_type,
        total_time="01:59:00",
    )


def _bascules(db_session, course_id):
    return [
        entree
        for entree in _journal(db_session, "course", course_id)
        if entree.action == "course.source.switch"
    ]


def test_switch_accepts_a_manually_corrected_event_type(db_session, auteur, scrape):
    """#1745 : la source entrante classe autrement l'épreuve corrigée, la bascule passe."""
    course, passive = _epreuve_deux_sources(db_session)
    scraped = _resultat_bascule(course, passive, "9", "NOUVEAU")
    admin_actions.update_course(
        db_session, course_id=course.id, fields={"event_type": "duathlon-s"}, user_id=auteur.id
    )
    db_session.commit()
    scrape([scraped])

    events = list(course_rescrape_service.iter_switch_course_source(
        db_session, course_id=course.id, source_id=passive.id,
        user_id=auteur.id, settings=_settings(),
    ))

    assert events[-1]["phase"] == "done", events[-1]
    assert course.event_type == "duathlon-s"
    assert participation_repository.count_for_course(db_session, course.id) == 1


def test_switch_replaces_the_ranking_purges_orphans_and_logs_the_switch(
    db_session, auteur, scrape
):
    """AC2/AC6 — remplacement total (pas un upsert), purge des orphelins,
    journal portant les deux URLs et l'ampleur du geste."""
    course, passive = _epreuve_deux_sources(db_session)
    # `course.source_url` est dérivé de `course.sources` (#279) : capturé
    # avant la bascule, sans quoi le relire après coup rendrait la **nouvelle**
    # active, la mutation étant visible en mémoire dans la même transaction.
    url_active_avant = course.source_url
    depart = _coureur(db_session, "DEPART")
    reste = _coureur(db_session, "RESTE")
    # Capturés avant le geste : les deux fiches sont purgées ici (remplacement
    # total, contrairement au re-scrape en upsert où RESTE survit) — accéder à
    # `.id` sur l'objet ORM après sa suppression par lot lève `DetachedInstanceError`.
    id_depart, id_reste = depart.id, reste.id
    _inscrit(db_session, depart, course, "1")
    _inscrit(db_session, reste, course, "2")
    db_session.commit()
    # Un seul dossard publié là où l'ancienne source en avait deux : c'est ce
    # déséquilibre qui distingue un remplacement total d'un upsert.
    scrape([_resultat_bascule(course, passive, "9", "NOUVEAU")])

    events = list(course_rescrape_service.iter_switch_course_source(
        db_session, course_id=course.id, source_id=passive.id,
        user_id=auteur.id, settings=_settings(),
    ))

    assert events[-1]["phase"] == "done"
    assert events[-1]["participations_deleted"] == 2
    assert events[-1]["participations_imported"] == 1
    assert events[-1]["athletes_purged"] == 2
    assert [(s["url"], s["is_active"]) for s in events[-1]["sources"]] == [
        (passive.url, True),
        (url_active_avant, False),
    ]
    assert participation_repository.count_for_course(db_session, course.id) == 1
    assert athlete_repository.get(db_session, id_depart) is None
    assert athlete_repository.get(db_session, id_reste) is None
    # `Course.source_url`/`.provider` (#279) sont ce que l'écran affiche et ce
    # que le cache TTL indexe : une bascule qui les laisserait sur l'ancien
    # chronométreur ferait afficher Klikego au-dessus d'un classement Breizh
    # Chrono.
    assert course.source_url == passive.url
    assert course.provider == passive.provider
    entrees = _bascules(db_session, course.id)
    assert len(entrees) == 1
    assert entrees[0].payload["previous_url"] == url_active_avant
    assert entrees[0].payload["new_url"] == passive.url
    assert entrees[0].payload["participations_deleted"] == 2
    assert entrees[0].payload["athletes_purged"] == 2


def test_switch_logs_the_manual_work_it_destroys(db_session, auteur, scrape):
    """#1897: a moved result, a relay and a claim can all be redone from the log; a pending entry stays."""
    course, passive = _epreuve_deux_sources(db_session)
    moved = _inscrit(db_session, _coureur(db_session, "AVANT"), course, "1")
    relay = _inscrit(db_session, _coureur(db_session, "EQUIPE"), course, "2")
    relay.is_relay = True
    pending = _inscrit(db_session, _coureur(db_session, "SAISIE"), course, "3")
    pending.is_pending_validation = True
    claimed = _inscrit(db_session, _coureur(db_session, "HOMONYME"), course, "4")
    admin_actions.reassign_participation(
        db_session, participation_id=moved.id, athlete_id=_coureur(db_session, "APRES").id, user_id=auteur.id
    )
    admin_actions.set_teammates(
        db_session, participation_id=relay.id, user_id=auteur.id,
        teammates=[_coureur(db_session, "UN").id, _coureur(db_session, "DEUX").id],
    )
    auteur.athlete_id = _coureur(db_session, "DEMANDE").id
    db_session.add(ResultClaim(user_id=auteur.id, participation_id=claimed.id, status=STATUS_PENDING))
    db_session.commit()
    expected = {
        "locked_results": [(moved.id, "1", moved.athlete_id, "APRES")],
        "composed_relays": [(relay.id, "2", relay.athlete_id, "UN")],
        "pending_claims": [(claimed.id, "4", claimed.athlete_id, "HOMONYME")],
    }
    scrape([_resultat_bascule(course, passive, "9", "NOUVEAU")])

    events = list(course_rescrape_service.iter_switch_course_source(
        db_session, course_id=course.id, source_id=passive.id,
        user_id=auteur.id, settings=_settings(),
    ))

    assert events[-1]["phase"] == "done", events[-1]
    [entry] = _bascules(db_session, course.id)
    logged = {
        kind: [
            (line["participation_id"], line["bib_number"], line["athlete_id"], line["nom"])
            for line in entry.payload[kind]
        ]
        for kind in expected
    }
    assert logged == expected
    assert "manual_entries" not in entry.payload
    assert participation_repository.get(db_session, pending.id).is_pending_validation
    assert [mate["nom"] for mate in entry.payload["composed_relays"][0]["teammates"]] == ["UN", "DEUX"]
    assert entry.payload["pending_claims"][0]["claimed_by"]["nom"] == "DEMANDE"


def _saisie(db_session, course, nom, bib, *, validated=True, club="TCN"):
    return participation_repository.create(
        db_session, athlete_id=_coureur(db_session, nom, prenom="Jean").id, course_id=course.id, bib_number=bib,
        club=club, total_time="00:59:00", evidence_url="https://exemple.fr/preuve", is_pending_validation=not validated,
        validated_at=utcnow() if validated else None,
    )


def _basculer(db_session, auteur, course, passive):
    events = list(course_rescrape_service.iter_switch_course_source(
        db_session, course_id=course.id, source_id=passive.id,
        user_id=auteur.id, settings=_settings(),
    ))
    db_session.expire_all()
    return events[-1]


def _lignes(db_session, course):
    return sorted(
        (p.bib_number, p.athlete.nom, p.total_time)
        for p in participation_repository.list_for_course(db_session, course.id)
    )


@pytest.mark.parametrize("line_bib", ["3", "9"], ids=["same-bib", "same-person"])
def test_switch_keeps_a_validated_entry_over_the_new_published_line(db_session, auteur, scrape, line_bib):
    course, passive = _epreuve_deux_sources(db_session)
    _inscrit(db_session, _coureur(db_session, "ANCIEN"), course, "1")
    row = _saisie(db_session, course, "SAISIE", "3")
    db_session.commit()
    scrape([_resultat_bascule(course, passive, line_bib, "SAISIE"), _resultat_bascule(course, passive, "4", "NOUVEAU")])

    final = _basculer(db_session, auteur, course, passive)

    assert final["phase"] == "done", final
    assert _lignes(db_session, course) == [("3", "SAISIE", "00:59:00"), ("4", "NOUVEAU", "01:59:00")]
    assert participation_repository.get(db_session, row.id).evidence_url


def test_switch_keeps_a_validated_entry_the_new_source_does_not_publish(db_session, auteur, scrape):
    course, passive = _epreuve_deux_sources(db_session)
    _inscrit(db_session, _coureur(db_session, "ANCIEN"), course, "1")
    _saisie(db_session, course, "SAISIE", "3")
    db_session.commit()
    scrape([_resultat_bascule(course, passive, "4", "NOUVEAU")])

    final = _basculer(db_session, auteur, course, passive)

    assert final["phase"] == "done", final
    assert _lignes(db_session, course) == [("3", "SAISIE", "00:59:00"), ("4", "NOUVEAU", "01:59:00")]


def test_switch_lets_a_pending_entry_cede_to_the_official_result_and_logs_it(db_session, auteur, scrape):
    course, passive = _epreuve_deux_sources(db_session)
    row = _saisie(db_session, course, "SAISIE", "3", validated=False)
    db_session.commit()
    scrape([_resultat_bascule(course, passive, "3", "SAISIE")])

    final = _basculer(db_session, auteur, course, passive)

    assert final["phase"] == "done", final
    assert _lignes(db_session, course) == [("3", "SAISIE", "01:59:00")]
    [entry] = _bascules(db_session, course.id)
    [logged] = entry.payload["manual_entries"]
    assert (logged["participation_id"], logged["total_time"]) == (row.id, "00:59:00")


def test_switch_is_refused_when_a_pending_entry_would_go_to_someone_else(db_session, auteur, scrape):
    course, passive = _epreuve_deux_sources(db_session)
    _inscrit(db_session, _coureur(db_session, "ANCIEN"), course, "1")
    _saisie(db_session, course, "SAISIE", "3", validated=False)
    db_session.commit()
    scrape([_resultat_bascule(course, passive, "3", "AUTRE")])

    final = _basculer(db_session, auteur, course, passive)

    assert final["phase"] == "error" and "dossard 3" in final["message"]
    assert _lignes(db_session, course) == [("1", "ANCIEN", None), ("3", "SAISIE", "00:59:00")]
    assert _bascules(db_session, course.id) == []


def test_switch_is_refused_when_nothing_of_this_course_is_published(db_session, auteur, scrape):
    course, passive = _epreuve_deux_sources(db_session)
    _inscrit(db_session, _coureur(db_session, "ANCIEN"), course, "1")
    db_session.commit()
    elsewhere = _resultat_bascule(course, passive, "4", "NOUVEAU")
    elsewhere.event_name = "Autre manche"
    masked = _resultat_bascule(course, passive, None, "XXX")
    masked.athlete_firstname = "XXX"
    scrape([masked, elsewhere])

    assert _basculer(db_session, auteur, course, passive)["phase"] == "error"
    assert _lignes(db_session, course) == [("1", "ANCIEN", None)]


def test_switch_succeeds_when_the_source_publishes_only_the_held_person(db_session, auteur, scrape):
    course, passive = _epreuve_deux_sources(db_session)
    _inscrit(db_session, _coureur(db_session, "ANCIEN"), course, "1")
    _saisie(db_session, course, "SAISIE", "3")
    db_session.commit()
    scrape([_resultat_bascule(course, passive, "3", "SAISIE")])

    assert _basculer(db_session, auteur, course, passive)["phase"] == "done"
    assert _lignes(db_session, course) == [("3", "SAISIE", "00:59:00")]


def _relay(course):
    course.is_relay = True
    return course


@pytest.mark.parametrize(("published", "teammates"), [
    ("LES BLEUS", None),
    ("SAISIE Jean / BRAVO Paul", (("SAISIE", "Jean"), ("BRAVO", "Paul"))),
])
def test_switch_lets_a_pending_relay_cede_to_its_own_team(db_session, auteur, scrape, published, teammates):
    course, passive = _epreuve_deux_sources(db_session)
    _relay(course)
    row = _saisie(db_session, course, "SAISIE", "70", validated=False)
    row.team_name, row.is_relay = "Les Bleus", True
    db_session.commit()
    line = _resultat_bascule(course, passive, "70", published)
    line.athlete_firstname, line.is_relay, line.teammates = "", True, teammates
    scrape([line])

    assert _basculer(db_session, auteur, course, passive)["phase"] == "done"


def test_switch_lets_a_pending_entry_cede_to_a_known_variant_of_its_sheet(db_session, auteur, scrape):
    course, passive = _epreuve_deux_sources(db_session)
    row = _saisie(db_session, course, "SAISIE", "3", validated=False)
    db_session.add(AthleteAlias(last_name_key="saisie", first_name_key="jeanpierre", athlete_id=row.athlete_id))
    db_session.commit()
    line = _resultat_bascule(course, passive, "3", "SAISIE")
    line.athlete_firstname = "Jean-Pierre"
    scrape([line])

    final = _basculer(db_session, auteur, course, passive)

    assert final["phase"] == "done", final


def test_switch_uncounts_the_bare_tcn_of_an_athlete_the_new_source_drops(
    db_session, auteur, scrape
):
    """#1206 : l'athlète absent de la nouvelle source ne confirme plus ses « TCN » nus."""
    from app.core import counter_scope
    from app.repositories import tcn_count_repository

    counter_scope.load(
        disciplines=counter_scope.non_federal_disciplines(),
        club_labels=counter_scope.tcn_club_labels(),
        ambiguous_club_labels={"tcn"},
    )
    course, passive = _epreuve_deux_sources(db_session)
    autre = _epreuve(db_session, "Autre", date(2026, 6, 1))
    membre = _coureur(db_session, "DEPART")
    participation_repository.create(
        db_session, athlete_id=membre.id, course_id=course.id, bib_number="1",
        club="Triathlon Club Nantais",
    )
    nue = participation_repository.create(
        db_session, athlete_id=membre.id, course_id=autre.id, bib_number="1", club="TCN"
    )
    tcn_count_repository.recompute_counts_for_tcn(db_session)
    assert participation_repository.get(db_session, nue.id).counts_for_tcn is True
    db_session.commit()
    scrape([_resultat_bascule(course, passive, "9", "NOUVEAU")])

    list(course_rescrape_service.iter_switch_course_source(
        db_session, course_id=course.id, source_id=passive.id,
        user_id=auteur.id, settings=_settings(),
    ))

    db_session.expire_all()
    assert participation_repository.get(db_session, nue.id).counts_for_tcn is False


def test_switch_termine_et_commite_malgre_un_client_qui_arrete_de_lire(
    db_session, auteur, scrape,
):
    """#624 — le thread de fond de la bascule persiste même si le générateur
    est abandonné à mi-flux, patron exact de
    `test_rescrape_termine_et_commite_malgre_un_client_qui_arrete_de_lire`
    (sa docstring dit pourquoi `db_session` n'est lu qu'après le thread de
    fond). C'est précisément le scénario que #624 corrige : un proxy
    qui coupe la requête avant le premier octet ne doit pas empêcher la
    suppression puis le réimport d'aboutir — la version bloquante d'origine
    (#285) laissait alors une épreuve dans un état inconnu de l'administrateur."""
    course, passive = _epreuve_deux_sources(db_session)
    db_session.commit()
    scrape([_resultat_bascule(course, passive, "1", "NOUVEAU")])

    avant = set(threading.enumerate())
    gen = course_rescrape_service.iter_switch_course_source(
        db_session, course_id=course.id, source_id=passive.id,
        user_id=auteur.id, settings=_settings(),
    )
    for i, _event in enumerate(gen):
        if i >= 1:
            break  # le client cesse de lire — `gen` n'est plus jamais itéré

    _attendre_les_fils_de_fond(avant)
    assert participation_repository.count_for_course(db_session, course.id) == 1
    assert len(_bascules(db_session, course.id)) == 1


def test_switch_refuses_zero_results_and_leaves_everything_untouched(
    db_session, auteur, scrape
):
    """AC3 — zéro résultat est un refus, jamais un classement effacé."""
    course, passive = _epreuve_deux_sources(db_session)
    coureur = _coureur(db_session, "INTACT")
    _inscrit(db_session, coureur, course, "1")
    db_session.commit()
    scrape([])

    events = list(course_rescrape_service.iter_switch_course_source(
        db_session, course_id=course.id, source_id=passive.id,
        user_id=auteur.id, settings=_settings(),
    ))

    assert events[-1]["phase"] == "error"
    assert "aucun résultat" in events[-1]["message"].lower()
    assert participation_repository.count_for_course(db_session, course.id) == 1
    assert course_source_repository.get_active(db_session, course.id).url == course.source_url
    assert _bascules(db_session, course.id) == []


def test_switch_refuses_a_divergent_event_and_leaves_everything_untouched(
    db_session, auteur, scrape
):
    """AC3 — une source qui publie une **autre** épreuve est refusée, pas
    apparie sur une nouvelle identité (`get_or_create_course`, égalité
    stricte)."""
    course, passive = _epreuve_deux_sources(db_session)
    coureur = _coureur(db_session, "INTACT")
    _inscrit(db_session, coureur, course, "1")
    db_session.commit()
    scrape([_resultat_bascule(
        course, passive, "9", "AUTRE", event_name="Une tout autre épreuve",
    )])

    events = list(course_rescrape_service.iter_switch_course_source(
        db_session, course_id=course.id, source_id=passive.id,
        user_id=auteur.id, settings=_settings(),
    ))

    assert events[-1]["phase"] == "error"
    assert "Une tout autre épreuve" in events[-1]["message"]
    assert participation_repository.count_for_course(db_session, course.id) == 1
    assert _bascules(db_session, course.id) == []
    assert course_repository.get_by_identity(
        db_session, "Une tout autre épreuve", course.event_date, course.event_type, False
    ) is None, "le refus précède l'écriture : aucune épreuve homonyme n'a été créée"


def test_switching_to_the_already_active_source_is_a_noop(db_session, auteur, scrape):
    """AC4 — un double-clic, un écran rechargé : l'état voulu est l'état
    atteint. Ni scrape ni verrou ni journal — un flux d'un seul `done` à zéro."""
    course, _passive = _epreuve_deux_sources(db_session)
    active = course_source_repository.get_active(db_session, course.id)
    db_session.commit()
    appels = scrape([_resultat_bascule(course, active, "9", "NOUVEAU")])

    events = list(course_rescrape_service.iter_switch_course_source(
        db_session, course_id=course.id, source_id=active.id,
        user_id=auteur.id, settings=_settings(),
    ))

    assert [e["phase"] for e in events] == ["done"]
    assert events[0]["participations_deleted"] == 0
    assert appels == [], "aucun scrape ne doit avoir lieu"
    assert _bascules(db_session, course.id) == []


def test_switch_bypasses_the_cache_ttl_even_on_a_freshly_scraped_course(
    db_session, auteur, scrape
):
    """AC7 — une épreuve tout juste scrapée est **fraîche**, et c'est le cas
    nominal d'une bascule : on ne bascule que sur une épreuve déjà importée.
    Le court-circuit de fraîcheur sauterait tous les heats d'une épreuve
    fan-out si `use_cache_probe` restait à son défaut."""
    course, passive = _epreuve_deux_sources(db_session)
    course.scraped_at = utcnow()
    db_session.commit()
    appels = scrape([_resultat_bascule(course, passive, "9", "NOUVEAU")])

    events = list(course_rescrape_service.iter_switch_course_source(
        db_session, course_id=course.id, source_id=passive.id,
        user_id=auteur.id, settings=_settings(),
    ))

    assert events[-1]["phase"] == "done"
    assert appels == [passive.url]


def test_switch_of_a_fanout_incoming_source_only_replaces_this_events_ranking(
    db_session, auteur, scrape
):
    """Une URL entrante qui publie **plusieurs** épreuves ne verse pas tout
    ici — `_require_same_event` se contente d'un résultat à la bonne identité,
    précisément pour ne pas refuser ces adresses ; les manches voisines
    suivent leur chemin d'import habituel."""
    course, passive = _epreuve_deux_sources(db_session)
    voisin = _resultat_bascule(course, passive, "77", "MANCHE-VOISINE")
    voisin.event_type = "swimrun-m"
    db_session.commit()
    scrape([_resultat_bascule(course, passive, "9", "NOUVEAU"), voisin])

    events = list(course_rescrape_service.iter_switch_course_source(
        db_session, course_id=course.id, source_id=passive.id,
        user_id=auteur.id, settings=_settings(),
    ))

    assert events[-1]["phase"] == "done"
    dossards = sorted(
        p.bib_number for p in participation_repository.list_for_course(db_session, course.id)
    )
    assert dossards == ["9"]
    autre = course_repository.get_by_identity(
        db_session, course.name, course.event_date, "swimrun-m", False
    )
    assert autre is not None, "la manche voisine suit son chemin d'import habituel"


def test_switch_emet_un_battement_pendant_une_phase_de_scraping_lente(
    db_session, auteur, monkeypatch,
):
    """#731 — corollaire de `test_rescrape_emet_un_battement_pendant_une_phase_de_scraping_lente`
    pour la bascule de source, même mécanisme SSE (#624)."""
    course, passive = _epreuve_deux_sources(db_session)
    db_session.commit()
    monkeypatch.setattr(sse_relay, "HEARTBEAT_INTERVAL_SECONDS", 0.05)

    def _scrape_lent(url, **kwargs):
        time.sleep(0.6)
        return [_resultat_bascule(course, passive, "1", "NOUVEAU")], FanoutTrace(heats_enumerated=1)

    monkeypatch.setattr(import_dispatch, "registry_scrape_event_all", _scrape_lent)

    events = list(course_rescrape_service.iter_switch_course_source(
        db_session, course_id=course.id, source_id=passive.id,
        user_id=auteur.id, settings=_settings(),
    ))

    assert sse_relay.HEARTBEAT in events
    assert events[-1]["phase"] == "done"


def test_switch_of_an_unknown_source_on_the_course_is_a_not_found(db_session, auteur):
    """AC5 — l'adresse ne désigne rien pour **cette** épreuve, elle n'est pas
    interdite : `UNIQUE(course_id, url)` autorise la même URL sur N épreuves."""
    course, _passive = _epreuve_deux_sources(db_session)
    autre = _epreuve(db_session, "Autre épreuve", date(2026, 3, 1))
    autre_source = course_source_repository.get_active(db_session, autre.id)
    db_session.commit()

    with pytest.raises(NotFoundError):
        course_rescrape_service.iter_switch_course_source(
            db_session, course_id=course.id, source_id=autre_source.id,
            user_id=auteur.id, settings=_settings(),
        )


def test_switch_on_an_unknown_course_is_a_not_found(db_session, auteur):
    with pytest.raises(NotFoundError):
        course_rescrape_service.iter_switch_course_source(
            db_session, course_id=4242, source_id=1,
            user_id=auteur.id, settings=_settings(),
        )


def test_switch_refuses_a_second_trigger_on_the_same_course(db_session, auteur, monkeypatch):
    """FR-007/SC-005, premier volet : même course, refusé (#624 — verrou
    partagé avec le re-scrape)."""
    course, passive = _epreuve_deux_sources(db_session)
    db_session.commit()
    _epreuve_verrouillee(monkeypatch, course.id)

    with pytest.raises(course_locks.CourseRescrapeAlreadyRunningError):
        course_rescrape_service.iter_switch_course_source(
            db_session, course_id=course.id, source_id=passive.id,
            user_id=auteur.id, settings=_settings(),
        )


def test_switch_on_another_course_is_not_blocked(db_session, auteur, scrape, monkeypatch):
    """Second volet : le refus ne porte que sur la même course."""
    course_a, _passive_a = _epreuve_deux_sources(db_session, "Course A", date(2026, 5, 17))
    course_b, passive_b = _epreuve_deux_sources(db_session, "Course B", date(2026, 5, 18))
    db_session.commit()
    scrape([_resultat_bascule(course_b, passive_b, "1", "X")])
    _epreuve_verrouillee(monkeypatch, course_a.id)

    events = list(course_rescrape_service.iter_switch_course_source(
        db_session, course_id=course_b.id, source_id=passive_b.id,
        user_id=auteur.id, settings=_settings(),
    ))
    assert events[-1]["phase"] == "done"



def _sources(db_session, entity_id):
    return _journal(db_session, "course_source", entity_id)


def test_delete_course_source_removes_a_passive_source(db_session, auteur):
    course, passive = _epreuve_deux_sources(db_session)
    db_session.commit()

    course_rescrape_service.delete_course_source(
        db_session, course_id=course.id, source_id=passive.id, user_id=auteur.id
    )

    assert (
        course_source_repository.find_on_course(
            db_session, course_id=course.id, source_id=passive.id
        )
        is None
    )


def test_delete_course_source_refuses_the_active_source_and_changes_nothing(
    db_session, auteur
):
    course, _passive = _epreuve_deux_sources(db_session)
    active = course_source_repository.get_active(db_session, course.id)
    db_session.commit()

    with pytest.raises(DomainError):
        course_rescrape_service.delete_course_source(
            db_session, course_id=course.id, source_id=active.id, user_id=auteur.id
        )

    assert (
        course_source_repository.find_on_course(
            db_session, course_id=course.id, source_id=active.id
        )
        is not None
    )
    assert _sources(db_session, active.id) == []


def test_delete_course_source_consigne_le_geste(db_session, auteur):
    course, passive = _epreuve_deux_sources(db_session)
    db_session.commit()
    passive_id, url, provider = passive.id, passive.url, passive.provider

    course_rescrape_service.delete_course_source(
        db_session, course_id=course.id, source_id=passive_id, user_id=auteur.id
    )

    entrees = _sources(db_session, passive_id)
    assert len(entrees) == 1
    entree = entrees[0]
    assert entree.action == "course_source.delete"
    assert entree.user_id == auteur.id
    assert entree.payload["course_id"] == course.id
    assert entree.payload["url"] == url
    assert entree.payload["provider"] == provider


def test_delete_course_source_of_an_unknown_source_on_the_course_is_a_not_found(
    db_session, auteur
):
    """L'adresse ne désigne rien pour **cette** épreuve — même raison
    qu'`test_switch_of_an_unknown_source_on_the_course_is_a_not_found`."""
    course, _passive = _epreuve_deux_sources(db_session)
    autre = _epreuve(db_session, "Autre épreuve", date(2026, 3, 1))
    autre_source = course_source_repository.get_active(db_session, autre.id)
    db_session.commit()

    with pytest.raises(NotFoundError):
        course_rescrape_service.delete_course_source(
            db_session, course_id=course.id, source_id=autre_source.id, user_id=auteur.id
        )


def test_delete_course_source_on_an_unknown_course_is_a_not_found(db_session, auteur):
    with pytest.raises(NotFoundError):
        course_rescrape_service.delete_course_source(
            db_session, course_id=4242, source_id=1, user_id=auteur.id
        )


# --- Purger tous les résultats (#384) ---------------------------------------


#: Aucune saisie, correction ni réclamation sur ces bases (#1972).
_NO_MANUAL_WORK = {"manual_entries": 0, "locked_results": 0, "composed_relays": 0, "pending_claims": 0}


def _epreuve_avec_resultat(db_session, nom, dossard, event_date=date(2026, 5, 17)):
    """Une épreuve, un athlète, une participation, `scraped_at` posé — pour la purge.

    `participation_repository` est déjà importé en tête de ce fichier."""
    course = _epreuve(db_session, nom, event_date)
    # `dossard` distingue l'athlète d'un appel à l'autre : `_coureur` dédoublonne
    # par identité (nom, prénom, date de naissance), et "COUREUR"/"Jean" fixe
    # pour tout appel referait le même athlète au lieu d'un par épreuve.
    athlete = _coureur(db_session, f"COUREUR{dossard}", "Jean")
    participation_repository.create(
        db_session, athlete_id=athlete.id, course_id=course.id, bib_number=dossard, club="TCN"
    )
    course_repository.touch_scraped_at(db_session, course)
    db_session.flush()
    return course, athlete


def test_wipe_impact_chiffre_participations_et_athletes(db_session):
    _epreuve_avec_resultat(db_session, "Tri A", "1")
    _epreuve_avec_resultat(db_session, "Tri B", "2")

    impact = admin_actions.wipe_impact(db_session)

    assert impact == {"participations": 2, "athletes": 2, **_NO_MANUAL_WORK}


def test_wipe_impact_ne_modifie_rien(db_session):
    _epreuve_avec_resultat(db_session, "Tri A", "1")

    admin_actions.wipe_impact(db_session)

    assert participation_repository.count_all(db_session) == 1
    assert athlete_repository.count_all(db_session) == 1


def test_wipe_all_participations_vide_la_table_et_laisse_les_courses_intactes(
    db_session, auteur
):
    course_a, _ = _epreuve_avec_resultat(db_session, "Tri A", "1")
    course_b, _ = _epreuve_avec_resultat(db_session, "Tri B", "2")

    resume = admin_actions.wipe_all_participations(db_session, user_id=auteur.id)

    assert resume == {
        "participations_deleted": 2,
        "athletes_purged": 2,
        "courses_reset": 2,
    }
    assert participation_repository.count_all(db_session) == 0
    assert athlete_repository.count_all(db_session) == 0
    assert course_repository.get(db_session, course_a.id) is not None
    assert course_repository.get(db_session, course_b.id) is not None


def test_wipe_all_participations_remet_scraped_at_a_null(db_session, auteur):
    course, _ = _epreuve_avec_resultat(db_session, "Tri A", "1")
    assert course.scraped_at is not None

    admin_actions.wipe_all_participations(db_session, user_id=auteur.id)

    db_session.expire(course)
    assert course_repository.get(db_session, course.id).scraped_at is None


def test_wipe_all_participations_remet_les_compteurs_a_zero(db_session, auteur):
    """#623 — même patron que `scraped_at` juste au-dessus : toutes les
    participations disparaissent, les deux compteurs dénormalisés de chaque
    épreuve doivent donc retomber, même sur une épreuve qui n'a pas bougé
    depuis un import réel."""
    course, _ = _epreuve_avec_resultat(db_session, "Tri A", "1")
    course.participation_count, course.tcn_count = 1, 1
    db_session.flush()

    admin_actions.wipe_all_participations(db_session, user_id=auteur.id)

    db_session.expire(course)
    apres = course_repository.get(db_session, course.id)
    assert apres.participation_count == 0
    assert apres.tcn_count == 0


def test_wipe_all_participations_consigne_le_geste(db_session, auteur):
    """Le journal ne garde que les deux compteurs annoncés par `wipe_impact` — pas
    `courses_reset`, absent de la spec de l'issue #384 (« payload = les deux
    compteurs »), même s'il reste dans la valeur de retour pour l'appelant."""
    _epreuve_avec_resultat(db_session, "Tri A", "1")

    admin_actions.wipe_all_participations(db_session, user_id=auteur.id)

    entrees = _journal(db_session, "participations", 0)
    assert [e.action for e in entrees] == ["participations.wipe_all"]
    assert entrees[0].payload == {"participations_deleted": 1, "athletes_purged": 1}


def test_wipe_all_participations_sur_base_vide_ne_consigne_rien_a_tort(db_session, auteur):
    """Une base déjà vide reste un geste réel (compteurs à 0), pas un no-op tu."""
    resume = admin_actions.wipe_all_participations(db_session, user_id=auteur.id)

    assert resume == {"participations_deleted": 0, "athletes_purged": 0, "courses_reset": 0}
    entrees = _journal(db_session, "participations", 0)
    assert [e.action for e in entrees] == ["participations.wipe_all"]


# --- Purger toutes les épreuves (#384, suite) --------------------------------


def test_courses_wipe_impact_chiffre_courses_participations_et_athletes(db_session):
    _epreuve_avec_resultat(db_session, "Tri A", "1")
    _epreuve_avec_resultat(db_session, "Tri B", "2")

    impact = admin_actions.courses_wipe_impact(db_session)

    assert impact == {"courses": 2, "participations": 2, "athletes": 2, **_NO_MANUAL_WORK}


def test_courses_wipe_impact_ne_modifie_rien(db_session):
    course, _ = _epreuve_avec_resultat(db_session, "Tri A", "1")

    admin_actions.courses_wipe_impact(db_session)

    assert course_repository.get(db_session, course.id) is not None
    assert participation_repository.count_all(db_session) == 1
    assert athlete_repository.count_all(db_session) == 1


def test_wipe_all_courses_supprime_courses_sources_et_resultats(db_session, auteur):
    _epreuve_avec_resultat(db_session, "Tri A", "1")
    _epreuve_avec_resultat(db_session, "Tri B", "2")

    resume = admin_actions.wipe_all_courses(db_session, user_id=auteur.id)

    assert resume == {"courses_deleted": 2, "athletes_purged": 2}
    # Lecture agrégée fraîche, pas `course_repository.get` sur les objets
    # `course_a`/`course_b` : `delete_all` est un DELETE de masse qui ne
    # périme pas l'identity map (même choix que `participation_repository
    # .delete_all`) — les relire par ORM sur cette session testerait une
    # staleté connue et acceptée, pas le comportement du service.
    assert course_repository.count_all(db_session, hide_pending_only=False) == 0
    assert participation_repository.count_all(db_session) == 0
    assert athlete_repository.count_all(db_session) == 0


def test_wipe_all_courses_consigne_le_geste(db_session, auteur):
    _epreuve_avec_resultat(db_session, "Tri A", "1")

    admin_actions.wipe_all_courses(db_session, user_id=auteur.id)

    entrees = _journal(db_session, "courses", 0)
    assert [e.action for e in entrees] == ["courses.wipe_all"]
    assert entrees[0].payload == {"courses_deleted": 1, "athletes_purged": 1}


def test_wipe_all_courses_sur_base_vide_ne_consigne_rien_a_tort(db_session, auteur):
    """Même règle que `wipe_all_participations` : une base vide reste un geste réel."""
    resume = admin_actions.wipe_all_courses(db_session, user_id=auteur.id)

    assert resume == {"courses_deleted": 0, "athletes_purged": 0}
    entrees = _journal(db_session, "courses", 0)
    assert [e.action for e in entrees] == ["courses.wipe_all"]


# --- Valider un résultat en attente (#271, US1) ------------------------------


def test_validate_participation_leve_l_etat_pendant(db_session, auteur):
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "DUPONT")
    ligne = participation_repository.create(
        db_session, athlete_id=coureur.id, course_id=course.id, bib_number="1",
        is_pending_validation=True,
    )
    db_session.flush()

    admin_actions.validate_participation(db_session, participation_id=ligne.id, user_id=auteur.id)

    assert participation_repository.get(db_session, ligne.id).is_pending_validation is False


def test_validate_participation_incremente_les_compteurs_denormalises(db_session, auteur):
    """#623 — c'est le seul geste hors import qui fait entrer une
    participation dans les agrégats publics après coup (#270)."""
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "DUPONT", club="TCN")
    ligne = participation_repository.create(
        db_session, athlete_id=coureur.id, course_id=course.id, bib_number="1",
        club="TCN", is_pending_validation=True,
    )
    db_session.flush()

    admin_actions.validate_participation(db_session, participation_id=ligne.id, user_id=auteur.id)

    db_session.refresh(course)
    assert course.participation_count == 1
    assert course.tcn_count == 1


def test_validate_participation_deja_validee_ne_touche_pas_deux_fois_les_compteurs(
    db_session, auteur
):
    """FR-012 — idempotent : une seconde validation ne recompte pas la ligne."""
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "DUPONT", club="TCN")
    ligne = participation_repository.create(
        db_session, athlete_id=coureur.id, course_id=course.id, bib_number="1",
        club="TCN", is_pending_validation=True,
    )
    db_session.flush()
    admin_actions.validate_participation(db_session, participation_id=ligne.id, user_id=auteur.id)

    admin_actions.validate_participation(db_session, participation_id=ligne.id, user_id=auteur.id)

    db_session.refresh(course)
    assert course.participation_count == 1
    assert course.tcn_count == 1


def test_validate_participation_consigne_le_geste(db_session, auteur):
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "DUPONT")
    ligne = participation_repository.create(
        db_session, athlete_id=coureur.id, course_id=course.id, bib_number="1",
        is_pending_validation=True,
    )
    db_session.flush()

    admin_actions.validate_participation(db_session, participation_id=ligne.id, user_id=auteur.id)

    entrees = _journal(db_session, "participation", ligne.id)
    assert len(entrees) == 1
    assert entrees[0].action == "participation.validate"
    assert entrees[0].user_id == auteur.id


def test_validate_participation_deja_validee_ne_consigne_pas_un_second_geste(db_session, auteur):
    """FR-012 — patron de `reassign_participation` : l'état voulu est déjà atteint."""
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "DUPONT")
    ligne = participation_repository.create(
        db_session, athlete_id=coureur.id, course_id=course.id, bib_number="1",
        is_pending_validation=False,
    )
    db_session.flush()

    admin_actions.validate_participation(db_session, participation_id=ligne.id, user_id=auteur.id)

    assert _journal(db_session, "participation", ligne.id) == []


def test_validate_participation_sur_resultat_inconnu_refuse(db_session, auteur):
    with pytest.raises(NotFoundError):
        admin_actions.validate_participation(db_session, participation_id=4242, user_id=auteur.id)


def test_validate_participation_pose_validated_at(db_session, auteur):
    """US13, #466 : le délai de traitement de la file bénévole se calcule sur ce timestamp."""
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "DUPONT")
    ligne = participation_repository.create(
        db_session, athlete_id=coureur.id, course_id=course.id, bib_number="1",
        is_pending_validation=True,
    )
    db_session.flush()

    admin_actions.validate_participation(db_session, participation_id=ligne.id, user_id=auteur.id)

    assert participation_repository.get(db_session, ligne.id).validated_at is not None


def test_validate_participation_deja_validee_ne_repose_pas_validated_at(db_session, auteur):
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "DUPONT")
    ligne = participation_repository.create(
        db_session, athlete_id=coureur.id, course_id=course.id, bib_number="1",
        is_pending_validation=False,
    )
    db_session.flush()
    assert participation_repository.get(db_session, ligne.id).validated_at is None

    admin_actions.validate_participation(db_session, participation_id=ligne.id, user_id=auteur.id)

    assert participation_repository.get(db_session, ligne.id).validated_at is None


# --- Signaler/dé-signaler un résultat non conforme (#437) -------------------


def test_reject_participation_pose_is_rejected(db_session, auteur):
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "DUPONT")
    ligne = participation_repository.create(
        db_session, athlete_id=coureur.id, course_id=course.id, bib_number="1",
        is_pending_validation=True,
    )
    db_session.flush()

    admin_actions.reject_participation(db_session, participation_id=ligne.id, user_id=auteur.id)

    rechargee = participation_repository.get(db_session, ligne.id)
    assert rechargee.is_rejected is True
    assert rechargee.is_pending_validation is True  # jamais touché (#437)


def test_reject_participation_consigne_le_geste(db_session, auteur):
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "DUPONT")
    ligne = participation_repository.create(
        db_session, athlete_id=coureur.id, course_id=course.id, bib_number="1",
        is_pending_validation=True,
    )
    db_session.flush()

    admin_actions.reject_participation(db_session, participation_id=ligne.id, user_id=auteur.id)

    entrees = _journal(db_session, "participation", ligne.id)
    assert [e.action for e in entrees] == ["participation.reject"]


def test_reject_participation_pose_rejected_at(db_session, auteur):
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "DUPONT")
    ligne = participation_repository.create(
        db_session, athlete_id=coureur.id, course_id=course.id, bib_number="1",
        is_pending_validation=True,
    )
    db_session.flush()

    admin_actions.reject_participation(db_session, participation_id=ligne.id, user_id=auteur.id)

    assert participation_repository.get(db_session, ligne.id).rejected_at is not None


def test_reject_participation_deja_rejetee_ne_consigne_pas_un_second_geste(db_session, auteur):
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "DUPONT")
    ligne = participation_repository.create(
        db_session, athlete_id=coureur.id, course_id=course.id, bib_number="1",
        is_pending_validation=True, is_rejected=True,
    )
    db_session.flush()

    admin_actions.reject_participation(db_session, participation_id=ligne.id, user_id=auteur.id)

    assert _journal(db_session, "participation", ligne.id) == []


def test_reject_participation_sur_resultat_inconnu_refuse(db_session, auteur):
    with pytest.raises(NotFoundError):
        admin_actions.reject_participation(db_session, participation_id=4242, user_id=auteur.id)


def test_unreject_participation_leve_is_rejected(db_session, auteur):
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "DUPONT")
    ligne = participation_repository.create(
        db_session, athlete_id=coureur.id, course_id=course.id, bib_number="1",
        is_pending_validation=True, is_rejected=True,
    )
    db_session.flush()

    admin_actions.unreject_participation(db_session, participation_id=ligne.id, user_id=auteur.id)

    assert participation_repository.get(db_session, ligne.id).is_rejected is False


def test_unreject_participation_efface_rejected_at(db_session, auteur):
    """US13, #466 : une entrée réintégrée à la file ne garde pas un délai de résolution périmé."""
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "DUPONT")
    ligne = participation_repository.create(
        db_session, athlete_id=coureur.id, course_id=course.id, bib_number="1",
        is_pending_validation=True, is_rejected=False,
    )
    db_session.flush()
    admin_actions.reject_participation(db_session, participation_id=ligne.id, user_id=auteur.id)
    assert participation_repository.get(db_session, ligne.id).rejected_at is not None

    admin_actions.unreject_participation(db_session, participation_id=ligne.id, user_id=auteur.id)

    assert participation_repository.get(db_session, ligne.id).rejected_at is None


def test_unreject_participation_deja_actionnable_ne_consigne_pas_un_second_geste(db_session, auteur):
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "DUPONT")
    ligne = participation_repository.create(
        db_session, athlete_id=coureur.id, course_id=course.id, bib_number="1",
        is_pending_validation=True, is_rejected=False,
    )
    db_session.flush()

    admin_actions.unreject_participation(db_session, participation_id=ligne.id, user_id=auteur.id)

    assert _journal(db_session, "participation", ligne.id) == []


# --- Corriger les champs d'un résultat en attente (#437) --------------------


def test_update_participation_fields_ecrit_les_champs_fournis(db_session, auteur):
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "DUPONT")
    ligne = participation_repository.create(
        db_session, athlete_id=coureur.id, course_id=course.id, bib_number="1",
        is_pending_validation=True,
    )
    db_session.flush()

    admin_actions.update_participation_fields(
        db_session, participation_id=ligne.id,
        fields={"bib_number": "42", "rank_overall": 3, "club": "TCN", "category": "V2"},
        user_id=auteur.id,
    )

    rechargee = participation_repository.get(db_session, ligne.id)
    assert rechargee.bib_number == "42"
    assert rechargee.rank_overall == 3
    assert rechargee.club == "TCN"
    assert rechargee.category == "V2"


def test_update_participation_fields_ne_touche_pas_les_champs_absents(db_session, auteur):
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "DUPONT")
    ligne = participation_repository.create(
        db_session, athlete_id=coureur.id, course_id=course.id, bib_number="1",
        is_pending_validation=True, club="ASPTT",
    )
    db_session.flush()

    admin_actions.update_participation_fields(
        db_session, participation_id=ligne.id, fields={"bib_number": "42"}, user_id=auteur.id,
    )

    assert participation_repository.get(db_session, ligne.id).club == "ASPTT"


def test_update_participation_fields_refuse_un_dossard_deja_pris(db_session, auteur):
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "DUPONT")
    autre = _coureur(db_session, "MARTIN")
    ligne = participation_repository.create(
        db_session, athlete_id=coureur.id, course_id=course.id, bib_number="1",
        is_pending_validation=True,
    )
    participation_repository.create(
        db_session, athlete_id=autre.id, course_id=course.id, bib_number="2",
    )
    db_session.flush()

    with pytest.raises(DuplicateError):
        admin_actions.update_participation_fields(
            db_session, participation_id=ligne.id, fields={"bib_number": "2"}, user_id=auteur.id,
        )


def test_update_participation_fields_autorise_a_garder_son_propre_dossard(db_session, auteur):
    """Le dossard inchangé ne doit jamais se heurter à son propre conflit."""
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "DUPONT")
    ligne = participation_repository.create(
        db_session, athlete_id=coureur.id, course_id=course.id, bib_number="1",
        is_pending_validation=True,
    )
    db_session.flush()

    admin_actions.update_participation_fields(
        db_session, participation_id=ligne.id, fields={"bib_number": "1", "club": "TCN"}, user_id=auteur.id,
    )

    assert participation_repository.get(db_session, ligne.id).club == "TCN"


def test_update_participation_fields_consigne_l_avant_et_l_apres(db_session, auteur):
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "DUPONT")
    ligne = participation_repository.create(
        db_session, athlete_id=coureur.id, course_id=course.id, bib_number="1",
        is_pending_validation=True,
    )
    db_session.flush()

    admin_actions.update_participation_fields(
        db_session, participation_id=ligne.id, fields={"club": "TCN"}, user_id=auteur.id,
    )

    entrees = _journal(db_session, "participation", ligne.id)
    assert len(entrees) == 1
    assert entrees[0].action == "participation.correct_fields"
    assert entrees[0].payload["before"]["club"] is None
    assert entrees[0].payload["after"]["club"] == "TCN"


def test_update_participation_fields_sans_changement_ne_consigne_rien(db_session, auteur):
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "DUPONT")
    ligne = participation_repository.create(
        db_session, athlete_id=coureur.id, course_id=course.id, bib_number="1",
        is_pending_validation=True, club="TCN",
    )
    db_session.flush()

    admin_actions.update_participation_fields(
        db_session, participation_id=ligne.id, fields={"club": "TCN"}, user_id=auteur.id,
    )

    assert _journal(db_session, "participation", ligne.id) == []


def test_update_participation_fields_sur_resultat_inconnu_refuse(db_session, auteur):
    with pytest.raises(NotFoundError):
        admin_actions.update_participation_fields(
            db_session, participation_id=4242, fields={"club": "TCN"}, user_id=auteur.id,
        )


def test_update_participation_fields_dossard_vide_devient_null(db_session, auteur):
    """Revue finale (#437) : un dossard vide ne doit jamais s'écrire tel quel.

    `if new_bib and ...` est faux sur une chaîne vide — le contrôle de
    conflit se contourne silencieusement, et `""` finirait par heurter la
    contrainte `uq_participation_bib` dès qu'une seconde ligne est aussi
    corrigée vers `""`. La normalisation en `None` doit avoir lieu ici, dans
    le service, pas seulement côté frontend."""
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "DUPONT")
    ligne = participation_repository.create(
        db_session, athlete_id=coureur.id, course_id=course.id, bib_number="1",
        is_pending_validation=True,
    )
    db_session.flush()

    admin_actions.update_participation_fields(
        db_session, participation_id=ligne.id, fields={"bib_number": ""}, user_id=auteur.id,
    )

    assert participation_repository.get(db_session, ligne.id).bib_number is None


def test_update_participation_fields_deux_dossards_vides_ne_collisionnent_pas(db_session, auteur):
    """#437 : deux résultats corrigés vers un dossard vide ne doivent jamais
    se heurter à `uq_participation_bib` — `""` doit se comporter comme
    « pas de dossard », au même titre que `None`."""
    course = _epreuve(db_session)
    premier = _coureur(db_session, "DUPONT")
    second = _coureur(db_session, "MARTIN")
    ligne_1 = participation_repository.create(
        db_session, athlete_id=premier.id, course_id=course.id, bib_number="1",
        is_pending_validation=True,
    )
    ligne_2 = participation_repository.create(
        db_session, athlete_id=second.id, course_id=course.id, bib_number="2",
        is_pending_validation=True,
    )
    db_session.flush()

    admin_actions.update_participation_fields(
        db_session, participation_id=ligne_1.id, fields={"bib_number": ""}, user_id=auteur.id,
    )
    admin_actions.update_participation_fields(
        db_session, participation_id=ligne_2.id, fields={"bib_number": ""}, user_id=auteur.id,
    )
    db_session.flush()

    assert participation_repository.get(db_session, ligne_1.id).bib_number is None
    assert participation_repository.get(db_session, ligne_2.id).bib_number is None


# --- Valider / dévalider la saison d'un athlète (#709, US3) -----------------


def test_validate_season_consigne_le_geste(db_session, auteur):
    from app.repositories import season_validation_repository

    athlete = _coureur(db_session, "VALIDABLE")
    athlete_id = athlete.id

    admin_actions.validate_season(db_session, athlete_id=athlete_id, season=2025, user_id=auteur.id)

    validation = season_validation_repository.get_for_athlete_season(
        db_session, athlete_id=athlete_id, season=2025
    )
    assert validation is not None
    assert validation.validated_by_user_id == auteur.id

    entrees = _journal(db_session, "athlete", athlete_id)
    assert len(entrees) == 1
    assert entrees[0].action == "athlete.season_validation.create"
    assert entrees[0].payload["season"] == 2025


def test_validate_season_deja_validee_refuse_et_n_ecrit_rien_de_plus(db_session, auteur):
    athlete = _coureur(db_session, "DEJAVALIDE")
    athlete_id = athlete.id
    admin_actions.validate_season(db_session, athlete_id=athlete_id, season=2025, user_id=auteur.id)

    with pytest.raises(DuplicateError):
        admin_actions.validate_season(
            db_session, athlete_id=athlete_id, season=2025, user_id=auteur.id
        )

    assert len(_journal(db_session, "athlete", athlete_id)) == 1


def test_validate_season_sur_athlete_inexistant_refuse(db_session, auteur):
    with pytest.raises(NotFoundError):
        admin_actions.validate_season(db_session, athlete_id=4242, season=2025, user_id=auteur.id)


def test_unvalidate_season_retire_le_statut_et_consigne_le_geste(db_session, auteur):
    from app.repositories import season_validation_repository

    athlete = _coureur(db_session, "DEVALIDABLE")
    athlete_id = athlete.id
    admin_actions.validate_season(db_session, athlete_id=athlete_id, season=2025, user_id=auteur.id)

    admin_actions.unvalidate_season(
        db_session, athlete_id=athlete_id, season=2025, user_id=auteur.id
    )

    assert (
        season_validation_repository.get_for_athlete_season(
            db_session, athlete_id=athlete_id, season=2025
        )
        is None
    )
    entrees = _journal(db_session, "athlete", athlete_id)
    assert [e.action for e in entrees] == [
        "athlete.season_validation.delete",
        "athlete.season_validation.create",
    ]


def test_unvalidate_season_non_validee_refuse(db_session, auteur):
    athlete = _coureur(db_session, "NONVALIDE")

    with pytest.raises(NotFoundError):
        admin_actions.unvalidate_season(
            db_session, athlete_id=athlete.id, season=2025, user_id=auteur.id
        )


def test_season_quota_reflete_les_trois_signaux(db_session, auteur):
    """FR-012 — 3 épreuves validées + 1 bénévolat accepté + statut de validation.

    Depuis #779 (FR-008), une déclaration compte pour le quota une fois
    « validée » seulement — plus à sa simple création (#709). Depuis #780,
    le seul chemin de création restant est le formulaire self-service
    (`create_pending`) — le chemin admin (`declare_volunteer_action`) a été
    retiré."""
    athlete = _coureur(db_session, "QUOTA")
    for dossard in ("1", "2", "3"):
        _inscrit(db_session, athlete, _epreuve(db_session, f"Épreuve {dossard}", date(2025, 9, 1 + int(dossard))), dossard)
    action = volunteer_action_repository.create_pending(
        db_session, athlete_id=athlete.id, season=2025, declared_by_user_id=auteur.id,
        title="Ravitaillement", description="Tenue du poste de ravitaillement.",
    )
    volunteer_action_repository.set_status(db_session, action.id, "validee")
    admin_actions.validate_season(db_session, athlete_id=athlete.id, season=2025, user_id=auteur.id)

    quota = admin_actions.season_quota(db_session, athlete_id=athlete.id, season=2025)

    assert quota == {
        "validated_count": 3,
        "has_volunteer_action": True,
        "has_pending_volunteer_action": False,
        "season_validated": True,
        "quota_met": True,
        "season": 2025,
        "required_events": 3,
    }


def test_season_quota_sur_athlete_sans_activite(db_session, auteur):
    athlete = _coureur(db_session, "VIERGE")

    quota = admin_actions.season_quota(db_session, athlete_id=athlete.id, season=2025)

    assert quota == {
        "validated_count": 0,
        "has_volunteer_action": False,
        "has_pending_volunteer_action": False,
        "season_validated": False,
        "quota_met": False,
        "season": 2025,
        "required_events": 3,
    }


def test_season_quota_reports_a_pending_declaration_without_counting_it(db_session, auteur):
    """A self-service declaration awaiting moderation is not "none" (#1044)."""
    athlete = _coureur(db_session, "ATTENTE")
    volunteer_action_repository.create_pending(
        db_session, athlete_id=athlete.id, season=2025, declared_by_user_id=auteur.id,
        title="Ravitaillement", description="Tenue du poste de ravitaillement.",
    )

    quota = admin_actions.season_quota(db_session, athlete_id=athlete.id, season=2025)

    assert quota["has_volunteer_action"] is False
    assert quota["has_pending_volunteer_action"] is True


def test_season_quota_exclut_les_dns_et_les_courses_non_federales(db_session, auteur):
    """#845 — un DNS ou une discipline hors FFTRI ne doit pas compter dans les 3."""
    athlete = _coureur(db_session, "DNS")
    _inscrit(db_session, athlete, _epreuve(db_session, "Terminée", date(2025, 9, 1)), "1")
    participation_repository.create(
        db_session,
        athlete_id=athlete.id,
        course_id=_epreuve(db_session, "Non-partant", date(2025, 9, 2)).id,
        bib_number="2",
        status="DNS",
    )
    _inscrit(
        db_session,
        athlete,
        _epreuve(db_session, "Trail de Nantes", date(2025, 9, 3), event_type="trail"),
        "3",
    )

    quota = admin_actions.season_quota(db_session, athlete_id=athlete.id, season=2025)

    assert quota["validated_count"] == 1


# --- Attribuer un relais à ses équipiers (#894) ------------------------------

def _relais(db_session, *, nom_equipe="DUPONT Jean / MARTIN Paul", prenom_equipe=""):
    course = course_repository.get_or_create(
        db_session, name="Relais de Nantes", event_date=date(2026, 6, 1),
        event_type="triathlon-s", is_relay=True,
    )
    equipe = _coureur(db_session, nom_equipe, prenom=prenom_equipe)
    ligne = participation_repository.create(
        db_session, athlete_id=equipe.id, course_id=course.id, bib_number="7",
        is_relay=True, rank_overall=2,
    )
    jean = _coureur(db_session, "DUPONT", "Jean")
    paul = _coureur(db_session, "MARTIN", "Paul")
    db_session.flush()
    return course, equipe, ligne, jean, paul


def test_set_teammates_attribue_le_relais_a_chaque_equipier(db_session, auteur):
    _, equipe, ligne, jean, paul = _relais(db_session)

    admin_actions.set_teammates(
        db_session, participation_id=ligne.id, teammates=[jean.id, paul.id], user_id=auteur.id
    )

    resultat = participation_repository.get(db_session, ligne.id)
    assert resultat.athlete_id == jean.id
    assert [a.id for a in resultat.teammates] == [jean.id, paul.id]
    for athlete in (jean, paul):
        assert [p.id for p in participation_repository.list_for_athlete(db_session, athlete.id)] == [
            ligne.id
        ]


def test_set_teammates_garde_le_nom_de_l_equipe(db_session, auteur):
    _, _, ligne, jean, paul = _relais(db_session, nom_equipe="LES", prenom_equipe="Inconnus")

    admin_actions.set_teammates(
        db_session, participation_id=ligne.id, teammates=[jean.id, paul.id], user_id=auteur.id
    )

    assert participation_repository.get(db_session, ligne.id).team_name == "LES Inconnus"


def test_set_teammates_n_ecrase_pas_un_nom_d_equipe_deja_saisi(db_session, auteur):
    _, _, ligne, jean, paul = _relais(db_session)
    ligne.team_name = "Les Rapides"
    db_session.flush()

    admin_actions.set_teammates(
        db_session, participation_id=ligne.id, teammates=[jean.id, paul.id], user_id=auteur.id
    )

    assert participation_repository.get(db_session, ligne.id).team_name == "Les Rapides"


def test_set_teammates_purge_la_fiche_d_equipe_devenue_vide(db_session, auteur):
    _, equipe, ligne, jean, paul = _relais(db_session)
    equipe_id = equipe.id

    admin_actions.set_teammates(
        db_session, participation_id=ligne.id, teammates=[jean.id, paul.id], user_id=auteur.id
    )

    assert athlete_repository.get(db_session, equipe_id) is None


def test_set_teammates_epargne_une_fiche_d_equipe_encore_pourvue(db_session, auteur):
    _, equipe, ligne, jean, paul = _relais(db_session)
    _inscrit(db_session, equipe, _epreuve(db_session, "Autre relais", date(2026, 7, 1)), "3")
    equipe_id = equipe.id

    admin_actions.set_teammates(
        db_session, participation_id=ligne.id, teammates=[jean.id, paul.id], user_id=auteur.id
    )

    assert athlete_repository.get(db_session, equipe_id) is not None


def test_set_teammates_garde_la_fiche_d_origine_si_elle_est_equipiere(db_session, auteur):
    _, _, ligne, jean, paul = _relais(db_session)
    ligne.athlete_id = jean.id
    db_session.flush()

    admin_actions.set_teammates(
        db_session, participation_id=ligne.id, teammates=[paul.id, jean.id], user_id=auteur.id
    )

    assert athlete_repository.get(db_session, jean.id) is not None
    assert participation_repository.get(db_session, ligne.id).athlete_id == paul.id


def test_set_teammates_consigne_le_geste(db_session, auteur):
    course, equipe, ligne, jean, paul = _relais(db_session)
    equipe_id = equipe.id

    admin_actions.set_teammates(
        db_session, participation_id=ligne.id, teammates=[jean.id, paul.id], user_id=auteur.id
    )

    entrees = _journal(db_session, "participation", ligne.id)
    assert [e.action for e in entrees] == ["participation.set_teammates"]
    assert entrees[0].payload == {
        "course_id": course.id,
        "from_athlete_id": equipe_id,
        "teammate_ids": [jean.id, paul.id],
        "athletes_created": [],
        "athletes_purged": [equipe_id],
    }


def test_set_teammates_rejoue_sans_effet_ni_journal(db_session, auteur):
    _, _, ligne, jean, paul = _relais(db_session)
    admin_actions.set_teammates(
        db_session, participation_id=ligne.id, teammates=[jean.id, paul.id], user_id=auteur.id
    )

    admin_actions.set_teammates(
        db_session, participation_id=ligne.id, teammates=[jean.id, paul.id], user_id=auteur.id
    )

    assert len(_journal(db_session, "participation", ligne.id)) == 1


def test_set_teammates_recompose_et_purge_l_equipier_retire(db_session, auteur):
    _, _, ligne, jean, paul = _relais(db_session)
    marie = _coureur(db_session, "DURAND", "Marie")
    admin_actions.set_teammates(
        db_session, participation_id=ligne.id, teammates=[jean.id, paul.id], user_id=auteur.id
    )
    paul_id = paul.id

    admin_actions.set_teammates(
        db_session, participation_id=ligne.id, teammates=[jean.id, marie.id], user_id=auteur.id
    )

    assert [a.id for a in participation_repository.get(db_session, ligne.id).teammates] == [
        jean.id, marie.id,
    ]
    assert athlete_repository.get(db_session, paul_id) is None


def test_set_teammates_refuse_un_equipier_deja_classe_sur_l_epreuve(db_session, auteur):
    course, equipe, ligne, jean, paul = _relais(db_session)
    _inscrit(db_session, paul, course, "8")

    with pytest.raises(DuplicateError, match="MARTIN Paul"):
        admin_actions.set_teammates(
            db_session, participation_id=ligne.id, teammates=[jean.id, paul.id], user_id=auteur.id
        )

    assert participation_repository.get(db_session, ligne.id).teammates == []
    assert participation_repository.get(db_session, ligne.id).athlete_id == equipe.id
    assert _journal(db_session, "participation", ligne.id) == []


@pytest.mark.parametrize(
    "composition",
    [
        pytest.param(lambda jean, paul: [jean.id], id="un-seul"),
        pytest.param(lambda jean, paul: [jean.id, jean.id], id="doublon"),
        pytest.param(lambda jean, paul: [jean.id, paul.id] * 5, id="plus-de-huit"),
    ],
)
def test_set_teammates_refuse_une_composition_invalide(db_session, auteur, composition):
    _, _, ligne, jean, paul = _relais(db_session)

    with pytest.raises(DomainError):
        admin_actions.set_teammates(
            db_session, participation_id=ligne.id, teammates=composition(jean, paul),
            user_id=auteur.id,
        )

    assert participation_repository.get(db_session, ligne.id).teammates == []


def test_set_teammates_refuse_un_resultat_qui_n_est_pas_un_relais(db_session, auteur):
    course, source, cible, ligne = _duo(db_session)
    autre = _coureur(db_session, "AUTRE")

    with pytest.raises(DomainError, match="relais"):
        admin_actions.set_teammates(
            db_session, participation_id=ligne.id, teammates=[cible.id, autre.id],
            user_id=auteur.id,
        )


def test_set_teammates_refuse_un_resultat_ou_un_athlete_inconnu(db_session, auteur):
    _, _, ligne, jean, _ = _relais(db_session)

    with pytest.raises(NotFoundError):
        admin_actions.set_teammates(
            db_session, participation_id=9999, teammates=[jean.id, jean.id + 1000],
            user_id=auteur.id,
        )
    with pytest.raises(NotFoundError):
        admin_actions.set_teammates(
            db_session, participation_id=ligne.id, teammates=[jean.id, 9999], user_id=auteur.id
        )


def test_reassign_d_un_relais_attribue_vide_la_composition(db_session, auteur):
    _, _, ligne, jean, paul = _relais(db_session)
    admin_actions.set_teammates(
        db_session, participation_id=ligne.id, teammates=[jean.id, paul.id], user_id=auteur.id
    )
    cible = _coureur(db_session, "CIBLE")
    paul_id = paul.id

    admin_actions.reassign_participation(
        db_session, participation_id=ligne.id, athlete_id=cible.id, user_id=auteur.id
    )

    resultat = participation_repository.get(db_session, ligne.id)
    assert resultat.teammates == []
    assert resultat.athlete_id == cible.id
    assert athlete_repository.get(db_session, paul_id) is None


@pytest.mark.parametrize("cible", ["porteur", "autre-equipier"])
def test_reassign_d_un_relais_attribue_vers_l_un_de_ses_equipiers(db_session, auteur, cible):
    """FR-008 : pour ne garder qu'un coureur, le rattachement vide la composition."""
    _, _, ligne, jean, paul = _relais(db_session)
    admin_actions.set_teammates(
        db_session, participation_id=ligne.id, teammates=[jean.id, paul.id], user_id=auteur.id
    )
    garde, retire = (jean, paul) if cible == "porteur" else (paul, jean)
    retire_id = retire.id

    admin_actions.reassign_participation(
        db_session, participation_id=ligne.id, athlete_id=garde.id, user_id=auteur.id
    )

    resultat = participation_repository.get(db_session, ligne.id)
    assert resultat.teammates == []
    assert resultat.athlete_id == garde.id
    assert athlete_repository.get(db_session, retire_id) is None
    assert athlete_repository.get(db_session, garde.id) is not None


# --- Équipier saisi par son nom (#894, US2) ----------------------------------

def test_set_teammates_cree_un_equipier_saisi_par_son_nom(db_session, auteur):
    _, _, ligne, jean, _ = _relais(db_session)

    admin_actions.set_teammates(
        db_session, participation_id=ligne.id,
        teammates=[jean.id, admin_actions.NewTeammate("DURAND", "Marie")], user_id=auteur.id,
    )

    marie = athlete_repository.get_by_identity_keys(db_session, "DURAND", "Marie")
    assert marie is not None
    assert [a.id for a in participation_repository.get(db_session, ligne.id).teammates] == [
        jean.id, marie.id,
    ]
    assert _journal(db_session, "participation", ligne.id)[0].payload["athletes_created"] == [
        marie.id
    ]


def test_set_teammates_reutilise_la_fiche_d_un_nom_connu(db_session, auteur):
    _, _, ligne, jean, paul = _relais(db_session)

    admin_actions.set_teammates(
        db_session, participation_id=ligne.id,
        teammates=[jean.id, admin_actions.NewTeammate("martin", "paul")], user_id=auteur.id,
    )

    assert [a.id for a in participation_repository.get(db_session, ligne.id).teammates] == [
        jean.id, paul.id,
    ]
    assert _journal(db_session, "participation", ligne.id)[0].payload["athletes_created"] == []


def test_set_teammates_refuse_deux_fois_le_meme_nom_inconnu(db_session, auteur):
    _, _, ligne, jean, _ = _relais(db_session)

    with pytest.raises(DomainError):
        admin_actions.set_teammates(
            db_session, participation_id=ligne.id,
            teammates=[
                jean.id,
                admin_actions.NewTeammate("DURAND", "Marie"),
                admin_actions.NewTeammate("durand ", "marie"),
            ],
            user_id=auteur.id,
        )

    assert athlete_repository.get_by_identity_keys(db_session, "DURAND", "Marie") is None


def test_set_teammates_refuse_deux_noms_qui_ne_different_que_par_les_accents(db_session, auteur):
    _, _, ligne, jean, _ = _relais(db_session)

    with pytest.raises(DomainError):
        admin_actions.set_teammates(
            db_session, participation_id=ligne.id,
            teammates=[
                jean.id,
                admin_actions.NewTeammate("LEMÉE", "Élodie"),
                admin_actions.NewTeammate("LEMEE", "Elodie"),
            ],
            user_id=auteur.id,
        )


def test_set_teammates_refuse_un_nom_connu_deja_classe_sans_rien_creer(db_session, auteur):
    course, _, ligne, jean, paul = _relais(db_session)
    _inscrit(db_session, paul, course, "8")

    with pytest.raises(DuplicateError):
        admin_actions.set_teammates(
            db_session, participation_id=ligne.id,
            teammates=[
                jean.id,
                admin_actions.NewTeammate("DURAND", "Marie"),
                admin_actions.NewTeammate("MARTIN", "Paul"),
            ],
            user_id=auteur.id,
        )

    assert athlete_repository.get_by_identity_keys(db_session, "DURAND", "Marie") is None


def test_rescrape_renumbers_duplicated_ranks_like_every_import_path(db_session, auteur, scrape):
    """#914 : le re-scrape réimplémentait la boucle de persistance sans les
    rattrapages de lot. Deux rangs 1 publiés par groupe de genre (#757) revenaient
    tels quels sur l'épreuve qu'on voulait réparer."""
    from dataclasses import replace

    course = _epreuve(db_session)
    _inscrit(db_session, _coureur(db_session, "LENT"), course, "1")
    _inscrit(db_session, _coureur(db_session, "RAPIDE"), course, "2")
    db_session.commit()
    scrape([
        replace(_resultat(course, "1", "LENT", prenom="Coureur", total_time="02:10:00"),
                rank_overall=1, status="finisher", provider="raceresult"),
        replace(_resultat(course, "2", "RAPIDE", prenom="Coureur", total_time="01:59:00"),
                rank_overall=1, status="finisher", provider="raceresult"),
    ])

    events = list(course_rescrape_service.iter_rescrape_course(
        db_session, course_id=course.id, user_id=auteur.id, settings=_settings()
    ))

    assert events[-1]["phase"] == "done"
    rangs = {
        p.bib_number: p.rank_overall
        for p in participation_repository.list_for_course(db_session, course.id)
    }
    assert rangs == {"1": 2, "2": 1}


def test_no_caller_instantiates_the_persister_outside_import_persistence():
    """#914 : un seul point d'entrée public porte rattrapages de lot et boucle."""
    import inspect

    from app.services import course_rescrape_service

    assert "_Persister(" not in inspect.getsource(admin_actions)
    assert "_Persister(" not in inspect.getsource(course_rescrape_service)



# ── Verrou d'épreuve sur les gestes qui l'écrivent (#982) ────────────────────


def test_course_gestures_refuse_a_course_held_by_another_transaction(db_session, auteur, monkeypatch):
    """Suppression, correction, fusion : 409 tant qu'un re-scrape ou un import
    tient l'épreuve, au lieu d'écrire sous un scrape en vol."""
    from app.services import course_merge

    course = _epreuve(db_session, "Tenue", date(2026, 5, 17))
    autre = _epreuve(db_session, "Libre", date(2026, 5, 18))
    db_session.commit()
    _epreuve_verrouillee(monkeypatch, course.id)

    with pytest.raises(course_locks.CourseRescrapeAlreadyRunningError):
        admin_actions.delete_course(db_session, course_id=course.id, user_id=auteur.id)
    with pytest.raises(course_locks.CourseRescrapeAlreadyRunningError):
        admin_actions.update_course(
            db_session, course_id=course.id, fields={"name": "Renommée"}, user_id=auteur.id
        )
    with pytest.raises(course_locks.CourseRescrapeAlreadyRunningError):
        course_merge.merge_courses(
            db_session, course_id=autre.id, absorbed_id=course.id, user_id=auteur.id
        )
    assert course_repository.get(db_session, course.id).name == "Tenue"


def test_participation_gestures_refuse_a_course_held_by_another_transaction(
    db_session, auteur, monkeypatch
):
    course = _epreuve(db_session, "Tenue", date(2026, 5, 17))
    ligne = _inscrit(db_session, _coureur(db_session, "TENU"), course)
    cible = _coureur(db_session, "CIBLE")
    db_session.commit()
    _epreuve_verrouillee(monkeypatch, course.id)

    with pytest.raises(course_locks.CourseRescrapeAlreadyRunningError):
        admin_actions.delete_participation(db_session, participation_id=ligne.id, user_id=auteur.id)
    with pytest.raises(course_locks.CourseRescrapeAlreadyRunningError):
        admin_actions.reassign_participation(
            db_session, participation_id=ligne.id, athlete_id=cible.id, user_id=auteur.id
        )
    for geste in (
        admin_actions.validate_participation,
        admin_actions.reject_participation,
        admin_actions.unreject_participation,
    ):
        with pytest.raises(course_locks.CourseRescrapeAlreadyRunningError):
            geste(db_session, participation_id=ligne.id, user_id=auteur.id)


def test_wipes_refuse_while_a_course_is_held(db_session, auteur, monkeypatch):
    from app.repositories import lock_repository

    monkeypatch.setattr(lock_repository, "try_lock_all_courses", lambda _db: False)

    with pytest.raises(course_locks.CourseRescrapeAlreadyRunningError):
        admin_actions.wipe_all_participations(db_session, user_id=auteur.id)
    with pytest.raises(course_locks.CourseRescrapeAlreadyRunningError):
        admin_actions.wipe_all_courses(db_session, user_id=auteur.id)


def test_rescrape_persists_nothing_if_the_course_disappeared_during_the_scrape(
    db_session, auteur, monkeypatch
):
    """Hors PostgreSQL, rien n'empêche la suppression pendant le scrape : le
    re-scrape relit l'épreuve avant d'écrire, et s'arrête si elle a disparu."""
    course = _epreuve(db_session, "Fantome", date(2026, 5, 17))
    db_session.commit()
    course_id = course.id
    resultats = [_resultat(course, "1", "NOUVEAU")]

    def _scrape(url, **kwargs):
        course_repository.delete(db_session, course_repository.get(db_session, course_id))
        db_session.flush()
        return resultats, FanoutTrace(heats_enumerated=1)

    monkeypatch.setattr(import_dispatch, "registry_scrape_event_all", _scrape)

    events = list(course_rescrape_service.iter_rescrape_course(
        db_session, course_id=course_id, user_id=auteur.id, settings=_settings()
    ))

    assert events[-1]["phase"] == "error"
    assert "n'existe plus" in events[-1]["message"]
    assert athlete_repository.get_by_identity_keys(db_session, "NOUVEAU", "Jean") is None



def test_rescrape_retries_a_deadlock_like_every_import_path(db_session, auteur, scrape, monkeypatch):
    """#980 : le re-scrape admin partage le rejeu sur `40P01` des imports."""
    import psycopg
    from sqlalchemy.exc import OperationalError

    monkeypatch.setattr(deadlock.time, "sleep", lambda *_: None)
    course = _epreuve(db_session, "Rejeu", date(2026, 5, 17))
    db_session.commit()
    scrape([_resultat(course, "1", "REJOUE")])
    original_commit = db_session.commit
    appels: list[int] = []

    def _commit_deadlock_puis_ok():
        appels.append(1)
        if len(appels) == 1:
            raise OperationalError("UPDATE ...", {}, psycopg.errors.DeadlockDetected("deadlock"))
        original_commit()

    monkeypatch.setattr(db_session, "commit", _commit_deadlock_puis_ok)

    events = list(course_rescrape_service.iter_rescrape_course(
        db_session, course_id=course.id, user_id=auteur.id, settings=_settings()
    ))

    assert events[-1]["phase"] == "done"
    assert len(appels) == 2
    assert participation_repository.count_for_course(db_session, course.id) == 1



def test_rescrape_persists_nothing_if_another_session_renamed_the_course(
    db_session, auteur, monkeypatch
):
    """La relecture après le scrape doit lire la base, pas l'instance déjà
    chargée par la garde : un renommage commité par une autre session pendant
    les 30 à 40 s du scrape arrête le re-scrape (revue de lot 6)."""
    from sqlalchemy.orm import sessionmaker

    from app.models.course import Course

    course = _epreuve(db_session, "Avant", date(2026, 5, 17))
    db_session.commit()
    course_id = course.id
    resultats = [_resultat(course, "1", "NOUVEAU")]

    def _scrape(url, **kwargs):
        autre = sessionmaker(bind=db_session.get_bind())()
        autre.get(Course, course_id).name = "Renommée ailleurs"
        autre.commit()
        autre.close()
        return resultats, FanoutTrace(heats_enumerated=1)

    monkeypatch.setattr(import_dispatch, "registry_scrape_event_all", _scrape)

    events = list(course_rescrape_service.iter_rescrape_course(
        db_session, course_id=course_id, user_id=auteur.id, settings=_settings()
    ))

    assert events[-1]["phase"] == "error"
    assert "modifiée" in events[-1]["message"]



def test_deleting_a_source_refuses_a_course_held_by_a_switch(db_session, auteur, monkeypatch):
    """Revue de lot 6 : supprimer la source passive vers laquelle une bascule est
    en train de basculer se refuse en 409, au lieu de la faire échouer."""
    course, passive = _epreuve_deux_sources(db_session)
    db_session.commit()
    _epreuve_verrouillee(monkeypatch, course.id)

    with pytest.raises(course_locks.CourseRescrapeAlreadyRunningError):
        course_rescrape_service.delete_course_source(
            db_session, course_id=course.id, source_id=passive.id, user_id=auteur.id
        )


def test_set_teammates_refuse_un_equipier_oppose(db_session, auteur):
    """#334 : composer une équipe ne recrée pas, par son nom, une personne opposée."""
    from app.core.identity import identity_hash
    from app.repositories import opposition_repository
    from app.services.opposition_service import OpposedIdentityError

    _, _, ligne, jean, _ = _relais(db_session)
    opposition_repository.create(
        db_session, identity_hash=identity_hash("Durand", "Zoé"), requested_on=date(2026, 9, 1),
        applied_by_user_id=None,
    )

    with pytest.raises(OpposedIdentityError):
        admin_actions.set_teammates(
            db_session, participation_id=ligne.id,
            teammates=[jean.id, admin_actions.NewTeammate("DURAND", "Zoe")], user_id=auteur.id,
        )


# --- Un seul résultat validé par athlète et par épreuve (#1980) --------------


def _en_attente(db_session, athlete, course, **champs):
    ligne = participation_repository.create(
        db_session, athlete_id=athlete.id, course_id=course.id, is_pending_validation=True, **champs
    )
    db_session.flush()
    return ligne


def test_validate_participation_refuse_un_second_resultat_valide(db_session, auteur):
    course = _epreuve(db_session)
    coureur = _coureur(db_session, "DUPONT")
    premier = _en_attente(db_session, coureur, course)
    second = _en_attente(db_session, coureur, course)
    admin_actions.validate_participation(db_session, participation_id=premier.id, user_id=auteur.id)

    with pytest.raises(DuplicateError):
        admin_actions.validate_participation(db_session, participation_id=second.id, user_id=auteur.id)

    assert second.is_pending_validation is True
    assert _journal(db_session, "participation", second.id) == []
    assert course.participation_count == 1


@pytest.mark.parametrize("relais_valide_en_premier", [True, False])
def test_validate_participation_refuse_l_equipier_d_un_relais(db_session, auteur, relais_valide_en_premier):
    course = _epreuve(db_session)
    porteur = _coureur(db_session, "PORTEUR")
    equipier = _coureur(db_session, "EQUIPIER")
    relais = _en_attente(db_session, porteur, course, is_relay=True)
    participation_repository.replace_teammates(db_session, relais, [porteur.id, equipier.id])
    solo = _en_attente(db_session, equipier, course)
    premier, second = (relais, solo) if relais_valide_en_premier else (solo, relais)
    admin_actions.validate_participation(db_session, participation_id=premier.id, user_id=auteur.id)

    with pytest.raises(DuplicateError):
        admin_actions.validate_participation(db_session, participation_id=second.id, user_id=auteur.id)


def _scrape_with_failed_heat(monkeypatch, results):
    trace = FanoutTrace(heats_enumerated=2, failures=[{"heat_slug": "xs-relais", "reason": "503"}])
    monkeypatch.setattr(
        import_dispatch, "registry_scrape_event_all", lambda url, **kwargs: (results, trace)
    )


def test_rescrape_reports_failed_heats_on_a_partial_success(db_session, auteur, monkeypatch):
    course = _epreuve(db_session)
    db_session.commit()
    _scrape_with_failed_heat(monkeypatch, [_resultat(course, "1", "RESTE")])

    events = list(course_rescrape_service.iter_rescrape_course(
        db_session, course_id=course.id, user_id=auteur.id, settings=_settings()
    ))

    assert events[-1]["phase"] == "done", events[-1]
    assert events[-1]["failures"] == [{"heat_slug": "xs-relais", "reason": "503"}]


@pytest.mark.parametrize("other_heat", [False, True])
def test_rescrape_names_the_failed_heats_when_the_event_is_not_reached(
    db_session, auteur, monkeypatch, other_heat
):
    course = _epreuve(db_session)
    db_session.commit()
    results = [_resultat(course, "1", "AUTRE", event_name="Autre manche")] if other_heat else []
    _scrape_with_failed_heat(monkeypatch, results)

    events = list(course_rescrape_service.iter_rescrape_course(
        db_session, course_id=course.id, user_id=auteur.id, settings=_settings()
    ))

    assert events[-1]["phase"] == "error"
    assert "xs-relais (503)" in events[-1]["message"]
    assert ("« Autre manche »" in events[-1]["message"]) is other_heat


@pytest.mark.parametrize("other_heat", [False, True])
def test_switch_names_the_failed_heats_when_the_event_is_not_reached(
    db_session, auteur, monkeypatch, other_heat
):
    course, passive = _epreuve_deux_sources(db_session)
    db_session.commit()
    results = [_resultat_bascule(course, passive, "1", "A", event_name="Autre manche")] if other_heat else []
    _scrape_with_failed_heat(monkeypatch, results)

    events = list(course_rescrape_service.iter_switch_course_source(
        db_session, course_id=course.id, source_id=passive.id,
        user_id=auteur.id, settings=_settings(),
    ))

    assert events[-1]["phase"] == "error"
    assert "xs-relais (503)" in events[-1]["message"]
    assert "Rapprochez" not in events[-1]["message"]


def test_switch_reports_failed_heats_on_a_partial_success(db_session, auteur, monkeypatch):
    course, passive = _epreuve_deux_sources(db_session)
    db_session.commit()
    _scrape_with_failed_heat(monkeypatch, [_resultat_bascule(course, passive, "1", "A")])

    events = list(course_rescrape_service.iter_switch_course_source(
        db_session, course_id=course.id, source_id=passive.id,
        user_id=auteur.id, settings=_settings(),
    ))

    assert events[-1]["phase"] == "done", events[-1]
    assert events[-1]["failures"] == [{"heat_slug": "xs-relais", "reason": "503"}]


def test_switch_does_not_give_a_pending_bibless_entry_to_a_namesake_of_another_club(db_session, auteur, scrape):
    course, passive = _epreuve_deux_sources(db_session)
    row = _saisie(db_session, course, "SAISIE", None, validated=False)
    db_session.commit()
    line = _resultat_bascule(course, passive, None, "SAISIE")
    line.club = "BLAIN TRI"
    scrape([line])

    assert _basculer(db_session, auteur, course, passive)["phase"] == "done"

    kept = participation_repository.get(db_session, row.id)
    assert (kept.total_time, kept.club, kept.is_pending_validation) == ("00:59:00", "TCN", True)
    assert len(participation_repository.list_for_course(db_session, course.id)) == 2
