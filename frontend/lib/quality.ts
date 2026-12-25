import { plural } from "@/lib/utils/format";

// Libellés utilisateur des anomalies de fiabilité d'une course.
// Codes canoniques : voir backend/app/services/quality.py — miroir strict.
import { participationStatusLabel } from "@/lib/labels";

/**
 * Rend `quality_issues` (dict {code: count}) en phrases françaises lisibles.
 * Un code inconnu est rendu tel quel avec son compteur, plutôt qu'ignoré :
 * un nouveau code côté backend restera visible en attendant la traduction.
 */
export function describeQualityIssues(issues: Record<string, number> | null | undefined): string[] {
  if (!issues) return [];
  return Object.entries(issues).map(([code, count]) => describeIssue(code, count));
}

function describeIssue(code: string, count: number): string {
  switch (code) {
    case "duplicate_bib":
      return `${count} ${plural(count, "dossard")} en doublon dans les données du chronométreur`;
    case "bib_held_by_entry":
      return `${count} ${plural(count, "résultat")} du chronométreur non enregistré${plural(count, "", "s")} : ${plural(count, "une saisie manuelle prend sa place", "des saisies manuelles prennent leur place")}`;
    case "rank_gap":
      return `${count} ${plural(count, "trou")} dans le classement`;
    case "duplicate_rank":
      return `${count} ${plural(count, "rang")} partagé${plural(count, "", "s")} par plusieurs arrivants`;
    case "finisher_without_time":
      return `${count} arrivant${plural(count, "", "s")} sans temps`;
    case "unknown_status":
      return `${count} statut${plural(count, "", "s")} hors nomenclature`;
    case "no_participation":
      return "Épreuve importée sans aucun résultat";
    case "no_finisher":
      return "Épreuve sans arrivant";
    case "invalid_finisher_time":
      return `${count} arrivant${plural(count, "", "s")} au temps illisible ou négatif`;
    case "non_finisher_with_result":
      return `${count} non-arrivant${plural(count, "", "s")} classé${plural(count, "", "s")} ou chronométré${plural(count, "", "s")}`;
    case "ranks_against_times":
      return `${count} ${plural(count, "rang")} qui ne ${plural(count, "suit", "suivent")} pas l'ordre des temps`;
    default:
      return `${code}: ${count}`;
  }
}

/**
 * Libellé nu d'un code d'anomalie — un **nom de catégorie**, pas une phrase.
 *
 * `describeIssue` porte un compteur (« 1 trou dans le classement ») : utile
 * dans la colonne Anomalies, absurde comme intitulé d'option de filtre. Cette
 * table sert ce second usage. Un code inconnu n'y figure pas : à l'appelant de
 * replier sur le code brut, comme le fait déjà `describeIssue`.
 */
export const QUALITY_ISSUE_LABELS: Record<string, string> = {
  duplicate_bib: "Dossards en doublon",
  bib_held_by_entry: "Résultats non enregistrés (saisie manuelle)",
  rank_gap: "Trous dans le classement",
  duplicate_rank: "Rangs partagés",
  finisher_without_time: `${participationStatusLabel("finisher", { form: "many" })} sans temps`,
  unknown_status: "Statuts hors nomenclature",
  no_participation: "Épreuve importée sans aucun résultat",
  no_finisher: "Épreuve sans arrivant",
  invalid_finisher_time: "Temps d'arrivée illisibles ou négatifs",
  non_finisher_with_result: "Non-arrivants classés ou chronométrés",
  ranks_against_times: "Rangs contraires aux temps",
};
