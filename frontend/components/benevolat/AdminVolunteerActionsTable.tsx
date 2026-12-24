"use client";
import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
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
import { useDangerConfirm } from "@/components/admin/DangerConfirm";
import {
  useAcceptVolunteerAction,
  useDeleteVolunteerAction,
  usePendingVolunteerActions,
  useRejectVolunteerAction,
} from "@/lib/queries/admin/volunteer-actions";
import { useEstCompact } from "@/hooks/useEstCompact";
import { queryKeys } from "@/lib/queries/keys";
import { messageDeRefus } from "@/lib/api/refus";
import { formatDate } from "@/lib/utils/date";
import { seasonLabel } from "@/lib/utils/season";
import type { AdminVolunteerActionOut } from "@/lib/types";
import { AdminVolunteerActionDetailDialog } from "./AdminVolunteerActionDetailDialog";

const REPLI = "—";

const REFUS = {
  sujet: "crédits d'athlète en attente",
  action: "traiter les déclarations de crédit d'athlète",
};

/**
 * Écran de validation admin des déclarations de crédit d'athlète (#779,
 * jamais construit avant #817) — file d'attente, accepter, refuser. Aucune
 * bascule consultation/gestion : le pouvoir qui ouvre cet écran
 * (`athletes:volunteer_validate`) est déjà celui qui agit, contrairement au
 * patron de l'ancien `AdminVolunteerDeclarationTable.tsx` (#751, retiré par
 * #816). Refuser se confirme comme supprimer (#818) : le serveur n'accepte
 * plus une déclaration refusée (#779), un refus ne se rattrape pas.
 *
 * Sous `lg`, une carte par déclaration : le tableau y cachait ses boutons hors
 * de l'écran. Un seul des deux arbres est monté (`useEstCompact`).
 */
