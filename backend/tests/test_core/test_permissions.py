"""L'inventaire des pouvoirs (#115, FR-001, FR-002, FR-040).

Ce module est le seul endroit du dépôt où la **liste de référence** des pouvoirs
existe. La base, elle, stocke les codes *portés par un rôle* — deux choses
distinctes, et les confondre a coûté une clarification (2026-08-05).

Aucun accès base, aucun réseau : c'est ce qui autorise `core/` (Principe II).
"""
import dataclasses

import pytest

from app.core import permissions
from app.core.permissions import P, Permission

#: Les vingt-et-un codes des contrats : les neuf de `contracts/admin-api.md`
#: (#115), les trois de `contracts/admin-groups-api.md` (#197), celui de la
#: liste d'autorisation (#170), les cinq des gestes correctifs (#117), les deux
#: du lancement de batches (#47), celui de la révocation d'urgence des
#: sessions (#169) et celui de l'arbitrage des sources d'une épreuve (#275 — la
#: bascule de #285, l'aperçu de fusion de #286, les doublons suspects de #288).
#: Écrits **à la main** ici, et c'est délibéré : un test qui
#: dériverait la liste du catalogue ne prouverait rien. C'est ce qui fait
#: qu'ajouter un pouvoir est un geste conscient — cette liste est le seul
#: endroit du dépôt qui s'y oppose.
#: `participations:write` (#115) a existé puis a été retiré (#270) : la route
#: qu'il gardait est redevenue publique, la mise en quarantaine du résultat
#: créé protégeant désormais les agrégats publics à sa place.
#: `jeunes:read` et `jeunes:write` (#866, epic #863) : catalogue posé par
#: avance de leur garde, qu'une sous-issue distincte pose ensuite
#: (#867/#868/#869) — cf. `tests/test_permissions_catalogue.py::GARDE_A_VENIR`.
CODES_ATTENDUS = {
    "roles:read",
    "roles:write",
    "roles:assign",
    "users:read",
    "allowed_emails:manage",
    "sessions:revoke",
    "benevole_access:manage",
    "site_access:manage",
    "groups:read",
    "groups:write",
    "groups:assign",
    "pending_providers:read",
    "pending_providers:handle",
    "quality:override",
    "courses:write",
    "courses:sources",
    "courses:delete",
    "courses:wipe_all",
    "athletes:read",
    "athletes:write",
    "oppositions:manage",
    "athletes:season_validate",
    "athletes:volunteer_validate",
    "participations:delete",
    "participations:reassign",
    "participations:wipe_all",
    "batch:run",
    "batch:read",
    "feedback:read",
    "feedback:manage",
    "counter_scope:manage",
    "club_aliases:manage",
    "club_members:manage",
    "member_emails:manage",
    "athlete_claims:review",
    "member_requests:review",
    "admin_log:read",
    "pages:preview",
    "jeunes:read",
    "jeunes:write",
    "jeunes:delete",
}


def test_le_catalogue_expose_exactement_les_codes_du_contrat():
    assert {pouvoir.code for pouvoir in permissions.ALL} == CODES_ATTENDUS


def test_aucun_code_n_est_en_double():
    codes = [pouvoir.code for pouvoir in permissions.ALL]
    assert len(codes) == len(set(codes))


@pytest.mark.parametrize("pouvoir", permissions.ALL, ids=lambda p: p.code)
def test_un_pouvoir_porte_son_francais_d_affichage(pouvoir: Permission):
    """Le `code` est un identifiant technique anglais ; le reste est affiché.

    Principe I : ce qui est visible d'un utilisateur est en français. Ces trois
    chaînes composent l'écran de composition d'un rôle.
    """
    assert pouvoir.label, f"{pouvoir.code} n'a pas de libellé"
    assert pouvoir.description, f"{pouvoir.code} n'a pas de description"
    assert pouvoir.feature, f"{pouvoir.code} n'est rattaché à aucune fonctionnalité"


@pytest.mark.parametrize("pouvoir", permissions.ALL, ids=lambda p: p.code)
def test_a_power_says_athlete_never_coureur(pouvoir: Permission):
    """#1082 : la personne se dit « athlète » dans toute copie utilisateur."""
    for texte in (pouvoir.label, pouvoir.description, pouvoir.feature):
        assert "coureur" not in texte.lower(), f"{pouvoir.code} : {texte}"


def test_site_access_is_called_access_code_not_password():
    """#1031 : l'adhérent dit « code d'accès », l'écran d'admin aussi."""
    description = P.SITE_ACCESS_MANAGE.description
    assert "code d'accès du site" in description
    assert "mot de passe" not in description


