"""Inventaire des pouvoirs — la liste de référence de ce que l'application vérifie.

**Le pouvoir est ici ; le rôle et l'attribution sont en base.** C'est la décision
centrale du modèle (#115, `research.md` §D3), et elle se comprend de travers si
l'on confond deux choses :

- **Le code porté par un rôle est bien une donnée en base**, une chaîne dans une
  ligne de `role_permissions`, modifiable à chaud par `PATCH`.
- **Ce qui n'existe pas, c'est une table `permissions`** listant les codes
  possibles — un second inventaire doublant celui-ci. Le précédent explicite du
  dépôt est `Course.event_type`, chaîne en base et nomenclature en Python
  (`core/discipline.py`).

Ce que cette forme achète : **ajouter un pouvoir, c'est ajouter un membre à `P`**
— aucune migration (FR-014), aucun upsert au démarrage, et aucun sync capable
d'effacer des attributions en production parce qu'un module n'a pas été importé.

Aucune session, aucun état, aucune sortie : c'est ce qui autorise `core/`
(Principe II).
"""
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

#: Fonctionnalités, dans l'ordre d'affichage de `GET /admin/permissions`.
FEATURE_ROLES = "Rôles et accès"
#: Distincte de « Rôles et accès », et c'est ce qui rend l'écran de composition
#: lisible : mêler « attribuer les rôles » et « attribuer les groupes » dans le
#: même bloc est exactement le geste que ce regroupement existe pour éviter. Un
#: groupe dit à quoi on **appartient**, un rôle ce qu'on **peut faire** (#197).
FEATURE_GROUPS = "Groupes d'appartenance"
FEATURE_PENDING_PROVIDERS = "Chronométreurs signalés"
FEATURE_QUALITY = "Qualité des données"
FEATURE_COURSES = "Épreuves"
FEATURE_ATHLETES = "Athlètes"
FEATURE_PARTICIPATIONS = "Résultats"
FEATURE_BATCH = "Batches"
FEATURE_FEEDBACK = "Retours utilisateurs"
FEATURE_ADMIN_LOG = "Journal d'administration"
#: La portée des compteurs (#95) : ce que « fédéral » et « club » désignent.
#: Distincte des Épreuves — corriger une épreuve rectifie une ligne, changer
#: cette configuration redéfinit ce que tous les compteurs additionnent.
FEATURE_COUNTER_SCOPE = "Portée des compteurs"
#: Écrans publics retirés du grand public — livrés mais restreints
#: (`athletes-saison`) ou pas encore jugés prêts (`carte`, #811). Distincte des
#: autres fonctionnalités : ce pouvoir ne gouverne aucune ressource
#: d'administration, seulement la visibilité de pages publiques.
FEATURE_PAGES_PREVIEW = "Pages en avant-première"
#: Fusion des variantes de libellé, généralisée à tout club (#635) —
#: distincte de la portée des compteurs, réservée au TCN.
FEATURE_CLUB_ALIASES = "Variantes de club"
#: Licenciés du club par saison (#1202) : une liste nominative, distincte de la
#: portée des compteurs dont elle change pourtant le résultat.
FEATURE_CLUB_MEMBERS = "Licenciés du club"
#: Adresses e-mail des adhérents (#1334), importées d'AssoConnect : elles
#: reconnaissent un adhérent à la connexion. Distincte des licenciés (une
#: liste nominative FFTri) comme des accès au back-office.
FEATURE_MEMBER_EMAILS = "Adresses d'adhérents"
#: Encadrement et suivi des jeunes triathlètes (#863) — profils, calendrier
#: des entraînements, appel de présence. Distincte des autres fonctionnalités :
#: ces données sont personnelles et sensibles (mineurs), fermées à quiconque
#: ne porte pas ce pouvoir, quel que soit son rôle par ailleurs.
FEATURE_YOUTH = "Jeunes"


PermissionKind = Literal["administration", "supervision", "consultation"]


@dataclass(frozen=True, slots=True)
class Permission:
    """Un pouvoir : un code technique, et le français qui le présente.

    Gelée : un catalogue modifiable à l'exécution serait un état, et `core/`
    n'en porte pas. Le `code` est un identifiant anglais **stable** — il traverse
    la base, un renommage laisserait derrière lui des lignes inertes.
    """

    code: str
    label: str
    description: str
    feature: str
    #: Ce que le pouvoir ouvre (#1109, #1297). `consultation` : des pages
    #: publiques, aucun écran d'administration. `supervision` : l'espace
    #: Encadrement. Seul critère que lisent les gardes `/admin` et
    #: `/encadrement`, via `can_administer` et `can_supervise` de `GET /auth/me`.
    kind: PermissionKind = "administration"

    def __str__(self) -> str:  # `require_permission(P.X)` journalise le code seul
        return self.code


