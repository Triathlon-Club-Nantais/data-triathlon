import type { ManualWorkImpact } from "@/lib/types";
import { plural } from "@/lib/utils/format";

/**
 * Le travail humain qu'un geste destructif emporte (#1972, #1897). Rien quand il
 * n'y en a pas : une liste de zéros ferait perdre de vue ceux qui comptent.
 */
export function ManualWorkLoss({ impact }: { impact: ManualWorkImpact }) {
  const lignes = (
    [
      [impact.manual_entries, "saisie manuelle", "saisies manuelles"],
      [impact.locked_results, "résultat rattaché à la main", "résultats rattachés à la main"],
      [impact.composed_relays, "relais composé à la main", "relais composés à la main"],
      [impact.pending_claims, "réclamation en attente", "réclamations en attente"],
    ] as const
  ).filter(([nombre]) => nombre > 0);
  if (lignes.length === 0) return null;

  return (
    <div className="text-sm">
      <p className="font-medium text-destructive">Ne seront pas réimportés :</p>
      <ul className="list-disc space-y-1 pl-5">
        {lignes.map(([nombre, singulier, pluriel]) => (
          <li key={singulier}>
            <strong>{nombre}</strong> {plural(nombre, singulier, pluriel)}
          </li>
        ))}
      </ul>
    </div>
  );
}
