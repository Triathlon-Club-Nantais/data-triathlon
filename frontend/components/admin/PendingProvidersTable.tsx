"use client";
import { toast } from "sonner";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/ui/empty-state";
import { usePendingProviders, useMarkProviderHandled } from "@/lib/queries/admin/providers";
import { useSession } from "@/lib/queries/auth";
import { QUEUE_CARDS_BELOW_44REM, QUEUE_FOCUS, useQueueFocus } from "@/components/admin/queue-cards";
import { messageDeRefus } from "@/lib/api/refus";
import { formatDate } from "@/lib/utils/date";
import type { PendingProvider } from "@/lib/types";

/**
 * Ce que dit un refus ici (#115) : le composant ne lisait que `isLoading` et
 * `data`, et affichait « Aucun fournisseur signalé » sur un 403 — **un écran qui
 * ment**. Le signalement est public, la liste ne l'est pas ; sans distinction,
 * un modérateur mal composé conclut qu'il n'y a rien à traiter.
 */
const REFUS = { sujet: "signalements", action: "consulter les chronométreurs signalés" };

export function PendingProvidersTable() {
  const [file, refocus] = useQueueFocus();
  return (
    <div ref={file} tabIndex={-1} role="group" aria-label="Fournisseurs signalés" className={QUEUE_FOCUS}>
      <PendingProviders onDecided={refocus} />
    </div>
  );
}

function PendingProviders({ onDecided }: { onDecided: () => void }) {
  const { data, isPending, error } = usePendingProviders();
  const mark = useMarkProviderHandled();
  const session = useSession();
  // `pending_providers:read` a ouvert cette liste ; le `DELETE` qui retire un
  // signalement exige `pending_providers:handle`, attribuable séparément. Un
  // bouton offert sans ce pouvoir ne rend que des 403. Patron de
  // `CoursesAdminTable`.
  const peutTraiter =
    session.data?.permissions.includes("pending_providers:handle") ?? false;

  if (isPending) return <Skeleton className="h-40 w-full" />;
  if (error) return <EmptyState {...messageDeRefus(error, REFUS)} />;
  if (!data || data.length === 0) {
    return (
      <EmptyState
        title="Aucun fournisseur signalé"
        description="Tout fournisseur de chronométrage non reconnu lors d'un import apparaîtra ici."
      />
    );
  }

  async function handle(signalement: PendingProvider) {
    try {
      await mark.mutateAsync(signalement.id);
      toast.success(`Signalement n° ${signalement.id} (${signalement.provider_hint}) marqué comme traité.`);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      // Le bouton, désactivé pendant la requête, a déjà perdu le focus.
      onDecided();
    }
  }

  return (
    <div className="space-y-4">
      {/* Sans elle, l'écran privé de son unique geste ne se distingue pas d'un
          écran cassé. Même formulation que `RolePermissionsEditor`, même libellé
          de pouvoir que l'inventaire de `core/permissions.py`. */}
      {!peutTraiter && (
        <p className="text-sm text-[var(--tcn-text-faint)]">
          Cet écran est en consultation : marquer un signalement comme traité demande le
          pouvoir « Instruire les signalements ».
        </p>
      )}
      <Card className="@container p-0">
        <Table role="table" className={QUEUE_CARDS_BELOW_44REM}>
          <TableHeader role="rowgroup">
            <TableRow role="row">
              <TableHead role="columnheader">URL</TableHead>
              <TableHead role="columnheader">Indice</TableHead>
              <TableHead role="columnheader">Signalé le</TableHead>
              {peutTraiter && (
                <TableHead role="columnheader">
                  <span className="sr-only">Actions</span>
                </TableHead>
              )}
            </TableRow>
          </TableHeader>
          <TableBody role="rowgroup">
            {data.map((p) => (
              <TableRow role="row" key={p.id}>
                <TableCell role="cell" className="whitespace-normal wrap-anywhere @min-[44rem]:min-w-44">
                  <span className="tabular-nums text-xs text-muted-foreground">n° {p.id}</span>{" "}
                  <a href={p.url} target="_blank" rel="noopener noreferrer" className="hover:underline">
                    {p.url}
                  </a>
                </TableCell>
                <TableCell role="cell" className="whitespace-normal">{p.provider_hint}</TableCell>
                <TableCell role="cell">
                  <span className="@min-[44rem]:hidden">Signalé le </span>
                  {formatDate(p.reported_at)}
                </TableCell>
                {peutTraiter && (
                  <TableCell role="cell">
                    <Button size="sm" variant="outline" onClick={() => handle(p)} disabled={mark.isPending}>
                      Marquer comme traité
                    </Button>
                  </TableCell>
                )}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Card>
    </div>
  );
}
