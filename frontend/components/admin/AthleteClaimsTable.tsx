"use client";
import Link from "next/link";
import { toast } from "sonner";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/ui/empty-state";
import { ClaimKind } from "@/components/admin/ClaimKind";
import { nomComplet } from "@/components/layout/AthletePicker";
import { useAthleteClaims, useDecideAthleteClaim } from "@/lib/queries/admin/claims";
import { QUEUE_CARDS_BELOW_52REM, QUEUE_FOCUS, useQueueFocus } from "@/components/admin/queue-cards";
import { messageDeRefus } from "@/lib/api/refus";
import { formatDate } from "@/lib/utils/date";
import { motCompte, plural } from "@/lib/utils/format";
import type { AthleteClaimReview } from "@/lib/types";

const REFUS = { sujet: "demandes de rattachement", action: "valider les rattachements de fiche" };

/**
 * File des demandes de rattachement (#1325). Aucune n'est validée d'office :
 * la liste d'adhérents ne porte que des adresses, elle n'est ici qu'un indice
 * à côté du licencié de la saison et des comptes déjà rattachés.
 */
export function AthleteClaimsTable() {
  const [file, refocus] = useQueueFocus();
  return (
    <div ref={file} tabIndex={-1} role="group" aria-label="Demandes de rattachement" className={QUEUE_FOCUS}>
      <AthleteClaims onDecided={refocus} />
    </div>
  );
}

function AthleteClaims({ onDecided }: { onDecided: () => void }) {
  const { data, isPending, error } = useAthleteClaims();
  const decider = useDecideAthleteClaim();

  if (isPending) return <Skeleton className="h-40 w-full" />;
  if (error) return <EmptyState {...messageDeRefus(error, REFUS)} />;
  if (data.length === 0) {
    return (
      <EmptyState
        title="Aucune demande de rattachement"
        description="Un utilisateur connecté qui choisit « C'est moi » sur une fiche athlète apparaîtra ici."
      />
    );
  }

  async function decide(demande: AthleteClaimReview, decision: "approve" | "reject") {
    const qui = demande.user.display_name || demande.user.email;
    try {
      await decider.mutateAsync({ id: demande.id, createdAt: demande.created_at, decision });
      toast.success(decision === "approve" ? `Fiche de ${nomComplet(demande.athlete)} rattachée à ${qui}.` : `Demande de ${qui} refusée.`);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      // Le bouton, désactivé pendant la requête, a déjà perdu le focus.
      onDecided();
    }
  }

  return (
    <Card className="@container p-0">
      <Table role="table" className={QUEUE_CARDS_BELOW_52REM}>
        <TableHeader role="rowgroup">
          <TableRow role="row">
            <TableHead role="columnheader">Sorte</TableHead>
            <TableHead role="columnheader">Compte</TableHead>
            <TableHead role="columnheader">Fiche demandée</TableHead>
            <TableHead role="columnheader">Indices</TableHead>
            <TableHead role="columnheader">Demandée le</TableHead>
            <TableHead role="columnheader">
              <span className="sr-only">Actions</span>
            </TableHead>
          </TableRow>
        </TableHeader>
        <TableBody role="rowgroup">
          {data.map((demande) => {
            const qui = demande.user.display_name || demande.user.email;
            return (
              <TableRow role="row" key={demande.id}>
                <TableCell role="cell">
                  <ClaimKind kind="record" />
                </TableCell>
                <TableCell role="cell" className="whitespace-normal wrap-anywhere @min-[52rem]:min-w-44">
                  {demande.user.display_name && <div className="font-semibold">{demande.user.display_name}</div>}
                  <div className="text-sm text-muted-foreground">{demande.user.email}</div>
                </TableCell>
                <TableCell role="cell" className="whitespace-normal">
                  <Link href={`/athletes/${demande.athlete.id}`} className="underline underline-offset-2">
                    {nomComplet(demande.athlete)}
                  </Link>
                  {demande.athlete.club && (
                    <div className="text-sm text-muted-foreground">{demande.athlete.club}</div>
                  )}
                </TableCell>
                <TableCell role="cell" className="whitespace-normal">
                  <ul className="space-y-1 text-sm">
                    <li>
                      {demande.licensee
                        ? `Licencié ${demande.licensee.season} : ${nomComplet(demande.licensee)}`
                        : "Aucun licencié de la saison"}
                    </li>
                    <li>
                      {demande.email_on_member_list
                        ? "Adresse sur la liste d'adhérents"
                        : "Adresse absente de la liste d'adhérents"}
                    </li>
                    {demande.linked_accounts > 0 && (
                      <li>
                        {motCompte(demande.linked_accounts, "compte")} déjà{" "}
                        {plural(demande.linked_accounts, "rattaché")}
                      </li>
                    )}
                  </ul>
                </TableCell>
                <TableCell role="cell">
                  <span className="@min-[52rem]:hidden">Demandée le </span>
                  {formatDate(demande.created_at)}
                </TableCell>
                <TableCell role="cell">
                  <div className="flex gap-2">
                    <Button
                      size="sm"
                      onClick={() => decide(demande, "approve")}
                      disabled={decider.isPending}
                      aria-label={`Rattacher la fiche demandée par ${qui}`}
                    >
                      Rattacher la fiche
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => decide(demande, "reject")}
                      disabled={decider.isPending}
                      aria-label={`Refuser la demande de ${qui}`}
                    >
                      Refuser
                    </Button>
                  </div>
                </TableCell>
              </TableRow>
            );
          })}
        </TableBody>
      </Table>
    </Card>
  );
}
