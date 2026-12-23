"use client";
import { useSession } from "@/lib/queries/auth";

/** Dit pourquoi l'écran n'offre aucun lancement à qui ne porte que `batch:read` (#2026). */
export function BatchReadOnlyNotice() {
  const pouvoirs = useSession().data?.permissions ?? [];
  if (!pouvoirs.includes("batch:read") || pouvoirs.includes("batch:run")) return null;
  return (
    <p className="text-sm text-[var(--tcn-text-faint)]">
      Cet écran est en consultation : lancer une reprise ou un import demande le pouvoir « Lancer un batch ».
    </p>
  );
}
