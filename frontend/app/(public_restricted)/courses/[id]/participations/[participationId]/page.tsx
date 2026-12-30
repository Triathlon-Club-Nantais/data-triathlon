import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { apiServer } from "@/lib/api/server";
import { ApiError } from "@/lib/api/client";
import { rendreNullSi404 } from "@/lib/api/null-si-404";
import { idDeRoute } from "@/lib/utils/id-de-route";
import {
  Card,
  ComparisonTable,
  ImprovementMatrix,
  ResultRow,
  UnavailableState,
} from "@/components/tcn";
// Direct import: the barrel feeds the root layout, d3 must stay out of every page's first load (#1432).
import { RankingEvolutionChart } from "@/components/tcn/participation-detail/RankingEvolutionChart";
import { PageShell } from "@/components/layout/PageShell";
import { PageHeader } from "@/components/layout/PageHeader";
import { BackLink } from "@/components/layout/BackLink";
import { nomEquipe } from "@/components/results/EquipeRelais";
import { PreviousEdition } from "@/components/tcn/participation-detail/PreviousEdition";
import { previousEdition } from "@/lib/utils/previous-edition";
import { GapTable } from "@/components/tcn/participation-detail/GapTable";
import { DuelPicker } from "@/components/participations/DuelPicker";
import { canBeCompared, isNameless } from "@/lib/utils/duel";
import type { AthleteDetail, Participation } from "@/lib/types";
import { ResultCardDownload } from "@/components/participations/ResultCardDownload";
import { ResultClaimAction } from "@/components/participations/ResultClaimAction";
import { formatDate } from "@/lib/utils/date";
import { ordinalFr } from "@/lib/utils/format";
import { Histogram, isMarkerInRange } from "@/components/charts/Histogram";
import { CategoryBars } from "@/components/charts/CategoryBars";
import { comparableSeconds } from "@/lib/utils/time";
import { guardPage } from "@/components/site-access/site-access-guard";

export const metadata: Metadata = { title: "Résultat individuel" };

/**
 * Détail d'une participation : la performance de l'athlète confrontée au
 * classement complet de sa course.
 *
 * L'URL porte la course **et** la participation alors que l'API n'a besoin que
 * de la seconde : c'est ce qui rend le lien lisible et partageable depuis les
 * deux points d'entrée (tableau des finishers, fiche athlète). Une
 * participation qui n'appartient pas à la course de l'URL est traitée comme
 * introuvable, sans quoi n'importe quel `courseId` afficherait la même page.
 */
