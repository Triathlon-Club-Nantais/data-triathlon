/**
 * Traduction des gestes et des payloads du journal d'administration (#501).
 *
 * Deux dictionnaires plats, sur le patron de `lib/sport-colors.ts` : source
 * unique, pas de logique par geste. `actionLabel` traduit le **code**
 * (`AdminActionLog.action`) ; `formatPayload` traduit les **clés** du JSON
 * libre qu'un geste a consigné, quel que soit le geste.
 */
import { FEEDBACK_STATUS_LABELS, PARTICIPATION_STATUSES, participationStatusLabel } from "@/lib/labels";

const ACTION_LABELS: Record<string, string> = {
  "course.delete": "Suppression d'une épreuve",
  "opposition.apply": "Opposition appliquée",
  "course.update": "Correction d'une épreuve",
  "course.merge": "Fusion de deux épreuves",
  "course.source.switch": "Bascule de la source active",
  "course.rescrape": "Relecture d'une source",
  "course.reliability": "Fiabilité tranchée manuellement",
  "courses.wipe_all": "Purge totale des épreuves",
  "participations.wipe_all": "Purge totale des résultats",
  "participation.reassign": "Réattribution d'un résultat",
  "participation.delete": "Suppression d'un résultat",
  "participation.validate": "Validation d'un résultat en attente",
  "participation.reject": "Rejet d'un résultat en attente",
  "participation.unreject": "Annulation d'un rejet",
  "participation.correct_fields": "Correction d'un résultat en attente",
  "athlete.update": "Correction d'une fiche athlète",
  "athlete.merge": "Fusion de deux fiches athlète",
  "athlete_identity.ignore": "Mise à l'écart d'une paire de fiches athlète",
  "athlete_identity.unignore": "Annulation de la mise à l'écart d'une paire de fiches athlète",
  "athlete_identity.dismiss": "Mise à l'écart d'un cas d'identité à une fiche",
  "athlete_identity.undismiss": "Annulation de la mise à l'écart d'un cas d'identité à une fiche",
  "athlete.detach": "Séparation de résultats vers une nouvelle fiche athlète",
  "athlete_identity.confirm_club": "Confirmation d'un club pour une fiche athlète",
  "athlete_identity.unconfirm_club": "Annulation de la confirmation d'un club pour une fiche athlète",
  "athlete.alias_remove": "Retrait d'une variante d'identité d'une fiche athlète",
  "club_members.sync": "Relecture de la liste FFTri des licenciés",
  "club_members.import": "Import d'une liste de licenciés",
  "club_member.link": "Rattachement d'un licencié à une fiche athlète",
  "club_member.unlink": "Annulation du rattachement d'un licencié à une fiche athlète",
  "member_emails.import": "Import de la liste des adresses d'adhérents",
  "member_emails.add": "Ajout d'une adresse d'adhérent",
  "member_emails.remove": "Retrait d'une adresse d'adhérent",
  "member_request.approve": "Validation d'une demande d'adhésion",
  "member_request.reject": "Refus d'une demande d'adhésion",
  "athlete_claim.approve": "Rattachement d'un compte à sa fiche athlète",
  "athlete_claim.reject": "Refus d'un rattachement de fiche",
  "athlete_claim.detach": "Détachement d'un compte de sa fiche par le club",
  "result_claim.approve": "Résultat réclamé déplacé sur la fiche de son auteur",
  "result_claim.reject": "Refus d'une réclamation de résultat",
  "counter_scope.entry_ambiguous": "Libellé de la portée marqué ambigu ou clair",
  "course_duplicate.ignore": "Paire de doublons suspects écartée",
  "course_duplicate.unignore": "Annulation de la mise à l'écart d'une paire de doublons suspects",
  "course_source.delete": "Suppression d'une source d'épreuve",
  "participation.set_teammates": "Équipiers d'un relais attribués",
  "athlete.season_validation.create": "Validation d'une saison",
  "athlete.season_validation.delete": "Annulation de la validation d'une saison",
  "athlete.volunteer_action.accept": "Acceptation d'une déclaration de bénévolat",
  "athlete.volunteer_action.reject": "Refus d'une déclaration de bénévolat",
  "athlete.volunteer_action.delete": "Suppression d'une déclaration de bénévolat",
  "club_alias.add": "Ajout d'une variante de club",
  "club_alias.remove": "Retrait d'une variante de club",
  "counter_scope.entry_add": "Ajout d'un libellé à la portée des compteurs",
  "counter_scope.entry_remove": "Retrait d'un libellé de la portée des compteurs",
  "site_access.password_replace": "Remplacement du code d'accès du site",
  "benevole_access.password_replace": "Remplacement du mot de passe bénévoles",
  "feedback.update": "Triage d'un retour utilisateur",
  "role.create": "Création d'un rôle",
  "role.update": "Modification d'un rôle",
  "role.delete": "Suppression d'un rôle",
  "role.grant": "Attribution d'un rôle",
  "role.revoke": "Retrait d'un rôle",
  "group.create": "Création d'un groupe",
  "group.update": "Modification d'un groupe",
  "group.delete": "Suppression d'un groupe",
  "group.member_add": "Ajout d'un membre à un groupe",
  "group.member_remove": "Retrait d'un membre d'un groupe",
  "allowed_email.add": "Ajout d'une adresse préinscrite",
  "allowed_email.remove": "Retrait d'une adresse préinscrite",
  "sessions.revoke": "Fermeture de sessions",
  "account.delete": "Suppression d'un compte",
  "pending_provider.handle": "Traitement d'un chronométreur signalé",
  "training_group.attendance_export": "Export de l'assiduité d'un groupe",
  "youth_profile.delete": "Suppression d'un profil jeune",
  "youth_profile.export": "Export d'un profil jeune",
  "youth_profile.log_entry_delete": "Suppression d'une entrée du journal d'un jeune",
  "youth_profile.measurement_delete": "Suppression d'un test d'un jeune",
  "youth_profile.membership_end": "Saisie de la fin d'adhésion d'un jeune",
  "youth_profile.membership_end_clear": "Effacement de la fin d'adhésion d'un jeune",
};

