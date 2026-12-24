"use client";
import { useEffect, useRef, useState, type RefObject } from "react";
import Link from "next/link";
import { toast } from "sonner";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/ui/empty-state";
import { useDangerConfirm } from "@/components/admin/DangerConfirm";
import { QUEUE_FOCUS, queueFinalFocus, useQueueFocus } from "@/components/admin/queue-cards";
import { MergeAthletesDialog, nomDe } from "@/components/admin/MergeAthletesDialog";
import { ReasonHelp, RecordGestures, ResultGestures } from "@/components/admin/IdentityCaseGestures";
import {
  useConfirmIdentityClub,
  useDismissIdentityCase,
  useIdentityReview,
  useIgnoreIdentityPair,
} from "@/lib/queries/admin/data";
import { useSession } from "@/lib/queries/auth";
import { messageDeRefus } from "@/lib/api/refus";
import { formatDate } from "@/lib/utils/date";
import { motCompte } from "@/lib/utils/format";
import type { IdentityReviewAthlete, IdentityReviewCandidate, IdentityReviewClub } from "@/lib/types";

const REFUS = { sujet: "cas d'identité", action: "consulter les cas d'identité des athlètes" };

function LigneFiche({ fiche }: { fiche: IdentityReviewAthlete }) {
  const details = [
    fiche.club ?? "Sans club",
    fiche.gender === "F" ? "Femme" : fiche.gender === "M" ? "Homme" : null,
    fiche.categories.length > 0 ? fiche.categories.join(", ") : null,
    motCompte(fiche.participations, "résultat"),
    fiche.homonym_rank > 0 ? `homonyme n° ${fiche.homonym_rank}` : null,
  ].filter(Boolean);
  return (
    <div className="text-sm">
      <Link href={`/athletes/${fiche.id}`} className="font-medium underline underline-offset-2 max-sm:py-1">
        {nomDe(fiche)}
      </Link>
      <span className="text-[var(--tcn-text-faint)]"> · {details.join(" · ")}</span>
    </div>
  );
}

