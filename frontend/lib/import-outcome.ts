import type { ImportState } from "@/hooks/useImportStream";
import { formatAttente, motCompte, plural } from "@/lib/utils/format";

/**
 * Lecture de l'issue d'un import, partagée par l'écran d'import et le toast
 * global de `ImportStreamProvider` (#1062) : les deux disent la même chose,
 * avec les mêmes mots.
 */

/** Quatre causes, chacune son geste (#491, ACT-2). `errorStatus` vaut `null` quand
 *  le flux s'est ouvert avant d'annoncer l'échec : c'est le **seul** cas où la
 *  page est en cause, donc le seul qui vaille une saisie manuelle et un
 *  signalement au back-office. Sauf `already_running` (#2000) : l'import en cours
 *  va écrire le résultat, il n'y a rien à saisir. */
export type MotifEchec = "plafond" | "service" | "coupure" | "en_cours" | "differe" | "trop_grande" | "lecture";

export function motifEchec(state: Pick<ImportState, "phase" | "errorStatus" | "errorKind">): MotifEchec | null {
  if (state.phase !== "error") return null;
  if (state.errorKind === "already_running") return "en_cours";
  // Le serveur continue l'import après une coupure (#2230) : ce n'est pas un service muet.
  if (state.errorKind === "stream_cut") return "coupure";
  // Épreuve trop grande pour le site (#2001) : confiée au batch, ou non.
  if (state.errorKind === "deferred" || state.errorKind === "updating") return "differe";
  if (state.errorKind === "deferral_failed") return "trop_grande";
  if (state.errorStatus === 429) return "plafond";
  if (state.errorStatus === 0 || (state.errorStatus !== null && state.errorStatus >= 500)) return "service";
  return "lecture";
}

export function titreDiffere(errorKind: ImportState["errorKind"]): string {
  return errorKind === "updating" ? "Épreuve déjà en ligne" : "Épreuve disponible plus tard";
}

/** L'événement d'analytics d'une issue en erreur. Un import différé (#2001) n'est pas
 *  un échec ; la cause reste fermée, jamais le message. */
export function evenementErreur(motif: MotifEchec): [string, Record<string, string>] {
  return motif === "differe"
    ? ["results_import_deferred", {}]
    : ["results_import_failed", { reason: motif }];
}

/** Seul un fournisseur ou une forme d'adresse inconnus se signalent (#1869) :
 *  des résultats indisponibles chez un fournisseur pris en charge, non. */
export function aSignaler(state: Pick<ImportState, "phase" | "errorStatus" | "errorKind">): boolean {
  return (
    motifEchec(state) === "lecture" &&
    (state.errorKind === "unsupported_provider" || state.errorKind === "unsupported_url")
  );
}

/** Un import qui ramène des séries en échec n'est pas un import réussi (#491, ACT-3). */
export function estPartiel(state: Pick<ImportState, "phase" | "failures">): boolean {
  return state.phase === "done" && state.failures.length > 0;
}

/** Ce que le serveur dit des adresses non enregistrées, sans répétition (#2018). */
export function avisSources(state: Pick<ImportState, "passiveSources">): string[] {
  return [...new Set((state.passiveSources ?? []).map((source) => source.message))];
}

/** Rien d'ajouté ni de mis à jour, et le serveur dit pourquoi : ce n'est pas un doublon. */
export function estIgnore(
  state: Pick<ImportState, "phase" | "failures" | "imported" | "updated" | "passiveSources">,
): boolean {
  return (
    state.phase === "done" &&
    !estPartiel(state) &&
    state.imported === 0 &&
    state.updated === 0 &&
    avisSources(state).length > 0
  );
}

/** `!partiel` en tête : un import tout en cache **plus** une série perdue ne
 *  doit pas escamoter la liste des manques derrière « déjà enregistrés ». */
export function estDoublon(
  state: Pick<
    ImportState,
    "phase" | "failures" | "cached" | "imported" | "updated" | "skipped" | "passiveSources" | "courses"
  >,
): boolean {
  return (
    state.phase === "done" &&
    !estPartiel(state) &&
    !estIgnore(state) &&
    // Sans ligne traitée, seule une épreuve en base permet de dire « déjà enregistrés » (#2280).
    (state.cached ||
      (state.imported === 0 && state.updated === 0 && (state.skipped > 0 || state.courses.length > 0)))
  );
}

/** Rien d'enregistré et aucune épreuve connue : ni succès ni doublon (#2293). */
export function estSansResultat(state: Parameters<typeof estDoublon>[0]): boolean {
  return (
    state.phase === "done" &&
    !estPartiel(state) &&
    !estIgnore(state) &&
    !estDoublon(state) &&
    state.imported === 0 &&
    state.updated === 0
  );
}

export const SANS_RESULTAT = {
  titre: "Aucun résultat à enregistrer",
  description: "Vérifiez que la page affiche un classement, ou saisissez votre résultat à la main.",
};

/** « N résultats ajoutés · M mis à jour · K déjà présents », les libellés du bilan à l'écran. */
export function bilanResultats(imported: number, updated: number, skipped: number): string {
  return `${motCompte(imported, "résultat")} ${plural(imported, "ajouté")} · ${updated} mis à jour · ${skipped} déjà ${plural(skipped, "présent")}`;
}

/** Titre et phrase d'un échec, construits sur sa **cause**, jamais sur le
 *  message d'exception : une coupure réseau y porte le texte anglais du
 *  navigateur (« Failed to fetch »). Seule la lecture impossible reprend le
 *  message du flux, rédigé en français par le scraper pour dire quoi corriger. */
export function echecImport(
  state: Pick<ImportState, "phase" | "errorStatus" | "errorKind" | "error">,
  attenteRestante: number,
): { titre: string; description: string } | null {
  const motif = motifEchec(state);
  if (motif === "plafond")
    return {
      titre: "Trop d'imports dans l'heure",
      description:
        attenteRestante > 0
          ? `Réessayez dans ${formatAttente(attenteRestante)}.`
          : "Vous pouvez réessayer maintenant.",
    };
  if (motif === "service")
    return {
      titre: "Le service n'a pas répondu",
      description: "Connexion interrompue ou service momentanément indisponible. L'adresse collée n'est pas en cause.",
    };
  if (motif === "coupure")
    return {
      titre: "Connexion coupée avant la fin",
      description: "La suite ne nous est pas parvenue, mais l'import a pu continuer. Vous pouvez renvoyer la même adresse sans risque.",
    };
  if (motif === "en_cours")
    return {
      titre: "Import déjà en cours",
      description: state.error ?? "Cette épreuve est en cours d'import. Réessayez dans quelques minutes.",
    };
  if (motif === "differe")
    return { titre: titreDiffere(state.errorKind), description: state.error ?? "" };
  if (motif === "trop_grande")
    return { titre: "Épreuve trop grande pour être importée maintenant", description: state.error ?? "" };
  if (motif === "lecture")
    return {
      titre: "Impossible d'importer automatiquement",
      description: state.error ?? "Le lien fourni n'a pas pu être lu.",
    };
  return null;
}
