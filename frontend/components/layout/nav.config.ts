import type { LucideIcon } from "lucide-react";
import {
  Briefcase,
  CalendarClock,
  CalendarDays,
  ClipboardCheck,
  Fingerprint,
  Flag,
  Gauge,
  HandHeart,
  HeartHandshake,
  LayoutGrid,
  List,
  Map,
  UserCheck,
  UserCog,
  Users,
  UserRound,
} from "lucide-react";
import type { SessionUser } from "@/lib/types";

/**
 * Table de configuration **unique** de la navigation (proto « Navigation TCN »).
 * Ajouter une sous-fonction = une ligne ici, aucun composant à toucher.
 */

/**
 * Échelons d'accès : anonyme, connecté, connecté dont le compte est rattaché à
 * sa fiche (#1976). Les droits fins passent par `permission`. `ADMIN` est
 * déclaré, inerte : aucune session n'atteint ce rang.
 */
export const ROLE = { ANON: 0, CONNECTED: 1, LINKED: 2, ADMIN: 3 } as const;

/** Rang de la session pour `minRole` et `openToLinked`. */
export function rankOf(session: Pick<SessionUser, "athlete"> | null | undefined): number {
  if (!session) return ROLE.ANON;
  return session.athlete ? ROLE.LINKED : ROLE.CONNECTED;
}

/**
 * Destinations au plus dans la barre basse mobile (#1012), **par espace**,
 * avant l'onglet « Plus » qui ouvre le tiroir sur le reste. Quatre plus
 * « Plus » tiennent à 375 px, libellés sur une ligne et cibles de 44 px au
 * moins. Le back-office en garde une pour l'onglet « Sommaire » (#1298).
 */
export const BOTTOM_BAR_MAX = 4;

/** Pouvoir de consultation des pages retirées du grand public (#811, #879). */
export const PAGES_PREVIEW = "pages:preview";

/** La session porte-t-elle `pages:preview` ? Anonyme = non. */
export function hasPagesPreview(session: { permissions: string[] } | null): boolean {
  return session?.permissions.includes(PAGES_PREVIEW) ?? false;
}