class P:
    """Les pouvoirs, nommés — `require_permission(P.ROLES_READ)`.

    Passer par un membre plutôt que par une chaîne littérale n'est pas du confort :
    `require_permission("pending_providres")` refuserait tout le monde, en
    silence et sans qu'aucun test ne bouge. Un méta-test AST
    (`tests/test_permissions_catalogue.py`) tient les deux bouts.
    """

    ROLES_READ = Permission(
        "roles:read",
        "Consulter les rôles",
        "Voir la liste des rôles, leur composition et l'inventaire des pouvoirs.",
        FEATURE_ROLES,
    )
    ROLES_WRITE = Permission(
        "roles:write",
        "Composer les rôles",
        "Créer, renommer, recomposer et supprimer des rôles.",
        FEATURE_ROLES,
    )
    ROLES_ASSIGN = Permission(
        "roles:assign",
        "Attribuer les rôles",
        "Donner et retirer un rôle à un utilisateur.",
        FEATURE_ROLES,
    )
    USERS_READ = Permission(
        "users:read",
        "Consulter les utilisateurs",
        "Voir la liste des personnes connectées au moins une fois et leurs rôles.",
        FEATURE_ROLES,
    )
    ALLOWED_EMAILS_MANAGE = Permission(
        "allowed_emails:manage",
        "Gérer les accès",
        "Consulter, ajouter et retirer les adresses autorisées à ouvrir une session.",
        FEATURE_ROLES,
    )
    SESSIONS_REVOKE = Permission(
        "sessions:revoke",
        "Révoquer les sessions",
        "Fermer les sessions ouvertes d'un compte, ou de tous d'un coup — la "
        "sienne comprise. Le geste d'incident, après une fuite de jetons.",
        FEATURE_ROLES,
    )
    VOLUNTEER_ACCESS_MANAGE = Permission(
        "benevole_access:manage",
        "Gérer l'accès bénévoles",
        "Consulter l'état du mot de passe partagé de la page bénévoles, le "
        "remplacer par une saisie ou en générer un nouveau de façon sécurisée.",
        FEATURE_ROLES,
    )
    SITE_ACCESS_MANAGE = Permission(
        "site_access:manage",
        "Gérer l'accès au site",
        "Consulter l'état du code d'accès du site, le remplacer par "
        "une saisie ou en générer un nouveau de façon sécurisée.",
        FEATURE_ROLES,
    )
    GROUPS_READ = Permission(
        "groups:read",
        "Consulter les groupes",
        "Voir la liste des groupes d'appartenance et la composition de chacun.",
        FEATURE_GROUPS,
    )
    GROUPS_WRITE = Permission(
        "groups:write",
        "Composer les groupes",
        "Créer, renommer et supprimer des groupes d'appartenance.",
        FEATURE_GROUPS,
    )
    GROUPS_ASSIGN = Permission(
        "groups:assign",
        "Gérer les membres",
        "Ajouter et retirer une personne d'un groupe d'appartenance.",
        FEATURE_GROUPS,
    )
    PENDING_PROVIDERS_READ = Permission(
        "pending_providers:read",
        "Consulter les signalements",
        "Voir la liste des chronométreurs non supportés signalés par les visiteurs.",
        FEATURE_PENDING_PROVIDERS,
    )
    PENDING_PROVIDERS_HANDLE = Permission(
        "pending_providers:handle",
        "Instruire les signalements",
        "Marquer un signalement comme traité et le retirer de la liste.",
        FEATURE_PENDING_PROVIDERS,
    )
    QUALITY_OVERRIDE = Permission(
        "quality:override",
        "Trancher la fiabilité",
        "Déclarer à la main qu'une épreuve est fiable ou douteuse, contre l'avis calculé.",
        FEATURE_QUALITY,
    )
    COURSES_DELETE = Permission(
        "courses:delete",
        "Supprimer une épreuve",
        "Retirer définitivement une épreuve, tous ses résultats, et les fiches "
        "athlète qui n'en auraient plus aucun.",
        FEATURE_COURSES,
    )
    COURSES_WIPE_ALL = Permission(
        "courses:wipe_all",
        "Purger toutes les épreuves",
        "Vider entièrement le catalogue des épreuves — sources et résultats "
        "compris — pour repartir d'une base strictement vierge.",
        FEATURE_COURSES,
    )
    COURSES_WRITE = Permission(
        "courses:write",
        "Corriger une épreuve",
        "Rectifier le nom, la date, le type ou le caractère relais d'une épreuve — "
        "les quatre champs qui la distinguent d'une autre.",
        FEATURE_COURSES,
    )
    COURSES_SOURCES = Permission(
        "courses:sources",
        "Arbitrer les sources d'une épreuve",
        "Choisir lequel des chronométreurs fait foi pour une épreuve publiée "
        "plusieurs fois — la bascule réécrit les résultats affichés.",
        FEATURE_COURSES,
    )
    ATHLETES_READ = Permission(
        "athletes:read",
        "Consulter les fiches athlète",
        "Rechercher un athlète et voir son identité complète, date de naissance "
        "comprise — la seule donnée personnelle que le site garde fermée.",
        FEATURE_ATHLETES,
    )
    ATHLETES_WRITE = Permission(
        "athletes:write",
        "Corriger un athlète",
        "Rectifier le nom, le prénom, la date de naissance ou le club actuel d'une "
        "fiche athlète. Le club corrigé ici ne suit plus les imports suivants ; "
        "les clubs portés par les résultats déjà enregistrés ne bougent pas.",
        FEATURE_ATHLETES,
    )
    OPPOSITIONS_MANAGE = Permission(
        "oppositions:manage",
        "Appliquer le droit d'opposition",
        "Rendre anonymes, définitivement, les résultats d'une personne qui s'oppose "
        "à leur publication, et consulter la liste des oppositions avec leurs délais. "
        "Les résultats importés ensuite à son nom arrivent anonymes.",
        FEATURE_ATHLETES,
    )
    ATHLETES_SEASON_VALIDATE = Permission(
        "athletes:season_validate",
        "Valider la saison d'un athlète",
        "Marquer — ou retirer — le statut de saison validée d'un athlète du "
        "club, geste humain distinct du calcul des compteurs. Ouvre aussi la "
        "liste nominative des athlètes par saison et l'export des saisons validées.",
        FEATURE_ATHLETES,
    )
    # Instruit — consulte la file d'attente des déclarations self-service
    # (#778), accepte ou refuse — sans jamais créer de déclaration lui-même.
    ATHLETES_VOLUNTEER_VALIDATE = Permission(
        "athletes:volunteer_validate",
        "Instruire les déclarations de bénévolat",
        "Consulter la file d'attente des déclarations de bénévolat en "
        "attente, puis les accepter ou les refuser pour le quota de "
        "validation de saison.",
        FEATURE_ATHLETES,
        kind="supervision",
    )
    # `participations:write` a existé (#115) puis a été retiré (#270) :
    # POST /participations est redevenue publique, la mise en quarantaine
    # d'un résultat déclaré (`is_pending_validation`) protégeant désormais
    # les agrégats publics à la place d'une session.
    PARTICIPATIONS_DELETE = Permission(
        "participations:delete",
        "Supprimer un résultat",
        "Retirer définitivement un résultat d'une épreuve.",
        FEATURE_PARTICIPATIONS,
    )
    PARTICIPATIONS_REASSIGN = Permission(
        "participations:reassign",
        "Rattacher un résultat",
        "Associer un résultat au bon athlète, quand un scraper a créé un doublon "
        "d'identité.",
        FEATURE_PARTICIPATIONS,
    )
    PARTICIPATIONS_WIPE_ALL = Permission(
        "participations:wipe_all",
        "Purger tous les résultats",
        "Vider entièrement la base des résultats pour repartir d'une base "
        "propre — par exemple avant de relire toutes les sources suite à un "
        "changement de logique d'import. Les épreuves et leurs sources "
        "restent intactes.",
        FEATURE_PARTICIPATIONS,
    )
    # Deux pouvoirs et non un : lancer une reprise réécrit les résultats de
    # centaines d'épreuves, en relire le bilan ne touche à rien. Les confondre
    # obligerait à donner le premier pour obtenir le second.
    BATCH_RUN = Permission(
        "batch:run",
        "Lancer un batch",
        "Lancer une reprise de la base ou l'import d'un fichier de résultats.",
        FEATURE_BATCH,
    )
    BATCH_READ = Permission(
        "batch:read",
        "Consulter les batches",
        "Suivre les lancements en cours et relire leurs bilans.",
        FEATURE_BATCH,
    )
    # Libellés délibérément distincts de PENDING_PROVIDERS_READ/_HANDLE
    # (« signalements » = chronométreurs non supportés) : les deux pouvoirs
    # partagent la même grille de composition de rôles, et « signalement » y
    # apparaîtrait deux fois pour deux ressources sans rapport (#267).
    FEEDBACK_READ = Permission(
        "feedback:read",
        "Consulter les retours utilisateurs",
        "Voir la liste des signalements de bug et retours soumis par les visiteurs.",
        FEATURE_FEEDBACK,
    )
    FEEDBACK_MANAGE = Permission(
        "feedback:manage",
        "Instruire les retours utilisateurs",
        "Changer le statut d'un retour et enregistrer l'URL de l'issue GitHub associée.",
        FEATURE_FEEDBACK,
    )
    COUNTER_SCOPE_MANAGE = Permission(
        "counter_scope:manage",
        "Gérer la portée des compteurs",
        "Déclarer les orthographes sous lesquelles un chronométreur désigne le "
        "club, et les disciplines que les compteurs de triathlon laissent de "
        "côté. Une modification change ce que tous les compteurs additionnent.",
        FEATURE_COUNTER_SCOPE,
    )
    CLUB_ALIASES_MANAGE = Permission(
        "club_aliases:manage",
        "Gérer les variantes de club",
        "Regrouper les orthographes d'un même club sous un nom affiché "
        "commun, pour « Top clubs » et le filtre du classement. Distinct de "
        "la portée des compteurs, réservée au TCN.",
        FEATURE_CLUB_ALIASES,
    )
    CLUB_MEMBERS_MANAGE = Permission(
        "club_members:manage",
        "Gérer les licenciés du club",
        "Relire la liste des licenciés publiée par la FFTri, importer celle "
        "d'une saison passée et rattacher un licencié à sa fiche. Un licencié "
        "rattaché fait compter ses résultats de la saison comme résultats du club.",
        FEATURE_CLUB_MEMBERS,
    )
    MEMBER_EMAILS_MANAGE = Permission(
        "member_emails:manage",
        "Gérer les adresses d'adhérents",
        "Consulter la liste des adresses e-mail des adhérents par saison, "
        "l'importer depuis l'export AssoConnect, y ajouter ou en retirer une adresse.",
        FEATURE_MEMBER_EMAILS,
    )
    ATHLETE_CLAIMS_REVIEW = Permission(
        "athlete_claims:review",
        "Valider les rattachements de fiche",
        "Voir les demandes de rattachement d'un compte à sa fiche athlète, avec "
        "leurs indices (licencié, adresse d'adhérent), et les valider ou les refuser. "
        "Un compte rattaché est reconnu adhérent.",
        FEATURE_MEMBER_EMAILS,
    )
    MEMBER_REQUESTS_REVIEW = Permission(
        "member_requests:review",
        "Valider les demandes d'adhésion",
        "Voir les demandes d'adhésion des comptes non adhérents (nom, date de naissance "
        "ou téléphone, adresse) et les valider ou les refuser. Valider ajoute l'adresse "
        "à la liste des adhérents de la saison.",
        FEATURE_MEMBER_EMAILS,
    )
    ADMIN_LOG_READ = Permission(
        "admin_log:read",
        "Consulter le journal d'administration",
        "Voir l'historique des gestes d'administration effectués sur les "
        "données — qui, quoi, quand.",
        FEATURE_ADMIN_LOG,
    )
    PAGES_PREVIEW = Permission(
        "pages:preview",
        "Voir les pages en avant-première",
        "Rend visibles, dans le rail de navigation, la liste des athlètes par "
        "saison et les pages encore marquées « bientôt » — la carte "
        "notamment — avant leur ouverture au grand public.",
        FEATURE_PAGES_PREVIEW,
        kind="consultation",
    )
    # Deux pouvoirs et non un : un accompagnant peut avoir besoin de consulter
    # un profil ou le calendrier sans pour autant écrire dans le journal de
    # bord d'un jeune, donnée personnelle et sensible.
    YOUTH_READ = Permission(
        "jeunes:read",
        "Consulter les jeunes",
        "Voir la liste des jeunes, leur profil (contact d'urgence, âge, "
        "notes, journal de bord), exporter ce profil ou l'assiduité d'un groupe et "
        "consulter le calendrier des entraînements.",
        FEATURE_YOUTH,
        kind="supervision",
    )
    YOUTH_WRITE = Permission(
        "jeunes:write",
        "Encadrer les jeunes",
        "Créer et modifier un profil jeune, tenir le calendrier des "
        "entraînements, faire l'appel de présence, ajouter ou supprimer une "
        "entrée du journal de bord.",
        FEATURE_YOUTH,
        kind="supervision",
    )
    # À part de YOUTH_WRITE : effacer un profil entier est réservé aux responsables.
    YOUTH_DELETE = Permission(
        "jeunes:delete",
        "Supprimer un profil jeune",
        "Effacer définitivement un profil jeune : journal de bord, tests, groupes "
        "et présences compris, ou en vider tout le contenu. Réservé aux responsables.",
        FEATURE_YOUTH,
        kind="supervision",
    )