function Conflits({ candidate }: { candidate: IdentityReviewCandidate }) {
  if (candidate.conflicts.length === 0) return null;
  const noms = new Map(candidate.athletes.map((fiche) => [fiche.id, nomDe(fiche)]));
  const total = candidate.conflicts.length;
  return (
    <div className="space-y-2">
      <p className="text-sm font-medium">
        {motCompte(total, "épreuve")} en conflit
      </p>
      {candidate.conflicts.map((conflit) => (
        <div key={conflit.course_id} className="text-sm">
          <p className="font-medium">
            {conflit.course_name}
            {conflit.event_date ? ` · ${formatDate(conflit.event_date)}` : ""}
          </p>
          <ul className="text-[var(--tcn-text-faint)] text-xs">
            {conflit.entries.map((ligne) => (
              <li key={ligne.participation_id} className="space-y-1">
                {ligne.bib ? `Dossard ${ligne.bib}` : "Sans dossard"}
                {ligne.category ? ` · ${ligne.category}` : ""}
                {ligne.total_time ? ` · ${ligne.total_time}` : ""}
                {candidate.athletes.length > 1 ? ` · ${noms.get(ligne.athlete_id)}` : ""}
                <ResultGestures candidate={candidate} conflict={conflit} entry={ligne} />
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}

function ClubsAVerifier({ candidate, onDecided }: { candidate: IdentityReviewCandidate; onDecided: () => void }) {
  const confirmerClub = useConfirmIdentityClub();
  const confirmer = useDangerConfirm();
  const [fiche] = candidate.athletes;
  if (candidate.clubs.length === 0) return null;

  /** Geste neutre (#499) : aucun résultat ne bouge, le club ne sera plus signalé. */
  async function confirmerLeClub(club: IdentityReviewClub) {
    if (
      !(await confirmer({
        titre: `Confirmer « ${club.club} » pour ${nomDe(fiche)} ?`,
        description:
          "Ce club est bien celui de cette personne : il ne sera plus signalé, et ses prochains résultats sous ce club resteront sur cette fiche.",
        libelleAction: "Confirmer",
        actionNeutre: true,
      }))
    ) {
      return;
    }
    try {
      await confirmerClub.mutateAsync({ athleteId: fiche.id, clubKey: club.club_key });
      toast.success(`Club « ${club.club} » confirmé pour ${nomDe(fiche)} : il ne sera plus signalé.`);
    } catch (erreur) {
      toast.error((erreur as Error).message);
    } finally {
      onDecided();
    }
  }

  return (
    <div className="space-y-2">
      <p className="text-sm font-medium">Clubs à vérifier</p>
      <ul className="space-y-2">
        {candidate.clubs.map((club) => (
          <li key={club.club_key} className="flex flex-wrap items-center justify-between gap-2 text-sm">
            <span>
              {club.club} · {motCompte(club.results, "résultat")}
            </span>
            <Button
              size="sm"
              variant="outline"
              className="min-h-11"
              onClick={() => confirmerLeClub(club)}
              disabled={confirmerClub.isPending}
              aria-label={`Confirmer ${club.club} pour ${nomDe(fiche)}`}
            >
              Confirmer ce club
            </Button>
          </li>
        ))}
      </ul>
    </div>
  );
}

function CarteCas({
  candidate,
  peutFusionner,
  file,
  onDecided,
}: {
  candidate: IdentityReviewCandidate;
  peutFusionner: boolean;
  file: RefObject<HTMLDivElement | null>;
  onDecided: () => void;
}) {
  const [fusionOuverte, setFusionOuverte] = useState(false);
  const fusionnee = useRef(false);
  const ecarter = useIgnoreIdentityPair();
  const ecarterLeCas = useDismissIdentityCase();
  const confirmer = useDangerConfirm();
  const [ficheA, ficheB] = candidate.athletes;
  const paire = ficheB !== undefined;
  const noms = candidate.athletes.map(nomDe).join(" et ");
  // Un faux positif à une fiche (relais et individuel sur une même épreuve) n'a
  // pas de seconde fiche : il s'écarte seul (#1252). `multi_club` se règle par
  // la confirmation du club.
  const casEcartable = candidate.reason === "same_course_bibs";

  /** Geste neutre (#499) : les deux résultats restent, le cas sort de la liste. */
  async function ecarterCeCas() {
    if (
      !(await confirmer({
        titre: "Écarter ce cas ?",
        description:
          "Ces dossards sont légitimes : le cas sort de cette liste, et n'y revient que si une autre épreuve entre en conflit. Aucun résultat n'est modifié.",
        libelleAction: "Écarter",
        actionNeutre: true,
      }))
    ) {
      return;
    }
    try {
      await ecarterLeCas.mutateAsync(ficheA.id);
      toast.success(`Cas de ${noms} écarté : il ne reviendra que si ses épreuves en conflit changent.`);
    } catch (erreur) {
      toast.error((erreur as Error).message);
    } finally {
      onDecided();
    }
  }

  /** Geste neutre (#499) : rien n'est détruit, une suggestion sort de la liste. */
  async function ecarterLaPaire() {
    if (!ficheB) return;
    if (
      !(await confirmer({
        titre: "Écarter cette paire ?",
        description:
          "Vous jugez ces deux fiches distinctes : la paire ne reviendra plus dans cette liste. Aucune donnée n'est modifiée.",
        libelleAction: "Écarter",
        actionNeutre: true,
      }))
    ) {
      return;
    }
    try {
      await ecarter.mutateAsync({ athleteIdA: ficheA.id, athleteIdB: ficheB.id });
      toast.success(`Paire ${noms} écartée : elle ne reviendra plus dans cette liste.`);
    } catch (erreur) {
      toast.error((erreur as Error).message);
    } finally {
      onDecided();
    }
  }

  return (
    <article aria-labelledby={`cas-${candidate.reason}-${ficheA.id}-${ficheB?.id ?? ""}`}>
      <Card>
        <CardContent className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="space-y-1">
              <h2 id={`cas-${candidate.reason}-${ficheA.id}-${ficheB?.id ?? ""}`} className="text-base font-semibold">
                {noms}
              </h2>
              <Badge variant="secondary">{candidate.reason_label}</Badge>
            </div>
            {paire && (
              <div className="flex gap-2">
                <Button
                  size="sm"
                  variant="outline"
                  className="min-h-11"
                  onClick={ecarterLaPaire}
                  disabled={ecarter.isPending}
                  aria-label={`Écarter la paire ${noms}`}
                >
                  {ecarter.isPending ? "Mise à l'écart…" : "Écarter"}
                </Button>
                {peutFusionner && (
                  <Button
                    size="sm"
                    variant="destructive"
                    className="min-h-11"
                    onClick={() => setFusionOuverte(true)}
                    aria-label={`Fusionner ${noms}`}
                  >
                    Fusionner
                  </Button>
                )}
              </div>
            )}
            {casEcartable && (
              <Button
                size="sm"
                variant="outline"
                className="min-h-11"
                onClick={ecarterCeCas}
                disabled={ecarterLeCas.isPending}
                aria-label={`Écarter le cas de ${noms}`}
              >
                {ecarterLeCas.isPending ? "Mise à l'écart…" : "Écarter"}
              </Button>
            )}
          </div>
          <div className="space-y-1 max-sm:space-y-2">
            {candidate.athletes.map((fiche) => (
              <LigneFiche key={fiche.id} fiche={fiche} />
            ))}
          </div>
          <ReasonHelp candidate={candidate} />
          <RecordGestures candidate={candidate} />
          <Conflits candidate={candidate} />
          <ClubsAVerifier candidate={candidate} onDecided={onDecided} />
        </CardContent>
      </Card>

      {fusionOuverte && ficheB && (
        <MergeAthletesDialog
          athleteA={ficheA}
          athleteB={ficheB}
          open
          onOpenChange={setFusionOuverte}
          onMerged={() => {
            fusionnee.current = true;
          }}
          // Après une fusion, la carte et son bouton disparaissent : le focus va à la liste.
          finalFocus={() => queueFinalFocus(fusionnee.current ? file.current : null)}
        />
      )}
    </article>
  );
}

/**
 * Les cas d'identité qu'un admin tranche (#908, #967) : deux dossards sur une
 * même fiche, homonymes du club, paires inversées ou concaténées que la reprise
 * ne fusionne pas, fiches recréées sur une graphie fusionnée, fiches de membre
 * à plusieurs clubs (séparation depuis la fiche, ou confirmation du club).
 *
 * Lecture et écart derrière `athletes:write`. La fusion demande en plus
 * `athletes:read` (l'aperçu montre des fiches gardées) : sans lui, le bouton
 * n'est pas offert plutôt que de finir en 403 (gardes d'écriture,
 * `frontend/AGENTS.md`). Un cas à une seule fiche se règle par séparation,
 * rattachement ou suppression, depuis la carte (#1241, `IdentityCaseGestures`),
 * chaque geste sous ses propres pouvoirs ; un faux positif `same_course_bibs`
 * s'écarte aussi (#1252).
 */
export function AthleteIdentityReviewTable() {
  const [file, refocus] = useQueueFocus();
  return (
    <div ref={file} tabIndex={-1} role="group" aria-label="Cas d'identité" className={QUEUE_FOCUS}>
      <IdentityCases file={file} onDecided={refocus} />
    </div>
  );
}

function IdentityCases({ file, onDecided }: { file: RefObject<HTMLDivElement | null>; onDecided: () => void }) {
  const { data, isPending, error } = useIdentityReview();
  const session = useSession();
  const pouvoirs = session.data?.permissions ?? [];
  const peutFusionner = pouvoirs.includes("athletes:write") && pouvoirs.includes("athletes:read");

  // « Corriger », « Séparer », rattacher et supprimer referment leur fenêtre sur un
  // bouton que la relecture de la liste retire ensuite : le focus perdu y revient là.
  const previous = useRef(data);
  useEffect(() => {
    if (previous.current && previous.current !== data && document.activeElement === document.body) onDecided();
    previous.current = data;
  }, [data, onDecided]);

  if (isPending) return <Skeleton className="h-40 w-full" />;
  if (error) return <EmptyState {...messageDeRefus(error, REFUS)} />;
  if (!data || data.candidates.length === 0) {
    return (
      <EmptyState
        title="Aucun cas d'identité à trancher"
        description="Aucune fiche ne porte deux dossards d'une même épreuve, et aucune paire de fiches ne semble désigner la même personne."
      />
    );
  }

  return (
    <div className="space-y-3">
      {data.candidates.map((candidate) => (
        <CarteCas
          key={`${candidate.reason}-${candidate.athletes.map((fiche) => fiche.id).join("-")}`}
          candidate={candidate}
          peutFusionner={peutFusionner}
          file={file}
          onDecided={onDecided}
        />
      ))}
    </div>
  );
}