/** Le libellé français d'un geste, ou son code brut si le catalogue l'ignore. */
export function actionLabel(action: string): string {
  return ACTION_LABELS[action] ?? action;
}

/**
 * Gestes sans auteur humain, journalisés par le compte système faute d'acteur
 * (#1326) : le nom de ce compte, « Bénévoles (accès partagé) », laisserait croire
 * qu'un bénévole a supprimé le compte.
 */
const GESTES_SYSTEME = new Set(["account.delete"]);

/** L'auteur affiché d'une entrée du journal. */
export function actorLabel(entree: { action: string; user_name: string }): string {
  return GESTES_SYSTEME.has(entree.action) ? "Système" : entree.user_name;
}

const PAYLOAD_KEY_LABELS: Record<string, string> = {
  nom: "Nom",
  requested_on: "Date de la demande",
  anonymised_count: "Résultats anonymisés",
  prenom: "Prénom",
  birth_date: "Date de naissance",
  club: "Club",
  name: "Nom",
  event_date: "Date",
  event_type: "Type",
  is_relay: "Relais",
  bib_number: "Dossard",
  rank_overall: "Place au général",
  category: "Catégorie",
  participations_deleted: "Résultats détruits",
  athletes_purged: "Fiches athlète purgées",
  courses_deleted: "Épreuves détruites",
  courses_reset: "Épreuves remises en attente de relecture",
  previous_url: "Ancienne URL",
  new_url: "Nouvelle URL",
  participations_imported: "Résultats importés",
  source_url: "URL de la source",
  imported: "Importés",
  updated: "Mis à jour",
  skipped: "Ignorés",
  reconciled: "Rapprochés",
  course_id: "Épreuve",
  from_athlete_id: "Depuis l'athlète",
  to_athlete_id: "Vers l'athlète",
  athlete_id: "Athlète",
  athlete_name: "Nom de l'athlète",
  course_name: "Nom de l'épreuve",
  total_time: "Temps total",
  status: "Statut",
  was_pending_validation: "Était en attente de validation",
  source_added: "Source ajoutée",
  absorbed: "Épreuve absorbée",
  id: "Identifiant",
  notes: "Note",
  computed: "Verdict calculé",
  course_id_a: "Première épreuve",
  course_id_b: "Seconde épreuve",
  athlete_id_a: "Première fiche",
  athlete_id_b: "Seconde fiche",
  // Rattachement ou résultat réclamé : le geste le dit.
  claim_id: "Demande",
  request_id: "Demande d'adhésion",
  season: "Saison",
  added: "Adresses ajoutées",
  removed: "Adresses retirées",
  unchanged: "Adresses inchangées",
  ignored: "Lignes ignorées",
  club_key: "Club confirmé",
  alias_id: "Variante",
  last_name_key: "Nom de la variante",
  first_name_key: "Prénom de la variante",
  ambiguous: "Marqué ambigu",
  participation_ids: "Résultats déplacés",
  participation_id: "Résultat",
  manual_entries: "Saisies manuelles perdues",
  manual_entries_carried: "Saisies manuelles reportées",
  replaced_results: "Résultats publiés remplacés",
  locked_results: "Résultats rattachés à la main perdus",
  composed_relays: "Relais composés à la main perdus",
  pending_claims: "Réclamations perdues",
  claimed_by: "Réclamé par",
  teammates: "Équipiers",
  action_id: "Déclaration de bénévolat",
  log_entry_id: "Entrée du journal",
  measurement_id: "Test chronométré",
  url: "URL",
  provider: "Fournisseur",
  github_url: "Lien GitHub",
  slug: "Identifiant",
  description: "Description",
  organisation_id: "Organisation",
  permissions: "Pouvoirs",
  superuser: "Superutilisateur",
  role: "Rôle",
  created: "Nouvelle attribution",
  user_id: "Utilisateur",
  email: "Adresse",
  initial_role_id: "Rôle à l'inscription",
  accounts_reactivated: "Comptes réactivés",
  accounts_deactivated: "Comptes fermés",
  scope: "Portée",
  sessions: "Sessions fermées",
  accounts: "Comptes touchés",
  origin: "Origine",
  entra_oids: "Identifiants Microsoft Entra à effacer",
};