export type NavItem = {
  id: string;
  /**
   * Ce que l'entrée annonce — et, pour un écran d'administration, **le titre de
   * la page elle-même** : `ecran()` le rend à son `PageHeader`. Un libellé de
   * rail qui diverge du titre d'arrivée (« Gestion des courses » → « Épreuves »)
   * fait douter d'avoir atterri au bon endroit (ADM-6).
   */
  label: string;
  /**
   * La phrase qui dit **à quoi sert l'écran**, au vouvoiement, telle que son
   * `PageHeader` l'affiche — même source, via `ecran()`. Portée par les entrées
   * d'administration : quatre de leurs libellés sont quasi synonymes pour un
   * bénévole occasionnel, et le sommaire `/admin` les désambiguïse par cette
   * phrase, avant le choix plutôt qu'après (ADM-6).
   */
  description?: string;
  /**
   * Libellé **visible** de la barre basse mobile, quand `label` n'y tient pas
   * sur une ligne (#1012 : cinq onglets au plus, ~75 px chacun à 375 px). Le
   * nom accessible commence par ce texte visible (WCAG 2.5.3, `AppNav`). Absent = `label` convient.
   */
  labelCourt?: string;
  /** Absent quand `soon` : rien à atteindre, donc rien à rendre. */
  href?: string;
  icon?: LucideIcon;
  minRole?: number;
  /**
   * Un code, ou plusieurs en **OU** : l'entrée est portée dès que la session en
   * détient un. Le OU sert les écrans dont les cartes relèvent de pouvoirs
   * attribuables séparément (`/admin/maintenance`, `/admin/acces`,
   * `/admin/adresses-adherents`, #1975) : n'en nommer qu'un cacherait l'écran
   * à qui porte seulement l'autre.
   */
  permission?: string | string[];
  /**
   * Écran pas encore livré : l'entrée reste déclarée ici — cette table **est**
   * la feuille de route de la navigation — mais `AppNav` ne la rend pas (#242).
   * Livrer l'écran tient alors en une ligne : poser le `href`, retirer le
   * `soon`.
   */
  soon?: boolean;
  /**
   * Ouverte à tout compte rattaché à sa fiche, **en plus** de qui porte
   * `permission` (#1976).
   */
  openToLinked?: boolean;
  /**
   * Clé du compteur affiché en badge, résolue par `useNavBadges`
   * (`lib/queries/nav-badges.ts`). Une **clé**, jamais un nombre : cette table
   * est de la configuration, elle ne fait pas de requête.
   *
   * Le badge est masqué à zéro — un « 0 » permanent est du bruit — et la requête
   * n'est émise que si la session porte le `permission` de l'entrée.
   */
  badge?: string;
  /**
   * Onglet de la barre basse mobile. Déclaré, jamais calculé sur le profil.
   * Dans l'espace public, réservé à une destination visible pour tous
   * (#1300) : la barre ne bouge pas quand la session arrive. Ailleurs,
   * l'espace n'est atteint qu'après sa garde, donc l'onglet peut porter un
   * `permission` (#1298).
   */
  bottomBar?: boolean;
  /**
   * Sous-section d'« Administration » (#1246), rendue en intertitre par le
   * rail et le sommaire `/admin`. Les entrées d'un même groupe se suivent
   * dans la table : c'est leur ordre qui fait celui des intertitres.
   */
  group?: string;
  /**
   * Section du guide admin qui documente l'écran (#1245), l'`id` d'une entrée
   * de `GUIDE_ADMIN` : `ecran()` en fait le lien « Aide » du `PageHeader`.
   * Une ancre plutôt qu'un import du guide, qui ferait entrer tout son texte
   * dans chaque page qui lit cette table (le rail les lit toutes).
   */
  helpAnchor?: string;
};

/** Les files de travail : le sommaire `/admin` les met en tête, compteur compris. */
export const TO_HANDLE = "À traiter";

export type SpaceId = "public" | "encadrement" | "admin";

/**
 * Les trois espaces de la navigation (#1295) : le rail et le tiroir ne
 * montrent que celui de la page courante. `home` est la destination du
 * sélecteur d'espace ; sans elle, la première destination visible en tient
 * lieu.
 */
export const SPACES: Record<SpaceId, { label: string; icon: LucideIcon; home?: string }> = {
  public: { label: "Consulter", icon: LayoutGrid, home: "/" },
  encadrement: { label: "Encadrement", icon: CalendarDays, home: "/encadrement" },
  admin: { label: "Back-office", icon: Briefcase, home: "/admin" },
};

/** Par préfixe de segment : `/administration` n'est pas `/admin`. */
export function spaceOf(pathname: string): SpaceId {
  const segment = pathname.split("/")[1];
  return segment === "admin" || segment === "encadrement" ? segment : "public";
}

export type NavSection = {
  id: string;
  label: string;
  icon: LucideIcon;
  minRole: number;
  space: SpaceId;
  /**
   * Section racine : ses destinations vivent à plat (pas d'intitulé de
   * catégorie, et une tuile par destination en rail compact).
   */
  root?: boolean;
  items: NavItem[];
};