async function ParticipationDetailPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string; participationId: string }>;
  searchParams?: Promise<{ vs?: string | string[] }>;
}) {
  const { id, participationId } = await params;
  const courseId = idDeRoute(id);
  // Deux appels indépendants, en parallèle : la synthèse d'épreuve (US2/US3,
  // #466) ne conditionne jamais le 404 de la participation elle-même, donc
  // toute panne de la synthèse la rend optionnelle au lieu de masquer le
  // résultat (#1026). Hors 404, l'erreur reste journalisée côté serveur.
  const [participation, summary] = await Promise.all([
    apiServer.getParticipation(idDeRoute(participationId)).catch(rendreNullSi404),
    apiServer.getCourseSummary(courseId).catch((erreur: unknown) => {
      if (!(erreur instanceof ApiError && erreur.status === 404)) {
        console.error("Course summary unavailable", erreur);
      }
      return null;
    }),
  ]);

  if (!participation || participation.course.id !== courseId) notFound();

  const athleteId = participation.athlete.id;
  const comparable = canBeCompared(participation) && !isNameless(participation);
  const asked = (await searchParams)?.vs;
  const vs = asked == null ? undefined : String(asked);
  // La fiche publique porte les mêmes lectures filtrées que partout ailleurs ; sa panne
  // ne masque pas le résultat.
  const [athlete, opponent] = await Promise.all([
    readAthlete(athleteId),
    comparable && vs != null ? chosenOpponent(vs, participation) : null,
  ]);
  const edition = athlete && editions(athlete, participation);
  // Sans la fiche, le réglage « masquer la comparaison » est inconnu : rien n'est proposé.
  const duel = comparable && athlete && !athlete.public_page.hidden.includes("comparison");
  // Un seul message, quelle que soit la raison : il ne révèle le réglage de personne.
  const unavailable = vs != null && !opponent ? "La comparaison avec cet athlète n'est pas disponible." : "";
  const returns = <ReturnLinks courseId={id} athleteId={athleteId} />;

  const { stats, course } = participation;
  const eventDate = formatDate(course.event_date);
  const segments = stats?.segments ?? Object.keys(participation.splits ?? {});
  // Dénominateur du classement en catégorie (US3, #466) : `summary.categories`
  // ne porte que les 8 catégories les plus fournies (RES-7, hors périmètre) —
  // une catégorie absente de cette liste n'affiche aucun dénominateur plutôt
  // qu'un chiffre faux.
  const categoryCount = summary?.categories?.find((c) => c.name === participation.category);
  // Sans validation, ni rang ni comparaison : l'API rend `stats: null` (#1281).
  const validation = !participation.is_pending_validation
    ? undefined
    : participation.is_rejected
      ? "rejected"
      : "pending";
  // Repérer le temps déclaré dans la distribution le comparerait aux autres.
  const markerSec = validation ? null : comparableSeconds(participation.total_time);

  return (
    <PageShell>
      {returns}
      <PageHeader
        eyebrow="Détail du résultat"
        title={<Link href={`/courses/${id}`}>{course.name}</Link>}
        description={eventDate || undefined}
        actions={
          <>
            <ResultCardDownload participation={participation} />
            <ResultClaimAction participation={participation} />
          </>
        }
      />

      <div style={{ marginTop: 26 }}>
        <ResultRow
          participation={participation}
          segments={segments}
          steps={stats?.ranking_evolution ?? []}
        />
        {stats ? (
          <>
            <ComparisonTable
              rows={stats.comparison}
              medians={stats.medians}
              segments={stats.segments}
              eventType={course.event_type}
              athlete={participation}
            />
            <RankingEvolutionChart
              steps={stats.ranking_evolution}
              eventType={course.event_type}
            />
            <ImprovementMatrix
              rows={stats.improvement}
              eventType={course.event_type}
            />
          </>
        ) : (
          <UnavailableState isRelay={course.is_relay} validation={validation} />
        )}

        {edition && <PreviousEdition current={edition.current} previous={edition.previous} />}

        {duel && (
          <DuelPicker
            courseId={courseId}
            participationId={participation.id}
            vs={vs}
            selected={opponent?.id}
            outcome={opponent ? `Comparaison avec ${personName(opponent)} affichée.` : unavailable}
          >
            {unavailable && (
              <p style={{ margin: "12px 0 0", fontSize: 13, color: "var(--tcn-text-muted)" }}>{unavailable}</p>
            )}
            {opponent && (
              <GapTable
                mine={participation}
                other={opponent}
                headings={[personName(participation), personName(opponent)]}
                ranks={[rankLabel(participation), rankLabel(opponent)]}
                namesAbove
              />
            )}
          </DuelPicker>
        )}

        {summary?.histogram && (
          <Card padding={28} style={{ marginTop: 18 }}>
            <h2 style={{ fontFamily: "var(--tcn-font-display)", fontSize: 22, fontWeight: 400, color: "var(--tcn-ink)", margin: 0, marginBottom: 4 }}>Distribution des temps des arrivants</h2>
            <div style={{ fontSize: 13, color: "var(--tcn-text-muted)", marginBottom: 18 }}>Nombre d&apos;athlètes par tranche de {summary.histogram.bucket_sec / 60} minutes{isMarkerInRange(markerSec, summary.histogram.bars.length, summary.histogram.start_sec, summary.histogram.bucket_sec) && <>, le temps de l&apos;athlète est repéré</>}</div>
            <Histogram
              bars={summary.histogram.bars}
              max={Math.max(...summary.histogram.bars)}
              startSec={summary.histogram.start_sec}
              bucketSec={summary.histogram.bucket_sec}
              markerSec={markerSec}
              markerLabel={nomEquipe(participation) ?? [participation.athlete.prenom, participation.athlete.nom].filter(Boolean).join(" ")}
            />
          </Card>
        )}

        {summary && summary.categories && summary.categories.length > 0 && (
          <Card padding={28} style={{ marginTop: 18 }}>
            <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", flexWrap: "wrap", gap: 8, marginBottom: 4 }}>
              <h2 style={{ fontFamily: "var(--tcn-font-display)", fontSize: 22, fontWeight: 400, color: "var(--tcn-ink)", margin: 0 }}>Répartition par catégorie</h2>
              {participation.rank_category != null && !validation && categoryCount && (
                <div style={{ fontFamily: "var(--tcn-font-cond)", fontWeight: 700, fontSize: 20, color: "var(--tcn-ink)" }}>
                  {ordinalFr(participation.rank_category)} / {categoryCount.count}
                </div>
              )}
            </div>
            <div style={{ fontSize: 13, color: "var(--tcn-text-muted)", marginBottom: 18 }}>
              Nombre d&apos;athlètes par catégorie, la catégorie de l&apos;athlète est repérée.
            </div>
            <CategoryBars
              categories={summary.categories}
              total={summary.categories_total}
              highlight={participation.category ?? undefined}
            />
          </Card>
        )}
      </div>
    </PageShell>
  );
}

