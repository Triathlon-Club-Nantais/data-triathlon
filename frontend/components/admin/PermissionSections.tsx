"use client";
import { Fragment, type ReactNode } from "react";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api/client";
import { messageDeRefus } from "@/lib/api/refus";
import { useSession } from "@/lib/queries/auth";

/**
 * Écran dont chaque carte relève de son propre pouvoir (#1975) : une carte ne se
 * monte, donc n'interroge l'API, que pour qui le porte. Une seule réponse pour
 * l'écran entier quand la session n'en porte aucun, ou ne se lit pas.
 */
export function PermissionSections({
  sections,
  refus,
}: {
  sections: { permission: string; content: ReactNode }[];
  refus: Parameters<typeof messageDeRefus>[1];
}) {
  const session = useSession();
  if (session.isPending) return <Skeleton className="h-40 w-full" aria-label="Chargement de l'écran" />;
  if (session.error && !session.data)
    return (
      <EmptyState
        title="Vos pouvoirs n'ont pas pu être lus"
        description="Rechargez la page. Si le problème persiste, signalez-le depuis le bouton de retour du site."
      />
    );

  const visible = sections.filter((s) => session.data?.permissions.includes(s.permission));
  if (visible.length === 0)
    return <EmptyState {...messageDeRefus(new ApiError(session.data ? 403 : 401, "Refus"), refus)} />;
  return visible.map((s) => <Fragment key={s.permission}>{s.content}</Fragment>);
}