export function AdminVolunteerActionsTable() {
  const qc = useQueryClient();
  const { data, isPending, error } = usePendingVolunteerActions();
  const accepter = useAcceptVolunteerAction();
  const refuser = useRejectVolunteerAction();
  const supprimer = useDeleteVolunteerAction();
  const confirmerLeDanger = useDangerConfirm();
  const compact = useEstCompact();
  const [detail, setDetail] = useState<AdminVolunteerActionOut | null>(null);

  if (isPending) return <Skeleton data-testid="admin-volunteer-actions-skeleton" className="h-40 w-full" />;
  if (error) return <EmptyState {...messageDeRefus(error, REFUS)} />;
  if (!data || data.length === 0) {
    return (
      <EmptyState
        title="Aucune déclaration en attente"
        description="Les déclarations soumises par un membre depuis la page publique de bénévolat apparaîtront ici."
      />
    );
  }

  async function onAccept(id: number) {
    try {
      await accepter.mutateAsync(id);
      setDetail(null);
      toast.success("Déclaration acceptée.");
    } catch (e) {
      toast.error((e as Error).message);
    }
  }

  async function onReject(id: number) {
    const action = data?.find((item) => item.id === id) ?? detail;
    if (
      !action ||
      !(await confirmerLeDanger({
        titre: `Refuser la déclaration de ${action.athlete_prenom} ${action.athlete_nom}\u00a0?`,
        description:
          "Le refus est définitif : l'athlète devra envoyer une nouvelle déclaration.",
        libelleAction: "Refuser la déclaration",
      }))
    ) {
      return;
    }
    try {
      await refuser.mutateAsync(id);
      setDetail(null);
      toast.success("Déclaration refusée.");
    } catch (e) {
      toast.error((e as Error).message);
    }
  }

  async function onDelete(action: AdminVolunteerActionOut) {
    if (
      !(await confirmerLeDanger({
        titre: `Supprimer la déclaration de ${action.athlete_prenom} ${action.athlete_nom} ?`,
        description: "La déclaration disparaît définitivement.",
      }))
    ) {
      return;
    }
    try {
      await supprimer.mutateAsync(action.id, {
        onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.pendingVolunteerActions() }),
      });
      toast.success("Déclaration supprimée.");
    } catch (e) {
      toast.error((e as Error).message);
    }
  }

  const gestes = (action: AdminVolunteerActionOut) => (
    <div className="flex flex-wrap gap-2">
      <Button
        size="sm"
        className="tcn-cible-tactile"
        variant="outline"
        onClick={() => setDetail(action)}
        aria-label={
          action.title
            ? `Voir la déclaration « ${action.title} » de ${action.athlete_prenom} ${action.athlete_nom}`
            : `Voir la déclaration de ${action.athlete_prenom} ${action.athlete_nom}`
        }
      >
        Voir
      </Button>
      <Button
        size="sm"
        className="tcn-cible-tactile"
        variant="outline"
        onClick={() => onAccept(action.id)}
        disabled={accepter.isPending || refuser.isPending || supprimer.isPending}
        aria-label={`Accepter — ${action.athlete_prenom} ${action.athlete_nom}`}
      >
        Accepter
      </Button>
      <Button
        size="sm"
        className="tcn-cible-tactile"
        variant="outline"
        onClick={() => onReject(action.id)}
        disabled={accepter.isPending || refuser.isPending || supprimer.isPending}
        aria-label={`Refuser — ${action.athlete_prenom} ${action.athlete_nom}`}
      >
        Refuser
      </Button>
      <Button
        size="sm"
        className="tcn-cible-tactile"
        variant="destructive"
        onClick={() => onDelete(action)}
        disabled={accepter.isPending || refuser.isPending || supprimer.isPending}
        aria-label={`Supprimer — ${action.athlete_prenom} ${action.athlete_nom}`}
      >
        Supprimer
      </Button>
    </div>
  );

  const detailOuvert = (
    <AdminVolunteerActionDetailDialog
      action={detail}
      onOpenChange={(ouvert) => !ouvert && setDetail(null)}
      onAccept={onAccept}
      onReject={onReject}
      disabled={accepter.isPending || refuser.isPending || supprimer.isPending}
    />
  );

  if (compact) {
    return (
      <>
        <ul className="space-y-3">
          {data.map((action) => (
            <li key={action.id}>
              <Card className="gap-2 p-4">
                <div className="font-medium">
                  {action.athlete_prenom} {action.athlete_nom}
                </div>
                <div className="text-[var(--tcn-text-faint)] text-xs">
                  Déclarée le {formatDate(action.created_at)} · {seasonLabel(action.season)}
                </div>
                {action.title && <div className="break-words">{action.title}</div>}
                {action.description && (
                  <p className="line-clamp-3 break-words text-[var(--tcn-text-faint)]">{action.description}</p>
                )}
                {gestes(action)}
              </Card>
            </li>
          ))}
        </ul>
        {detailOuvert}
      </>
    );
  }

  return (
    <Card className="p-0">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Athlète</TableHead>
            <TableHead>Titre</TableHead>
            <TableHead>Description</TableHead>
            <TableHead>Déclarée le</TableHead>
            <TableHead>Saison</TableHead>
            <TableHead></TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {data.map((action) => (
            <TableRow key={action.id}>
              <TableCell className="whitespace-normal">
                {action.athlete_prenom} {action.athlete_nom}
              </TableCell>
              {/* Deux lignes au plus : à une seule, ces colonnes poussaient les boutons hors du tableau. */}
              <TableCell className="whitespace-normal">
                <div className="line-clamp-2 min-w-20 max-w-xs [overflow-wrap:anywhere]">{action.title ?? REPLI}</div>
              </TableCell>
              <TableCell className="whitespace-normal">
                <div className="line-clamp-2 min-w-20 max-w-md [overflow-wrap:anywhere]">{action.description ?? REPLI}</div>
              </TableCell>
              <TableCell>{formatDate(action.created_at)}</TableCell>
              <TableCell className="whitespace-nowrap">{seasonLabel(action.season)}</TableCell>
              <TableCell>
                {gestes(action)}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {detailOuvert}
    </Card>
  );
}
