"use client";
import dynamic from "next/dynamic";
import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { SeasonSelector, SeasonTags } from "@/components/dashboard/SeasonSelector";
import { PageHeader } from "@/components/layout/PageHeader";
import { PageShell } from "@/components/layout/PageShell";
import { ScopeToggle } from "@/components/layout/ScopeToggle";
import { Skeleton } from "@/components/ui/skeleton";
import { Alert, Button } from "@/components/tcn";
import { messageDeRefus } from "@/lib/api/refus";
import { apiClient } from "@/lib/api/client";
import { queryKeys } from "@/lib/queries/keys";
import { scopeFromParam } from "@/lib/scope";
import { selectedSeasonsOrCurrent } from "@/lib/utils/season";
import { CLUB_NAME_SHORT } from "@/lib/club";
import { COULEURS_CARTE } from "@/components/map/carte";

// Même taille que le conteneur réel de MapView.tsx (`h-[320px] sm:h-[480px]`) :
// sans quoi le remplacement par la vraie carte décale tout ce qui suit.
function AttenteCarte() {
  return <Skeleton className="h-[320px] w-full rounded-md sm:h-[480px]" />;
}

const MapView = dynamic(() => import("@/components/map/MapView").then((m) => m.MapView), {
  ssr: false,
  loading: AttenteCarte,
});

/**
 * Une entrée de légende. Le rond reprend les **mêmes** constantes que les cercles
 * de la carte, et son trait pointillé reprend le repère non coloré : la légende
 * portait sa propre copie des littéraux, dont un (`#b0aaa0`) que `MapView`
 * n'utilisait déjà plus pour le trait (#299).
 */
function Teinte({ role, children }: { role: keyof typeof COULEURS_CARTE; children: React.ReactNode }) {
  const teinte = COULEURS_CARTE[role];
  return (
    <span className="inline-flex items-center gap-1.5">
      <span
        aria-hidden="true"
        className="inline-block size-3 rounded-full"
        style={{
          background: teinte.remplissage,
          border: `${teinte.epaisseur}px ${teinte.pointilles ? "dashed" : "solid"} ${teinte.trait}`,
        }}
      />
      {children}
    </span>
  );
}

/**
 * Portée et saisons vivent dans l'URL : seuls ces composants lisent
 * `useSearchParams`, donc seuls ils ont besoin d'une frontière `Suspense`, et le
 * titre s'affiche sans les attendre (#476).
 */
function CarteMap() {
  const sp = useSearchParams();
  const scope = scopeFromParam(sp.get("scope"));
  return <MapView scope={scope} seasons={selectedSeasonsOrCurrent(sp.get("seasons"))} />;
}

/** La liste des saisons suit la portée, comme sur les autres écrans publics. */
function Saisons({ etiquettes = false }: { etiquettes?: boolean }) {
  const sp = useSearchParams();
  const scope = scopeFromParam(sp.get("scope"));
  const seasons = selectedSeasonsOrCurrent(sp.get("seasons"));
  // Lecture seule de la requête de la carte : en panne, elle porte déjà le message et relance les deux.
  // `queryFn` identique à celui de `MapView` : la requête partagée prend le dernier posé pour ses reprises.
  const { isError: mapFailed } = useQuery({
    queryKey: queryKeys.eventsGeo(scope, seasons),
    queryFn: () => apiClient.getEventsGeo({ scope, seasons }),
    enabled: false,
  });
  const { data, error, isPending, refetch } = useQuery({
    queryKey: queryKeys.seasons(scope),
    queryFn: () => apiClient.listSeasons({ scope }),
  });
  if (etiquettes) {
    // Sous l'en-tête et non dans sa barre d'outils, trop étroite pour le message.
    if (error && !data && !mapFailed) {
      const { title, description, action } = messageDeRefus(error, {
        sujet: "filtres de saison",
        action: "consulter la carte",
      });
      return (
        <Alert
          status="error"
          title={title}
          action={
            action ?? (
              <Button variant="secondary" size="sm" onClick={() => void refetch()}>
                Réessayer
              </Button>
            )
          }
        >
          {description}
        </Alert>
      );
    }
    return <SeasonTags seasons={data ?? []} className="justify-start sm:justify-end" />;
  }
  if (isPending) return <Skeleton className="h-9 w-40 rounded-lg" />;
  if (error && !data) return null;
  return <SeasonSelector seasons={data ?? []} />;
}

export default function CartePage() {
  return (
    <PageShell>
      <div className="space-y-6">
        <div className="space-y-3">
          <PageHeader
            eyebrow="Géographie des épreuves"
            title="Carte des épreuves"
            description="Localisation des épreuves importées. La taille des cercles reflète le nombre de participants."
            actions={
              <Suspense fallback={<Skeleton className="h-9 w-40 rounded-lg" />}>
                <ScopeToggle />
                <Saisons />
              </Suspense>
            }
          />
          <Suspense>
            <Saisons etiquettes />
          </Suspense>
        </div>
        <Suspense fallback={<AttenteCarte />}>
          <CarteMap />
        </Suspense>
        <div className="flex flex-wrap items-center gap-4 text-xs text-[var(--tcn-text-body)]">
          <Teinte role="avecTcn">Épreuve avec des membres {CLUB_NAME_SHORT} (trait plein)</Teinte>
          <Teinte role="sansTcn">Épreuve sans membre {CLUB_NAME_SHORT} (trait pointillé)</Teinte>
        </div>
      </div>
    </PageShell>
  );
}