@pytest.mark.parametrize("pouvoir", permissions.ALL, ids=lambda p: p.code)
def test_un_code_suit_la_forme_domaine_deux_points_geste(pouvoir: Permission):
    """FR-040 — `<domaine>:<geste>`, en minuscules, sans espace.

    La forme CRUD n'est pas la norme : le geste nomme l'acte métier quand il en
    a un (`quality:override`), et retombe sur `read`/`write` sinon.
    """
    domaine, separateur, geste = pouvoir.code.partition(":")
    assert separateur == ":", f"{pouvoir.code} ne porte pas de « : »"
    assert domaine and geste
    assert pouvoir.code == pouvoir.code.lower()
    assert " " not in pouvoir.code


@pytest.mark.parametrize("pouvoir", permissions.ALL, ids=lambda p: p.code)
def test_un_pouvoir_est_immuable(pouvoir: Permission):
    """Dataclass **gelée** : un catalogue modifiable à chaud serait un état."""
    assert dataclasses.is_dataclass(pouvoir)
    with pytest.raises(dataclasses.FrozenInstanceError):
        pouvoir.code = "autre:chose"


def test_chaque_membre_nomme_de_la_facade_est_dans_le_catalogue():
    """`P` est la façade d'appel (`require_permission(P.ROLES_READ)`).

    Un membre qui n'y figurerait pas serait un pouvoir que le code sait citer et
    que l'inventaire ignore — exactement le couplage par chaîne qu'on ferme.
    """
    membres = {
        valeur
        for nom, valeur in vars(P).items()
        if not nom.startswith("_") and isinstance(valeur, Permission)
    }
    assert membres == set(permissions.ALL)


def test_l_acces_par_code_rend_le_pouvoir_ou_rien():
    assert permissions.get("quality:override") is P.QUALITY_OVERRIDE
    assert permissions.get("pending_providres") is None  # la coquille du contrat
    assert permissions.is_known("quality:override") is True
    # Un code plausible mais absent du catalogue. Ce n'était pas `courses:delete`
    # par hasard : #117 l'a rendu réel, et l'exemple a dû changer de code.
    assert permissions.is_known("courses:archive") is False


def test_le_catalogue_est_groupe_par_fonctionnalite_pour_l_affichage():
    """`GET /admin/permissions` sert cette forme telle quelle."""
    groupes = permissions.grouped_by_feature()

    assert groupes, "aucun groupe"
    assert [pouvoir for groupe in groupes for pouvoir in groupe.permissions] == list(
        permissions.ALL
    )
    intitules = [groupe.feature for groupe in groupes]
    assert len(intitules) == len(set(intitules)), "une fonctionnalité apparaît deux fois"


def test_le_module_ne_touche_ni_la_base_ni_le_reseau():
    """Vérifié sur la **source**, pas sur un appel : c'est une propriété du module.

    `core/` ne connaît ni `Session` ni repository (Principe II) ; un catalogue
    qui lirait la base rouvrirait la question tranchée par `research.md` §D3.
    """
    from pathlib import Path

    source = Path(permissions.__file__).read_text(encoding="utf-8")
    for interdit in ("sqlalchemy", "app.repositories", "app.models", "httpx", "Session"):
        assert interdit not in source, f"`{interdit}` apparaît dans core/permissions.py"


def test_only_pages_preview_is_a_consultation_power():
    """#1109 : le marqueur vit dans le catalogue, pas dans une liste du front."""
    assert [p.code for p in permissions.ALL if p.kind == "consultation"] == [P.PAGES_PREVIEW.code]


def test_supervision_powers_are_youth_and_volunteer_validation():
    """#1297 : l'espace Encadrement, distinct du back-office."""
    assert {p.code for p in permissions.ALL if p.kind == "supervision"} == {
        P.YOUTH_READ.code,
        P.YOUTH_WRITE.code,
        P.YOUTH_DELETE.code,
        P.ATHLETES_VOLUNTEER_VALIDATE.code,
    }


def test_administers_ignores_supervision_powers():
    assert permissions.administers({P.YOUTH_READ.code, P.YOUTH_WRITE.code}) is False
    assert permissions.administers({P.ATHLETES_VOLUNTEER_VALIDATE.code}) is False


def test_supervises_reads_only_supervision_powers():
    assert permissions.supervises({P.YOUTH_READ.code}) is True
    assert permissions.supervises({P.ATHLETES_VOLUNTEER_VALIDATE.code}) is True
    assert permissions.supervises({P.QUALITY_OVERRIDE.code, P.PAGES_PREVIEW.code}) is False
    assert permissions.supervises({"inconnu:code"}) is False
    assert permissions.supervises(set()) is False


def test_administers_ignores_consultation_and_unknown_codes():
    assert permissions.administers({P.QUALITY_OVERRIDE.code}) is True
    assert permissions.administers({P.PAGES_PREVIEW.code}) is False
    assert permissions.administers({"inconnu:code"}) is False
    assert permissions.administers(set()) is False