#: L'inventaire, dans l'ordre d'affichage. `P` en est la façade d'appel ; un
#: méta-test vérifie que les deux ne divergent jamais.
ALL: tuple[Permission, ...] = (
    P.ROLES_READ,
    P.ROLES_WRITE,
    P.ROLES_ASSIGN,
    P.USERS_READ,
    P.ALLOWED_EMAILS_MANAGE,
    P.SESSIONS_REVOKE,
    P.VOLUNTEER_ACCESS_MANAGE,
    P.SITE_ACCESS_MANAGE,
    P.GROUPS_READ,
    P.GROUPS_WRITE,
    P.GROUPS_ASSIGN,
    P.PENDING_PROVIDERS_READ,
    P.PENDING_PROVIDERS_HANDLE,
    P.QUALITY_OVERRIDE,
    P.COURSES_WRITE,
    P.COURSES_SOURCES,
    P.COURSES_DELETE,
    P.COURSES_WIPE_ALL,
    P.ATHLETES_READ,
    P.ATHLETES_WRITE,
    P.OPPOSITIONS_MANAGE,
    P.ATHLETES_SEASON_VALIDATE,
    P.ATHLETES_VOLUNTEER_VALIDATE,
    P.PARTICIPATIONS_DELETE,
    P.PARTICIPATIONS_REASSIGN,
    P.PARTICIPATIONS_WIPE_ALL,
    P.BATCH_RUN,
    P.BATCH_READ,
    P.FEEDBACK_READ,
    P.FEEDBACK_MANAGE,
    P.COUNTER_SCOPE_MANAGE,
    P.CLUB_ALIASES_MANAGE,
    P.CLUB_MEMBERS_MANAGE,
    P.MEMBER_EMAILS_MANAGE,
    P.ATHLETE_CLAIMS_REVIEW,
    P.MEMBER_REQUESTS_REVIEW,
    P.ADMIN_LOG_READ,
    P.PAGES_PREVIEW,
    P.YOUTH_READ,
    P.YOUTH_WRITE,
    P.YOUTH_DELETE,
)