/** Clés qui désignent un coureur ou une épreuve : rendues en lien vers sa page. */
const LIEN_PAR_CLE: Record<string, string> = {
  athlete_id: "/athletes",
  from_athlete_id: "/athletes",
  to_athlete_id: "/athletes",
  athlete_id_a: "/athletes",
  athlete_id_b: "/athletes",
  course_id: "/courses",
  course_id_a: "/courses",
  course_id_b: "/courses",
};

/** L'entité visée, en tête du détail quand le payload n'y mène pas déjà. */
const ENTITES: Record<string, { label: string; href?: string; unique?: boolean }> = {
  athlete: { label: "Athlète", href: "/athletes" },
  course: { label: "Épreuve", href: "/courses" },
  participation: { label: "Résultat" },
  course_source: { label: "Source d'épreuve" },
  course_duplicate: { label: "Paire de doublons" },
  club_alias: { label: "Variante de club" },
  club_member: { label: "Licencié" },
  club_members_season: { label: "Liste des licenciés de la saison" },
  member_email: { label: "Adresse d'adhérent" },
  member_emails_season: { label: "Adresses d'adhérents de la saison" },
  counter_scope_entry: { label: "Libellé de la portée des compteurs" },
  site_access_config: { label: "Code d'accès du site", unique: true },
  benevole_access_config: { label: "Mot de passe bénévoles", unique: true },
  feedback: { label: "Retour utilisateur" },
  role: { label: "Rôle" },
  user: { label: "Utilisateur" },
  group: { label: "Groupe" },
  allowed_email: { label: "Adresse préinscrite" },
  opposition: { label: "Opposition" },
  sessions: { label: "Sessions" },
  pending_provider: { label: "Chronométreur signalé" },
  youth_profile: { label: "Profil jeune" },
  training_group: { label: "Groupe d'entraînement" },
};

export type LigneDetail = { label: string; value: string; href?: string };

/** Valeurs codées traduites, par clé : le backend écrit `scope: "all"` (#935). */
const PAYLOAD_VALUE_LABELS: Record<string, Record<string, string>> = {
  scope: { all: "tous les comptes" },
  origin: { request: "à la demande de son titulaire", inactivity: "5 ans sans activité", operator: "par l'exploitant, données du club passées au compte système" },
  status: {
    ...FEEDBACK_STATUS_LABELS,
    ...Object.fromEntries(PARTICIPATION_STATUSES.map((code) => [code, participationStatusLabel(code)])),
  },
};