export const NAV: NavSection[] = [
  {
    id: "consulter",
    label: "Consulter",
    icon: LayoutGrid,
    minRole: ROLE.ANON,
    space: "public",
    root: true,
    items: [
      { id: "accueil", label: "Accueil", href: "/", icon: LayoutGrid, bottomBar: true },
      { id: "monespace", label: "Mon espace", href: "/mon-espace", icon: UserRound },
      { id: "resultats", label: "Résultats", href: "/resultats", icon: List, bottomBar: true },
      // Sans `bottomBar` : la barre publique est pleine (`BOTTOM_BAR_MAX`), il vit sous « Plus ».
      { id: "calendrier", label: "Calendrier", href: "/calendrier", icon: CalendarClock },
      // `MapView.tsx` existe déjà, et la route `/carte` répond déjà en
      // direct : `soon` ne masque que l'entrée du rail (#10, #28), pas la
      // page. `pages:preview` (#811) la débloque en avant-première, pour un
      // profil qui veut vérifier son rendu avant l'ouverture au grand public.
      { id: "carte", label: "Carte", href: "/carte", icon: Map, soon: true, permission: "pages:preview" },
    ],
  },
  {
    id: "club",
    label: "Club",
    icon: Users,
    minRole: ROLE.ANON,
    space: "public",
    items: [
      // `ClubDashboard.tsx` porte la synthèse **et** les podiums (#128) : une
      // entrée pour les deux, pas une par bloc. `Gauge` et non `Trophy` — ce
      // dernier est le glyphe du podium scratch (`lib/podium-scope.tsx`), rendu
      // par `PodiumsList` sur cet écran même.
      { id: "vueclub", label: "Espace club", href: "/club", icon: Gauge, bottomBar: true },
      { id: "stats", label: "Statistiques", soon: true },
      // Page dédiée, distincte de « Espace club » (#274) : liste nominative
      // par saison, pas une synthèse.
      // Restreinte à `pages:preview` (#811) : la liste par saison reste
      // invisible tant que ce pouvoir n'est pas accordé, anonyme ou connecté.
      {
        id: "athletes-saison",
        label: "Athlètes par saison",
        href: "/club/athletes",
        icon: Users,
        permission: "pages:preview",
      },
      // Formulaire de crédit bénévole (#815/#823) : ouvert à l'adhérent
      // rattaché à sa fiche (#1976), et resté ouvert à `pages:preview` (#879).
      // La page applique la même règle (`benevolat/layout.tsx`).
      {
        id: "benevolat",
        label: "Bénévolat",
        href: "/benevolat",
        icon: HeartHandshake,
        permission: PAGES_PREVIEW,
        openToLinked: true,
      },
      // `/benevoles` reste hors du groupe `(public_restricted)` et garde sa
      // propre porte (`AccessGate`, #271) : un bénévole n'a jamais le mot de
      // passe du site, donc pas de `permission` ici non plus : l'entrée sert à
      // faire trouver la connexion (#832).
      {
        id: "benevoles",
        label: "Validation des épreuves",
        labelCourt: "Validation",
        href: "/benevoles",
        icon: UserCheck,
        badge: "validation",
        bottomBar: true,
      },
    ],
  },
  {
    id: "admin",
    label: "Administration",
    icon: Briefcase,
    minRole: ROLE.CONNECTED,
    space: "admin",
    items: [
      // Aucune entrée ne pointe `/admin` : la racine est le sommaire, avec les
      // files « À traiter » (#1246), et un `href` préfixe de tous les autres
      // allumerait cette entrée sur chaque écran d'administration.
      //
      // `permission` posé depuis #239 : sans lui, quelqu'un qui vient de se
      // connecter et n'a pas encore de rôle se voyait proposer un lien
      // cliquable dont l'API rend 403. C'est exactement ce que `permission`
      // sert à éviter.
      //
      // Sous-sections dans l'ordre de `group` (#1246) : 14 entrées à plat
      // mêlaient les files quotidiennes, le paramétrage et les gestes rares.
      // ── À traiter ──
      {
        id: "a-providers",
        label: "Fournisseurs en attente",
        description:
          "Fournisseurs de chronométrage non pris en charge, signalés automatiquement lors d'un import en échec.",
        href: "/admin/fournisseurs",
        helpAnchor: "fournisseurs",
        permission: "pending_providers:read",
        badge: "providers",
        group: TO_HANDLE,
      },
      // Pouvoir de lecture de l'écran : `courses:sources` garde les trois
      // routes qu'il consomme (liste, aperçu de fusion, fusion elle-même côté
      // #292) — poser `courses:delete` ici masquerait l'écran à qui peut voir
      // les doublons mais pas fusionner, ce que le composant distingue déjà.
      {
        id: "a-doublons",
        label: "Doublons suspects",
        description:
          "Paires d'épreuves qui désignent probablement le même événement — même URL, même identifiant de plateforme, ou noms proches à la même date.",
        href: "/admin/doublons",
        helpAnchor: "doublons",
        permission: "courses:sources",
        badge: "duplicates",
        group: TO_HANDLE,
      },
      {
        id: "a-identites",
        icon: Fingerprint,
        bottomBar: true,
        labelCourt: "Identités",
        label: "Identités des athlètes",
        description:
          "Fiches qui mêlent deux personnes, ou paires de fiches qui désignent probablement la même : chaque cas dit quoi faire et offre ses gestes.",
        href: "/admin/identites",
        helpAnchor: "identites",
        permission: "athletes:write",
        badge: "identities",
        group: TO_HANDLE,
      },
      {
        id: "a-quality",
        label: "Revalidation qualité",
        description:
          "Les épreuves dont l'indice de fiabilité doute. Inspecter, corriger, puis trancher — chaque décision est tracée.",
        href: "/admin/quality",
        helpAnchor: "quality",
        permission: "quality:override",
        badge: "quality",
        group: TO_HANDLE,
      },
      // Signalement public (#267) — même contraste que « Fournisseurs en
      // attente » : la soumission est ouverte à tous, la consulter exige
      // `feedback:read`.
      {
        id: "a-feedback",
        label: "Retours utilisateurs",
        description:
          "Signalements de bug et retours soumis depuis le bouton du site public.",
        href: "/admin/retours-utilisateurs",
        helpAnchor: "retours-utilisateurs",
        permission: "feedback:read",
        badge: "feedback",
        group: TO_HANDLE,
      },
      // ── Données ──
      // `courses:write` : la correction est le geste courant de l'écran, et
      // c'était la seule entrée de la section sans aucun `permission` — donc la
      // seule proposée à qui n'y peut rien faire (ADM-6). Qui porte
      // `courses:delete` sans l'écriture y arrive par l'URL et trouve la
      // suppression offerte, `CoursesAdminTable` testant les deux séparément :
      // la navigation n'est pas une garde.
      {
        id: "a-courses",
        icon: Flag,
        bottomBar: true,
        label: "Épreuves",
        description:
          "Corriger ou retirer une épreuve du catalogue. Ces actions sont irréversibles et tracées.",
        href: "/admin/courses",
        helpAnchor: "epreuves",
        permission: "courses:write",
        group: "Données",
      },
      // Liste nominative (#1202) : elle change ce que les compteurs du club
      // additionnent, comme la portée, mais par personne et par saison.
      {
        id: "a-membres",
        label: "Licenciés du club",
        description:
          "La liste des licenciés publiée par la FFTri, saison par saison. Un licencié rattaché à sa fiche fait compter ses résultats de la saison pour le club, même sans libellé de club.",
        href: "/admin/membres",
        helpAnchor: "membres",
        permission: "club_members:manage",
        badge: "members",
        group: "Données",
      },
      // Liste distincte des licenciés (#1334) : des adresses e-mail tirées
      // d'AssoConnect, qui reconnaissent un adhérent à la connexion.
      {
        id: "a-adresses-adherents",
        label: "Adresses d'adhérents",
        description:
          "Les adresses e-mail des adhérents, saison par saison, importées de l'export AssoConnect ou ajoutées à la main. Elles reconnaissent un adhérent à la connexion. Les demandes d'adhésion s'y traitent aussi.",
        href: "/admin/adresses-adherents",
        helpAnchor: "adresses-adherents",
        permission: ["member_emails:manage", "member_requests:review"],
        badge: "member_requests",
        group: "Données",
      },
      // Jamais d'office (#1325) : chaque rattachement d'un compte à sa fiche
      // passe par cette file, la liste d'adhérents n'y est qu'un indice.
      {
        id: "a-rattachements",
        label: "Rattachements de fiche",
        description:
          "Les demandes des adhérents : une fiche athlète entière à rattacher à leur compte, ou un seul résultat rangé sur une autre fiche à déplacer sur la leur. Et les comptes déjà rattachés.",
        href: "/admin/rattachements",
        helpAnchor: "rattachements",
        permission: "athlete_claims:review",
        badge: "claims",
        group: "Données",
      },
      // L'écran promis par cette entrée existe depuis #47. `batch:run` et non
      // `batch:read` : `permission` ne porte qu'un code, et c'est le lancement
      // qui donne son nom à l'écran — même arbitrage que `u-roles`.
      {
        id: "a-scrape",
        label: "Batches",
        description:
          "Relancer la récupération des épreuves déjà enregistrées, importer une liste d'épreuves depuis un fichier, et relire le bilan des lancements précédents.",
        href: "/admin/batches",
        helpAnchor: "batches",
        permission: "batch:run",
        group: "Données",
      },
      // ── Paramétrage ──
      // Distincte des Épreuves, et le libellé doit le rester : corriger une
      // épreuve rectifie une ligne, changer cette configuration redéfinit ce
      // que **tous** les compteurs additionnent.
      {
        id: "a-portee-compteurs",
        label: "Portée des compteurs",
        description:
          "Les orthographes sous lesquelles un chronométreur désigne le club, et les disciplines que les compteurs de triathlon laissent de côté.",
        href: "/admin/portee-compteurs",
        helpAnchor: "portee-compteurs",
        permission: "counter_scope:manage",
        group: "Paramétrage",
      },
      {
        id: "a-variantes-club",
        label: "Variantes de club",
        description:
          "Regrouper les orthographes d'un même club — hors TCN, qui garde son propre réglage — sous un nom affiché commun, pour « Top clubs » et le filtre du classement.",
        href: "/admin/variantes-club",
        helpAnchor: "variantes-club",
        permission: "club_aliases:manage",
        group: "Paramétrage",
      },
      // Pas d'entrée « Sessions » : #169 a livré la révocation **dans**
      // « Accès au back-office » — par adresse ligne à ligne, globale en bas de
      // page. Un second écran pour un unique bouton aurait coûté une entrée de
      // navigation de plus, sur un rail déjà long.
      // Une entrée `soon` sans pouvoir nommé : le catalogue n'en porte pas
      // d'évident, et en deviner un serait poser une règle à rectifier le jour
      // où l'écran sort. Sans conséquence, depuis #242 une entrée `soon` n'est
      // plus rendue du tout.
      { id: "a-flags", label: "Feature flags", minRole: ROLE.ADMIN, soon: true, group: "Paramétrage" },
      // ── Conformité ──
      // Lecture du journal existant (#117) — sans elle, la promesse de trace
      // de `DeleteCourseDialog`/`WipeCoursesCard` était invérifiable (#501,
      // ADM-5). Pouvoir dédié : le journal couvre des entités que
      // `courses:delete`/`participations:wipe_all` ne gardent pas.
      {
        id: "a-journal",
        label: "Journal d'administration",
        description:
          "L'historique des gestes d'administration sur les données — qui, quoi, quand. Rien ici ne s'annule.",
        href: "/admin/journal",
        helpAnchor: "journal",
        permission: "admin_log:read",
        group: "Conformité",
      },
      {
        id: "a-oppositions",
        label: "Oppositions",
        description:
          "Les personnes qui ont demandé le retrait de leurs résultats : délai de traitement, et enregistrement d'une opposition par nom.",
        href: "/admin/oppositions",
        helpAnchor: "oppositions",
        permission: "oppositions:manage",
        group: "Conformité",
      },
      // ── Gestes sans retour ──
      // Les deux purges globales vivaient en pied de `/admin/courses`, l'écran
      // où l'on vient corriger une date : feuilleter le catalogue jusqu'au bout
      // menait à un clic de la destruction de toute la base (#499, ADM-7). Un
      // écran à elles, et le voisinage disparaît.
      {
        id: "a-maintenance",
        label: "Maintenance",
        description:
          "Les gestes sans retour : vider les résultats, ou vider le catalogue entier. Rien ici ne se répare — chaque geste annonce son ampleur avant d'agir.",
        href: "/admin/maintenance",
        helpAnchor: "maintenance",
        permission: ["participations:wipe_all", "courses:wipe_all"],
        group: "Gestes sans retour",
      },
      // Le guide admin (#865) n'est volontairement **pas** ici : une entrée de
      // cette table compte dans le nombre d'écrans visibles par section
      // (`AdminIndex` — état vide, repli #482/NAV-2 sur une section à une
      // seule destination), et un `permission` la rendrait mécaniquement
      // visible à chaque fois qu'un autre écran l'est, cassant ces deux
      // invariants pour tout titulaire d'un seul pouvoir. Le lien vit à la
      // place dans `app/admin/layout.tsx`, hors du système de permissions par
      // écran — la garde du layout (≥ 1 pouvoir admin) suffit déjà. Voir
      // research.md.
    ],
  },
  {
    // Ce qui touche aux **personnes** et à ce qu'elles peuvent faire, en un
    // seul endroit : qui entre (#170), ce que chacun porte et ce que porte un
    // rôle (#115), à quoi l'on appartient (#197). C'était éclaté entre la page
    // `/admin` et une entrée « Utilisateurs & droits » que son échelon rendait
    // invisible.
    //
    // La section entière disparaît pour qui ne porte aucun de ces pouvoirs :
    // `AppNav` retire les sections que le filtrage vide.
    id: "utilisateurs",
    label: "Gestion des utilisateurs",
    icon: UserCog,
    minRole: ROLE.CONNECTED,
    space: "admin",
    items: [
      {
        id: "u-acces",
        label: "Accès et mots de passe",
        description:
          "Adresses autorisées au back-office, code d'accès du site, mot de passe bénévoles et fermeture des sessions ouvertes.",
        href: "/admin/acces",
        helpAnchor: "acces-backoffice",
        permission: ["allowed_emails:manage", "site_access:manage", "benevole_access:manage", "sessions:revoke"],
      },
      // `roles:assign` seul, alors que l'écran lit aussi `users:read` et
      // `roles:read` : `permission` reste un code unique, faute d'un rôle
      // réaliste qui porterait l'écriture sans les deux lectures. Et l'écran
      // dirait « accès refusé » plutôt que « aucun utilisateur » s'il arrivait.
      {
        id: "u-roles",
        label: "Rôles des utilisateurs",
        description:
          "Qui s'est connecté au moins une fois, et ce que chacun porte. Un rôle prend effet à la requête suivante, sans reconnexion.",
        href: "/admin/utilisateurs",
        helpAnchor: "utilisateurs",
        permission: "roles:assign",
      },
      // Composer un rôle (#240). Le pouvoir annoncé est celui d'écriture, mais
      // l'écran ne demande que `roles:read` pour s'afficher : qui porte la
      // lecture sans l'écriture y arrive par l'URL et le trouve en consultation,
      // sans aucun geste offert. La navigation n'est pas une garde.
      {
        id: "u-droits",
        label: "Droits des rôles",
        description:
          "Un rôle porte des pouvoirs ; les personnes portent des rôles. Une recomposition s'applique dès la requête suivante de chaque porteur, sans reconnexion.",
        href: "/admin/droits",
        helpAnchor: "droits",
        permission: "roles:write",
      },
      // `groups:assign` plutôt que `groups:read` : l'écran se **consulte** avec
      // la seule lecture, mais annoncer une destination où l'on ne pourrait
      // rien faire n'a pas d'intérêt, et `permission` reste un code unique.
      {
        id: "u-groupes",
        label: "Groupes d'appartenance",
        description:
          "À quoi chacun appartient — le Codir, les officiels, une section. Un groupe n'accorde aucun droit : ce que l'on peut faire vient des rôles.",
        href: "/admin/groupes",
        helpAnchor: "groupes",
        permission: "groups:assign",
      },
    ],
  },
  {
    // Encadrement et suivi des jeunes triathlètes (epic #863) — données
    // personnelles et sensibles (mineurs), fermées par pouvoir RBAC quel que
    // soit le rôle par ailleurs (`FEATURE_YOUTH`, `core/permissions.py`).
    // Section à part, jamais fondue dans « Administration » : ce n'est pas de
    // l'administration du site, c'est de l'encadrement sportif. Elle forme
    // l'espace Encadrement (#1297).
    //
    // Trois destinations, fusionnées en une seule section par #869 : #867
    // (profils) et #868 (calendrier) avaient chacune ajouté leur propre
    // entrée « Jeunes » en parallèle sur deux branches distinctes de l'epic
    // — l'une sous « Administration » (`a-jeunes`, aujourd'hui retirée),
    // l'autre en section racine à item unique. Deux entrées identiques
    // auraient obligé à deviner laquelle mène où, et l'appel, troisième
    // destination du même domaine, aurait aggravé la confusion en
    // s'ajoutant arbitrairement à l'une des deux (research.md D5 de
    // `specs/20260915-141516-appel-jeunes/`). Les trois items partagent
    // `jeunes:read` : l'écran se consulte avec ce seul pouvoir,
    // `jeunes:write` n'ouvrant que les formulaires d'édition (patron
    // `u-groupes` ci-dessus).
    id: "jeunes",
    label: "Encadrement",
    icon: CalendarDays,
    minRole: ROLE.CONNECTED,
    space: "encadrement",
    items: [
      {
        id: "j-profils",
        icon: Users,
        bottomBar: true,
        labelCourt: "Jeunes",
        label: "Profils",
        description:
          "Profils des jeunes encadrés par le club — contact d'urgence, âge, notes et journal de bord. Données personnelles, fermées à qui ne porte pas ce pouvoir.",
        href: "/encadrement/jeunes",
        permission: "jeunes:read",
      },
      // Groupes d'entraînement (#1291) : une séance qui vise un groupe en
      // inscrit les membres d'office.
      {
        id: "j-groupes",
        label: "Groupes d'entraînement",
        description:
          "Les groupes d'entraînement et leurs membres. Une séance qui vise un groupe y inscrit ses membres d'office.",
        href: "/encadrement/jeunes/groupes",
        permission: "jeunes:read",
      },
      {
        id: "j-calendrier",
        icon: CalendarDays,
        bottomBar: true,
        labelCourt: "Calendrier",
        label: "Calendrier des entraînements",
        description:
          "Les séances d'entraînement jeunes et leurs participants inscrits.",
        href: "/encadrement/jeunes/calendrier",
        permission: "jeunes:read",
      },
      // Appel de présence (#869) — pointage présent/absent d'une séance,
      // note de séance, notes sur un jeune. Consultable avec `jeunes:read`
      // seul ; marquer présent/absent ou ajouter un jeune exige
      // `jeunes:write`, gardé côté écran (patron #496) et côté API.
      {
        id: "j-appel",
        icon: ClipboardCheck,
        bottomBar: true,
        label: "Appel",
        description:
          "Pointer les jeunes présents ou absents à une séance, vérifier qu'aucun n'est manquant en fin de séance, et consigner une note.",
        href: "/encadrement/jeunes/appel",
        permission: "jeunes:read",
      },
      // Validation des déclarations de crédit d'athlète (#779, #817), passée
      // du back-office à l'Encadrement (#1297).
      {
        id: "a-benevolat-validation",
        icon: HandHeart,
        bottomBar: true,
        labelCourt: "Bénévolat",
        label: "Crédits bénévoles",
        description:
          "Déclarations de crédit d'athlète en attente, soumises par un membre depuis la page publique de bénévolat : accepter ou refuser.",
        href: "/encadrement/benevolat",
        permission: "athletes:volunteer_validate",
        badge: "volunteer",
      },
    ],
  },
];

