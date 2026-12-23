import type { ManualWorkImpact } from "@/lib/types";
import { plural } from "@/lib/utils/format";

/**
 * Le travail humain qu'un geste destructif emporte (#1972, #1897). Les sortes à
 * zéro sont tues : elles feraient perdre de vue celles qui comptent.
 */
export function ManualWorkLoss({ impact, emptyMessage }: { impact: ManualWorkImpact; emptyMessage?: string }) {
  const rows = (
    [
      [impact.manual_entries, "saisie manuelle", "saisies manuelles"],
      [impact.locked_results, "résultat rattaché à la main", "résultats rattachés à la main"],
      [impact.composed_relays, "relais composé à la main", "relais composés à la main"],
      [impact.pending_claims, "réclamation en attente", "réclamations en attente"],
    ] as const
  ).filter(([count]) => count > 0);
  if (rows.length === 0) return emptyMessage ? <p className="text-sm">{emptyMessage}</p> : null;

  return (
    <div className="text-sm">
      <p className="font-medium text-destructive">Ne seront pas réimportés :</p>
      <ul className="list-disc space-y-1 pl-5">
        {rows.map(([count, singular, pluralForm]) => (
          <li key={singular}>
            <strong>{count}</strong> {plural(count, singular, pluralForm)}
          </li>
        ))}
      </ul>
    </div>
  );
}