_BY_CODE: dict[str, Permission] = {permission.code: permission for permission in ALL}

#: Les codes seuls — c'est cet ensemble que la non-amplification intersecte
#: (FR-011), et c'est ce qui rend un code périmé retirable par tout le monde.
CODES: frozenset[str] = frozenset(_BY_CODE)


def get(code: str) -> Permission | None:
    """Le pouvoir portant ce code, ou `None` s'il est absent de l'inventaire."""
    return _BY_CODE.get(code)


def is_known(code: str) -> bool:
    """Ce code est-il de l'inventaire ? Un code inconnu n'accorde rien (FR-042)."""
    return code in _BY_CODE


def administers(codes: Iterable[str]) -> bool:
    """Ces codes ouvrent-ils au moins un écran du back-office ? (#1109)

    Ni un pouvoir de consultation ni un pouvoir d'encadrement ne compte, un
    code inconnu non plus.
    """
    return _any_of_kind(codes, "administration")


def supervises(codes: Iterable[str]) -> bool:
    """Ces codes ouvrent-ils au moins un écran de l'espace Encadrement ? (#1297)"""
    return _any_of_kind(codes, "supervision")


def _any_of_kind(codes: Iterable[str], kind: PermissionKind) -> bool:
    return any(
        (permission := _BY_CODE.get(code)) is not None and permission.kind == kind
        for code in codes
    )


@dataclass(frozen=True, slots=True)
class FeatureGroup:
    """Une fonctionnalité et les pouvoirs qu'elle offre, prêts à l'affichage."""

    feature: str
    permissions: tuple[Permission, ...]


def grouped_by_feature() -> list[FeatureGroup]:
    """L'inventaire rangé par fonctionnalité, dans l'ordre de déclaration.

    Composer un rôle en cochant dans une liste plate de treize codes techniques
    est le geste qu'on veut éviter — c'est ce regroupement qui rend l'écran
    lisible, et il n'a pas d'autre lecteur.
    """
    order: list[str] = []
    by_feature: dict[str, list[Permission]] = {}
    for permission in ALL:
        if permission.feature not in by_feature:
            order.append(permission.feature)
            by_feature[permission.feature] = []
        by_feature[permission.feature].append(permission)
    return [FeatureGroup(feature, tuple(by_feature[feature])) for feature in order]