/**
 * L'en-tête d'un écran — surtitre, titre, phrase — tenu **une fois**, ici, et
 * rendu aux deux endroits qui l'affichent : le `PageHeader` de la page, et la
 * tuile du sommaire `/admin`. Les tenir en double les a déjà fait diverger —
 * le rail annonçait « Gestion des courses » quand l'écran s'intitulait
 * « Épreuves » (ADM-6). Le surtitre suit la **section** pour la même raison :
 * écrit à la main, il annonçait « Maintenance » ou « Exploitation » sur quatre
 * écrans que le sommaire range sous « Administration », donc un changement de
 * lieu apparent en cours de route. Un écran absent de cette table est une
 * erreur de configuration, pas un cas à couvrir en silence.
 */
export function ecran(href: string): {
  eyebrow: string;
  title: string;
  description: string;
  helpHref?: string;
} {
  const section = NAV.find((s) => s.items.some((i) => i.href === href));
  const item = section?.items.find((i) => i.href === href);
  if (!section || !item?.description) {
    throw new Error(`Aucune entrée de navigation décrite pour ${href}`);
  }
  return {
    eyebrow: section.label,
    title: item.label,
    description: item.description,
    helpHref: item.helpAnchor && `/admin/guide#${item.helpAnchor}`,
  };
}