const personName = ({ athlete }: Participation) => [athlete.prenom, athlete.nom].filter(Boolean).join(" ");
const rankLabel = ({ rank_overall }: Participation) => (rank_overall == null ? "—" : ordinalFr(rank_overall));

/** La fiche publique, ou `null` : sa panne ne masque pas le résultat. */
function readAthlete(id: number) {
  return apiServer.getAthlete(id).catch((erreur: unknown) => {
    if (!(erreur instanceof ApiError && erreur.status === 404)) {
      console.error("Athlete record unavailable", erreur);
    }
    return null;
  });
}

/** L'arrivant désigné par `?vs=` (#1959), `null` s'il n'est pas retenu, sans erreur. */
async function chosenOpponent(vs: string, mine: Participation) {
  // Neuf chiffres au plus : sous la borne `integer` de l'API.
  if (!/^[1-9]\d{0,8}$/.test(vs) || Number(vs) === mine.id) return null;
  const other = await apiServer.getParticipation(Number(vs)).catch((erreur: unknown) => {
    if (!(erreur instanceof ApiError && erreur.status === 404)) {
      console.error("Compared participation unavailable", erreur);
    }
    return null;
  });
  // Un bénévole lit aussi les saisies en attente : `canBeCompared` les écarte.
  if (!other || other.course.id !== mine.course.id || !canBeCompared(other) || isNameless(other)) return null;
  const record = await readAthlete(other.athlete.id);
  return record && !record.public_page.hidden.includes("comparison") ? other : null;
}

/**
 * Le résultat et celui de l'édition précédente, tels que la fiche les publie (#1956).
 * Un athlète qui y masque sa progression ou la comparaison les masque ici aussi.
 */
function editions(athlete: AthleteDetail, participation: Participation) {
  if (athlete.public_page.hidden.some((bloc) => bloc === "progression" || bloc === "comparison")) return null;
  // La ligne de la fiche porte `course_finishers` ; les statistiques, l'ordre des segments.
  const listed = athlete.participations.find((p) => p.id === participation.id);
  const current = { ...participation, course_finishers: listed?.course_finishers };
  const previous = previousEdition(current, athlete.participations);
  return previous && { current, previous };
}

/**
 * Les deux retours de la page, rendus dans les deux états (statistiques
 * calculées ou non) : on arrive ici depuis le tableau des finishers **ou**
 * depuis la fiche athlète, et un seul retour renvoie la moitié des visiteurs
 * là d'où ils ne viennent pas.
 */
function ReturnLinks({ courseId, athleteId }: { courseId: string; athleteId: number }) {
  const links = [
    { href: `/courses/${courseId}`, label: "Retour à l'épreuve" },
    { href: `/athletes/${athleteId}`, label: "Retour aux résultats de l'athlète" },
  ];

  return (
    <div className="mb-3 flex flex-wrap items-center gap-x-5">
      {links.map((link) => (
        <BackLink key={link.href} {...link} className="tcn-cible-tactile my-0" />
      ))}
    </div>
  );
}

export default guardPage(ParticipationDetailPage);
