import type { AdminOppositionPreview } from "@/lib/types";
import { motCompte, plural } from "@/lib/utils/format";

/** Ce que la confirmation d'administration ajoute quand d'autres fiches seront anonymisées. */
export function avertissementFiches({ athletes, variant_athletes: variantes }: AdminOppositionPreview): string {
  const homonymes = athletes - variantes.length;
  let texte =
    homonymes > 1
      ? ` Attention : ${homonymes} fiches portent le même nom et le même prénom, elles seront toutes anonymisées.`
      : "";
  if (variantes.length === 1) {
    texte += ` Cela vise aussi la fiche ${variantes[0]}, qui porte cette graphie en variante.`;
  } else if (variantes.length > 1) {
    texte += ` Cela vise aussi les fiches ${variantes.join(", ")}, qui portent cette graphie en variante.`;
  }
  return texte;
}

/** Le compte rendu d'une opposition (#334), le même depuis la fiche et depuis l'écran des oppositions. */
export function messageApplique(anonymises: number): string {
  if (anonymises === 0) return "Opposition enregistrée : aucun résultat à ce nom pour l'instant.";
  return `Opposition appliquée : ${motCompte(anonymises, "résultat")} ${plural(anonymises, "anonymisé")}.`;
}