function valueFor(key: string, v: unknown): string {
  return PAYLOAD_VALUE_LABELS[key]?.[String(v)] ?? formatValue(v);
}

function labelFor(key: string): string {
  return PAYLOAD_KEY_LABELS[key] ?? key;
}

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function formatValue(v: unknown): string {
  if (v === null || v === undefined) return "—";
  if (typeof v === "boolean") return v ? "oui" : "non";
  if (Array.isArray(v)) {
    return v.length === 0 ? "aucun" : `${v.length} (${v.map((item) => formatValue(item)).join(v.some(isRecord) ? " ; " : ", ")})`;
  }
  if (isRecord(v)) {
    return Object.entries(v)
      .map(([k, vv]) => `${labelFor(k)} : ${valueFor(k, vv)}`)
      .join(", ");
  }
  return String(v);
}

/**
 * Le détail lisible d'une entrée : un diff `avant → après` quand le payload
 * en porte un, sinon une ligne par clé restante — clé traduite si connue,
 * brute sinon.
 */
export function formatPayload(payload: Record<string, unknown> | null): LigneDetail[] {
  if (!payload) return [];

  const { before, after, ...reste } = payload;
  const lignes: LigneDetail[] = [];

  if (before !== undefined && after !== undefined) {
    if (isRecord(before) && isRecord(after)) {
      const champs = new Set([...Object.keys(before), ...Object.keys(after)]);
      for (const champ of champs) {
        if (JSON.stringify(before[champ]) !== JSON.stringify(after[champ])) {
          lignes.push({
            label: labelFor(champ),
            value: `${valueFor(champ, before[champ])} → ${valueFor(champ, after[champ])}`,
          });
        }
      }
    } else {
      lignes.push({
        label: "Modification",
        value: `${formatValue(before)} → ${formatValue(after)}`,
      });
    }
  }

  for (const [k, v] of Object.entries(reste)) {
    // Une ligne par résultat perdu (#1897) : à la suite, on ne voit plus où chacun finit.
    if (Array.isArray(v) && v.length > 0 && v.every(isRecord)) {
      lignes.push(...v.map((item) => ({ label: labelFor(k), value: formatValue(item) })));
      continue;
    }
    const base = LIEN_PAR_CLE[k];
    lignes.push(
      base && typeof v === "number"
        ? { label: labelFor(k), value: String(v), href: `${base}/${v}` }
        : { label: labelFor(k), value: valueFor(k, v) },
    );
  }

  return lignes;
}

/**
 * Le détail d'une entrée du journal : l'entité qu'elle vise, puis son payload
 * traduit. Aucune ligne ne reste muette (#1043) ni ne tait sur quoi porte le
 * geste, sauf pour une entité unique : le geste la nomme déjà.
 */
export function detailLines(entree: {
  action?: string;
  entity_type: string;
  entity_id: number;
  payload: Record<string, unknown> | null;
}): LigneDetail[] {
  const lignes = formatPayload(entree.payload);
  if (ENTITES[entree.entity_type]?.unique) return lignes;
  const cible = ligneCible(entree);
  const dejaDite =
    // 0 : sentinelle « base entière » du backend, aucune entité à désigner.
    entree.entity_id === 0 ||
    // L'identifiant d'une paire n'est que celui de sa première épreuve.
    entree.entity_type === "course_duplicate" ||
    lignes.some((ligne) => ligne.href !== undefined && ligne.href === cible.href);
  return lignes.length > 0 && dejaDite ? lignes : [cible, ...lignes];
}

function ligneCible(entree: { action?: string; entity_type: string; entity_id: number }): LigneDetail {
  const { label, href } = ENTITES[entree.entity_type] ?? { label: entree.entity_type };
  // L'épreuve supprimée n'a plus de page.
  if (href && entree.action !== "course.delete") {
    return { label, value: String(entree.entity_id), href: `${href}/${entree.entity_id}` };
  }
  // L'identifiant d'une liste de saison est l'année.
  const estUneSaison = entree.entity_type.endsWith("_season");
  return { label, value: estUneSaison ? String(entree.entity_id) : `n° ${entree.entity_id}` };
}
