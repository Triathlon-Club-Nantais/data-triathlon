"use client";
import Link from "next/link";
import { toast } from "sonner";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/ui/empty-state";
import { ClaimKind } from "@/components/admin/ClaimKind";
import { useDangerConfirm } from "@/components/admin/DangerConfirm";
import { nomComplet } from "@/components/layout/AthletePicker";
import { useDecideResultClaim, useResultClaims } from "@/lib/queries/admin/claims";
import { QUEUE_CARDS_BELOW_44REM, QUEUE_FOCUS, useQueueFocus } from "@/components/admin/queue-cards";
import { messageDeRefus } from "@/lib/api/refus";
import { formatDate } from "@/lib/utils/date";
import type { ResultClaimReview } from "@/lib/types";

const REFUS = { sujet: "réclamations de résultat", action: "valider les rattachements de fiche" };

/**
 * Réclamations d'un seul résultat (#1637), section distincte des demandes de
 * fiche entière dans la file commune. Déplacer passe par la réattribution du
 * back-office : résultat figé contre l'import, fiche d'origine purgée si vidée.
 *
 * Relais (#1739) : la fiche du membre s'ajoute en un clic, à côté du porteur,
 * en dernier d'une composition existante, ou à la place d'une étiquette
 * d'équipe (porteur sans prénom), avec confirmation si celle-ci est supprimée.
 */
export function ResultClaimsTable() {
  const [file, refocus] = useQueueFocus();
  return (
    <div ref={file} tabIndex={-1} role="group" aria-label="Résultats réclamés" className={QUEUE_FOCUS}>
      <ResultClaims onDecided={refocus} />
    </div>
  );
}