/** Les entrées se suivent par groupe dans la table : l'ordre des intertitres en découle (#1246). */
export function byGroup<T extends NavItem>(items: T[]): { group: string | undefined; items: T[] }[] {
  const groups: { group: string | undefined; items: T[] }[] = [];
  for (const item of items) {
    const last = groups.at(-1);
    if (last && last.group === item.group) last.items.push(item);
    else groups.push({ group: item.group, items: [item] });
  }
  return groups;
}

/**
 * Une entrée est-elle portée par cette session ? Le rail et le sommaire
 * `/admin` filtrent sur la **même** règle : un écran annoncé à un endroit et tu
 * à l'autre est un écran dont on ne sait plus à qui il s'adresse.
 */
export function estVisible(
  item: NavItem,
  pouvoirs: Set<string>,
  rank: number,
): item is NavItem & { href: string } {
  const aLePouvoir =
    !item.permission ||
    (item.openToLinked && rank >= ROLE.LINKED) ||
    (Array.isArray(item.permission)
      ? item.permission.some((code) => pouvoirs.has(code))
      : pouvoirs.has(item.permission));

  return (
    !!item.href &&
    // `soon` masque par défaut ; seul un `permission` explicite et satisfait
    // (`pages:preview`, #811) lève le masque — jamais son absence.
    (!item.soon || (!!item.permission && aLePouvoir)) &&
    rank >= (item.minRole ?? ROLE.ANON) &&
    aLePouvoir
  );
}

/**
 * Même règle que le rail, pour un lien posé **hors** du rail vers une de ses
 * destinations (#925) : un raccourci ne doit pas mener à un écran que le rail
 * tait à ce visiteur.
 */
export function destinationVisible(href: string, pouvoirs: Set<string>, rank: number): boolean {
  return NAV.some(
    (s) => rank >= s.minRole && s.items.some((i) => i.href === href && estVisible(i, pouvoirs, rank)),
  );
}
