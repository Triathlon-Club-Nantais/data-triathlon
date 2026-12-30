import { Suspense, type ReactNode } from "react";
import { PageShell } from "@/components/layout/PageShell";
import { SiteAccessGuard } from "@/components/site-access/site-access-guard";
import { Skeleton } from "@/components/ui/skeleton";

/**
 * Garde d'accès au site (#509) — ferme tout ce qui vit sous ce groupe de
 * routes derrière le mot de passe partagé aux adhérents.
 *
 * Un layout, et non `middleware.ts` : même raison que `admin/layout.tsx`
 * (route sœur, sa propre garde SSO/RBAC inchangée) — un middleware ne
 * constate que la présence du cookie, jamais sa validité, et son `matcher`
 * casse facilement les rewrites `/api/*`. Posé sur ce groupe et non sur
 * `app/layout.tsx` : `/acces`, `/benevoles` **et `/admin`** restent des
 * routes sœurs, jamais soumises à cette garde — `admin` en est sorti après
 * coup (revue finale de #509) pour ne pas fermer le seul chemin navigateur
 * permettant de poser le tout premier mot de passe (voir la spec de design).
 *
 * Conséquence assumée : toute page de ce groupe devient dynamique — c'est
 * l'effet recherché, au même titre que pour `/admin` avant elle.
 */
export default function ProtegeLayout({ children }: { children: ReactNode }) {
  // La frontière vit ici : un `loading.tsx` ne couvre pas le layout de son propre segment (#1915).
  return (
    <Suspense fallback={<PendingShell />}>
      <SiteAccessGuard>{children}</SiteAccessGuard>
    </Suspense>
  );
}

function PendingShell() {
  return (
    <>
      {/* Place de la ligne « Guide » de `SiteAccessGuard` : le contenu ne descend pas à l'arrivée. */}
      <div className="pt-4 print:hidden" aria-hidden data-testid="guide-row">
        <div className="h-5 max-md:h-11" />
      </div>
      <PageShell>
        <div className="space-y-6" role="status">
          <span className="sr-only">Chargement</span>
          <Skeleton className="h-10 w-48" />
          <Skeleton className="h-12 w-full rounded-lg" />
          <Skeleton className="h-96 w-full rounded-lg" />
        </div>
      </PageShell>
    </>
  );
}