function ResultClaims({ onDecided }: { onDecided: () => void }) {
  const { data, isPending, error } = useResultClaims();
  const decider = useDecideResultClaim();
  const confirmer = useDangerConfirm();

  if (isPending) return <Skeleton className="h-32 w-full" />;
  if (error) return <EmptyState {...messageDeRefus(error, REFUS)} />;
  if (data.length === 0) {
    return (
      <EmptyState
        title="Aucun résultat réclamé"
        description="Un adhérent rattaché qui choisit « Ce résultat est à moi » sur un résultat apparaîtra ici."
      />
    );
  }

  async function decide(reclamation: ResultClaimReview, decision: "approve" | "reject") {
    const qui = reclamation.user.display_name || reclamation.user.email;
    try {
      await decider.mutateAsync({ id: reclamation.id, decision });
      const valide = dejaDansLEquipe(reclamation)
        ? `Réclamation de ${qui} validée.`
        : reclamation.participation.is_relay
          ? `Fiche de ${qui} ajoutée à l'équipe.`
          : `Résultat déplacé sur la fiche de ${qui}.`;
      toast.success(decision === "approve" ? valide : `Réclamation de ${qui} refusée.`);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      // Le bouton, désactivé pendant la requête, a déjà perdu le focus.
      onDecided();
    }
  }

  async function ajouterALEquipe(reclamation: ResultClaimReview) {
    const confirme = await confirmer({
      titre: `Ajouter à l'équipe la fiche de ${reclamation.user.display_name || reclamation.user.email} ?`,
      description: `La fiche « ${nomComplet(reclamation.current_athlete)} » n'a plus d'autre résultat : elle sera supprimée si rien d'autre ne la retient.`,
      libelleAction: "Ajouter à l'équipe",
    });
    if (confirme) await decide(reclamation, "approve");
  }

  return (
    <Card className="@container p-0">
      <Table role="table" className={QUEUE_CARDS_BELOW_44REM}>
        <TableHeader role="rowgroup">
          <TableRow role="row">
            <TableHead role="columnheader">Sorte</TableHead>
            <TableHead role="columnheader">Compte</TableHead>
            <TableHead role="columnheader">Résultat réclamé</TableHead>
            <TableHead role="columnheader">Déplacement</TableHead>
            <TableHead role="columnheader">
              <span className="sr-only">Actions</span>
            </TableHead>
          </TableRow>
        </TableHeader>
        <TableBody role="rowgroup">
          {data.map((r) => {
            const qui = r.user.display_name || r.user.email;
            const p = r.participation;
            const etiquette = p.is_relay && p.teammates.length === 0 && !r.current_athlete.prenom;
            const ficheSupprimee = r.current_athlete_results === 1 && (!p.is_relay || etiquette);
            return (
              <TableRow role="row" key={r.id}>
                <TableCell role="cell">
                  <ClaimKind kind="result" />
                </TableCell>
                <TableCell role="cell" className="whitespace-normal wrap-anywhere @min-[44rem]:min-w-44">
                  {r.user.display_name && <div className="font-semibold">{r.user.display_name}</div>}
                  <div className="text-sm text-muted-foreground">{r.user.email}</div>
                </TableCell>
                <TableCell role="cell" className="whitespace-normal">
                  <Link href={`/courses/${p.course_id}/participations/${p.id}`} className="underline underline-offset-2">
                    {p.course_name}
                  </Link>
                  <div className="text-sm text-muted-foreground">
                    {[formatDate(p.event_date), p.bib_number && `dossard ${p.bib_number}`, p.total_time, p.club, p.category]
                      .filter(Boolean)
                      .join(" · ")}
                  </div>
                  {p.is_relay && <div className="text-sm">Équipe : {p.team_name || "nom inconnu"}</div>}
                </TableCell>
                <TableCell role="cell" className="whitespace-normal">
                  <ul className="space-y-1 text-sm">
                    {p.teammates.length > 0 ? (
                      <li>
                        Équipiers actuels :
                        <ul aria-label="Équipiers actuels" className="list-disc pl-5">
                          {p.teammates.map((equipier) => (
                            <li key={equipier.id}>{nomComplet(equipier)}</li>
                          ))}
                        </ul>
                      </li>
                    ) : (
                      <li>
                        Fiche actuelle : {nomComplet(r.current_athlete)}
                        {p.is_relay && !etiquette
                          ? " (gardée dans l'équipe)"
                          : ficheSupprimee
                            ? p.is_relay
                              ? " (n'aura plus aucun résultat, supprimée si rien d'autre ne la retient)"
                              : " (vidée par le déplacement, supprimée si rien d'autre ne la retient)"
                            : ` (${r.current_athlete_results} résultats)`}
                      </li>
                    )}
                    <li>
                      {p.is_relay ? "À ajouter" : "Vers"} :{" "}
                      {r.claimant_athlete ? nomComplet(r.claimant_athlete) : "fiche détachée entre temps"}
                    </li>
                    <li>
                      {r.licensee
                        ? `Licencié ${r.licensee.season} : ${nomComplet(r.licensee)}`
                        : "Aucun licencié de la saison"}
                    </li>
                  </ul>
                </TableCell>
                <TableCell role="cell">
                  <div className="flex flex-wrap gap-2">
                    {dejaDansLEquipe(r) ? (
                      <Button
                        size="sm"
                        onClick={() => decide(r, "approve")}
                        disabled={decider.isPending}
                        aria-label={`Valider la réclamation de ${qui}`}
                      >
                        Valider
                      </Button>
                    ) : (
                      <Button
                        size="sm"
                        onClick={() => (etiquette && ficheSupprimee ? ajouterALEquipe(r) : decide(r, "approve"))}
                        disabled={decider.isPending || r.claimant_athlete === null}
                        aria-label={
                          p.is_relay ? `Ajouter à l'équipe la fiche de ${qui}` : `Déplacer le résultat réclamé par ${qui}`
                        }
                      >
                        {p.is_relay ? "Ajouter à l'équipe" : "Déplacer le résultat"}
                      </Button>
                    )}
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => decide(r, "reject")}
                      disabled={decider.isPending}
                      aria-label={`Refuser la réclamation de ${qui}`}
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

/** Le membre figure déjà dans l'équipe : il ne reste qu'à clore sa réclamation. */
function dejaDansLEquipe(r: ResultClaimReview): boolean {
  return r.participation.teammates.some((equipier) => equipier.id === r.claimant_athlete?.id);
}
