import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { apiServer } from "@/lib/api/server";
import { rendreNullSi404 } from "@/lib/api/null-si-404";
import { idDeRoute } from "@/lib/utils/id-de-route";
import { StatCard, MetaPill, Card, Eyebrow } from "@/components/tcn";
import { AddEventLink } from "@/components/dashboard/SeasonEmptyState";
import { PageShell } from "@/components/layout/PageShell";
import { PageHeader } from "@/components/layout/PageHeader";
import { AthleteAvatar } from "./AthleteAvatar";
import { AthleteHeaderActions } from "./AthleteHeaderActions";
import { EventsTable } from "@/components/athletes/EventsTable";
import { AthleteChallenges } from "@/components/challenges/AthleteChallenges";
import {
  SeasonValidationPanel,
  VolunteerActionsList,
  AthleteVariantsPanel,
} from "@/components/athletes/AdminGates";
import { BestTimesCard } from "@/components/athletes/BestTimesCard";
import { formatToken, disciplineBreakdownBySeason, genderShort, ordinalFr, formatCount, pctFr } from "@/lib/utils/format";
import { BarList } from "@/components/charts/BarList";
import { CAT_COLORS } from "@/components/charts/CategoryBars";
import { bestRanking, progressionSeries, recurringWeakSegment } from "@/lib/utils/ranking";
import { resumeAthlete } from "@/lib/utils/athlete-stats";
import { estRelais } from "@/lib/utils/relais";
import { ProgressionChart } from "@/components/charts/ProgressionChart";
import { AthleteComparisonChart } from "@/components/charts/AthleteComparisonChart";
import { PinnedResult, PublicGoal, PublicLinks } from "@/components/athletes/PublicPageExtras";
import { guardPage } from "@/components/site-access/site-access-guard";

export const metadata: Metadata = { title: "Athlète" };

async function AthletePage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams?: Promise<{ comparer?: string }>;
}) {
  const { id } = await params;
  const comparer = Number((await searchParams)?.comparer);
  const data = await apiServer.getAthlete(idDeRoute(id)).catch(rendreNullSi404);
  if (!data) notFound();
  const { athlete, participations, challenges, claimed, public_page: publicPage } = data;
  // Un bloc masqué n'est pas rendu du tout : il ne doit pas figurer dans le HTML servi au visiteur (#1692).
  const montre = (bloc: (typeof publicPage.hidden)[number]) => !publicPage.hidden.includes(bloc);
  const epinglee = participations.find((p) => p.id === publicPage.pinned_participation_id);
  const fullName = [athlete.prenom, athlete.nom].filter(Boolean).join(" ");
  const preselect = Number.isInteger(comparer) && comparer > 0 && comparer !== athlete.id ? comparer : undefined;

  // Les tuiles ne portent que sur les participations déjà validées : une saisie
  // manuelle « en attente de validation » (#270) ne doit pas fausser les KPI
  // avant qu'un bénévole ne l'ait vérifiée (#438). Le tableau détaillé plus bas,
  // lui, continue d'afficher `participations` au complet.
  // Le **régime** de tuiles, lui, suit le volume : sous 3 épreuves, les quatre
  // tuiles habituelles ne rendent que des tautologies et des tirets (#488).
  const resume = resumeAthlete(participations);
  const { validees: validated, enAttente: pendingCount } = resume;

  // La catégorie n'est pas sur l'athlète : elle vit sur la participation et
  // change avec l'âge. On prend celle de la dernière épreuve validée — la même
  // que `resumeAthlete` expose déjà, seule source de vérité pour éviter que la
  // pastille Catégorie et les tuiles Discipline/Temps décrivent deux courses
  // différentes à date égale (#488, revue finale) — et son année part en
  // `title` de la pastille pour dire de quand elle date.
  const derniereValidee = resume.derniere;
  const categorie = derniereValidee?.category ?? null;
  const anneeCategorie = derniereValidee?.course.event_date?.slice(0, 4) ?? null;

  // Rang d'équipe, pas individuel : un relais sort des tuiles de rang (#894,
  // FR-011), y compris sur une épreuve marquée relais à la main, et la tuile le
  // dit dès qu'un relais classé en a été écarté.
  const individuels = validated.filter((p) => !estRelais(p));
  const horsRelais = validated.some((p) => estRelais(p) && p.rank_overall != null)
    ? "Hors relais"
    : null;
  const places = individuels
    .map((p) => p.rank_overall)
    .filter((r): r is number => r != null);
  const best = bestRanking(individuels);
  const top10 = places.filter((p) => p <= 10).length;

  // Format favori : jeton le plus fréquent.
  const formatCounts = new Map<string, number>();
  for (const p of validated) {
    const tok = formatToken(p.course.event_type, p.course.distance_km);
    if (tok !== "—") formatCounts.set(tok, (formatCounts.get(tok) ?? 0) + 1);
  }
  const favFormat = [...formatCounts.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] ?? "—";

  const progression = progressionSeries(validated);
  const weakSegment = recurringWeakSegment(validated);
  const disciplineBySeason = disciplineBreakdownBySeason(validated);
  // Une couleur par jeton de format, stable d'une saison à l'autre (#655) : sans
  // ça, toutes les barres de `BarList` partageaient la même teinte unique,
  // son repli sans `colorer`. L'assignation part de
  // l'ordre d'apparition, identique à chaque rendu pour un même jeu de
  // participations, donc « M » garde la même couleur d'un bloc de saison à
  // l'autre — condition nécessaire pour que la légende ci-dessous (#656) vaille
  // pour l'ensemble des blocs plutôt que pour un seul.
  const formatTokens = [...new Set(disciplineBySeason.flatMap(({ entries }) => entries.map(([key]) => key)))];
  const formatColor = new Map(formatTokens.map((tok, i) => [tok, CAT_COLORS[i % CAT_COLORS.length]]));

  return (
    <PageShell>
      <div className="mb-7 flex flex-wrap items-start gap-5">
        <AthleteAvatar athleteId={athlete.id} name={fullName} />
        <PageHeader
          className="min-w-0 flex-1"
          // `/club` et non `/club/athletes`, réservé à `pages:preview` (#925).
          // Le libellé reprend mot pour mot le `h1` de la destination (#488).
          backHref="/club"
          backLabel="Espace club"
          // Le club en surtitre plutôt qu'un « Résultats enregistrés » qui ne
          // distinguait rien : les homonymes existent dans ce jeu de données, et
          // arrivé sur le profil on ne pouvait plus vérifier qu'on était sur le
          // bon (#488, PROF-5). Repli sur l'ancien surtitre sans club connu.
          eyebrow={athlete.club ?? "Résultats enregistrés"}
          title={fullName}
          actions={
            <AthleteHeaderActions
              athlete={{ id: athlete.id, nom: athlete.nom, prenom: athlete.prenom, club: athlete.club }}
            />
          }
        >
          {(categorie || athlete.gender || claimed) && (
            <div className="flex flex-wrap items-center gap-2 pt-1">
              {categorie && (
                // L'année dans la pastille elle-même plutôt qu'en `title` :
                // un `title` sur un `<span>` non focusable est inaccessible
                // au clavier et au tactile — le motif qui a fait retirer les
                // six `title` du rail replié (#482). L'année est ce qui rend
                // la pastille honnête (une catégorie relevée il y a six ans
                // n'est plus la bonne) donc reste visible même sans survol
                // (#488, revue UI/UX).
                <MetaPill label="Catégorie">
                  {anneeCategorie ? `${categorie} (${anneeCategorie})` : categorie}
                </MetaPill>
              )}
              {athlete.gender && <MetaPill label="Genre">{genderShort(athlete.gender)}</MetaPill>}
              {claimed && <MetaPill>Fiche rattachée à l&apos;athlète</MetaPill>}
            </div>
          )}
          <PublicLinks links={publicPage.links} />
          {publicPage.goal && <PublicGoal goal={publicPage.goal} />}
        </PageHeader>
      </div>

      {/* Une seule pile Tailwind (`space-y-6`, 24px) pour l'espacement entre
          toutes les sections de la page — même système que `/club` et
          `/resultats` — plutôt que des marges inline par carte, qui avaient
          fini par diverger entre elles (#654). */}
      <div className="space-y-6">
        {epinglee && <PinnedResult participation={epinglee} />}
        {/* Une carte, pas une commande : dans le slot `actions`, son bloc
            incompressible faisait déborder la page de 641 à 1 700 px (#927). */}
        <SeasonValidationPanel athlete={{ id: athlete.id, nom: athlete.nom, prenom: athlete.prenom }} />
        {resume.regime === "reduit" && (
          <div className="space-y-4">
            {/* Une seule colonne sous 640px : `.tcn-stat-value` rend 68px display
                (moins si la tuile est étroite, #1540), et la tuile Temps ("01:02:03") force une piste à
                ~225px — en deux colonnes sous 640px la piste s'élargit au
                contenu et provoque un scroll horizontal (#488, revue finale). */}
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              {resume.tuiles.map((t) => (
                <StatCard
                  key={t.label}
                  label={t.label}
                  value={t.value}
                  hint={t.hint}
                  accent={false}
                  valueFontSize={t.valueFontSize}
                />
              ))}
            </div>
            <AddEventLink />
          </div>
        )}

        {/* Régime vide avec des participations en attente : le tableau plus bas
            montre bien des lignes, il faut donc dire pourquoi les chiffres, eux,
            sont absents. Sans participation du tout, l'`EmptyState`
            d'`EventsTable` (ETAT-3) porte déjà le message et le seul CTA. */}
        {resume.regime === "vide" && pendingCount > 0 && (
          <p className="text-sm text-[var(--tcn-text-faint)]">
            Aucun résultat vérifié pour l&apos;instant, {pendingCount} en attente de validation.
          </p>
        )}

        {resume.regime === "complet" && (
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <StatCard
              label="Épreuves"
              value={validated.length}
              // Le tableau plus bas montre aussi les participations en attente de
              // validation (#270) : sans ce repère, un « 0 » ou un compte plus bas
              // que le nombre de lignes du tableau peut se lire comme une absence
              // de résultat plutôt que comme une validation encore à faire (#438).
              hint={pendingCount > 0 ? `${pendingCount} en attente de validation` : null}
              accent={false}
              href="#epreuves"
              linkLabel="voir le tableau des épreuves"
            />
            <StatCard
              label="Meilleur classement"
              value={best ? ordinalFr(best.rank) : "—"}
              // Rapporté au champ (#1212) : un 29e sur 30 n'est pas un 29e sur 2 000.
              hint={
                best?.total != null && best.percent != null
                  ? `sur ${formatCount(best.total)} · Top ${pctFr(best.percent, 0)}${horsRelais ? ", hors relais" : ""}`
                  : horsRelais
              }
              valueColor="var(--tcn-orange)"
              accent={false}
              href={best ? `/courses/${best.participation.course.id}/participations/${best.participation.id}` : undefined}
              linkLabel="voir ce résultat"
            />
            <StatCard
              label="Top 10"
              value={top10}
              hint={horsRelais}
              accent={false}
              href={top10 > 0 ? "#epreuves" : undefined}
              linkLabel="voir le tableau des épreuves"
            />
            <StatCard label="Format favori" value={favFormat} accent={false} />
          </div>
        )}

        {/* Sous trois épreuves, la tuile « Temps » montre déjà ce temps (#1361). */}
        {resume.regime === "complet" && montre("best_times") && <BestTimesCard participations={participations} />}

        {validated.length > 0 && montre("progression") && (
          <Card>
            <Eyebrow>Progression</Eyebrow>
            <ProgressionChart points={progression} />
            {weakSegment && (
              // US4 (#466) : un point faible répété, pas une contre-performance
              // isolée — d'où le seuil de majorité stricte de `recurringWeakSegment`.
              <p style={{ marginTop: 10, fontSize: 13, color: "var(--tcn-text-faint)" }}>
                Point faible récurrent : <strong>{weakSegment.label}</strong> ({weakSegment.count} épreuves
                sur {weakSegment.total}).
              </p>
            )}
          </Card>
        )}

        {disciplineBySeason.length > 0 && (
          <Card data-testid="repartition-saison">
            <Eyebrow>Répartition par saison</Eyebrow>
            {/* Légende posée une seule fois pour tous les blocs de saison
                ci-dessous (#656) : sans elle, les mêmes jetons de format
                (« M », « S »…) se répètent bloc après bloc sans qu'aucun repère
                commun ne dise que leur couleur est stable d'une saison à
                l'autre. `aria-hidden` : purement redondante avec le
                récapitulatif texte de chaque `BarList` (son `role="img"`), qui
                nomme déjà chaque jeton — la couleur n'y porte jamais
                l'information seule (WCAG 1.4.1). */}
            <div
              aria-hidden
              data-testid="legende-format"
              className="mb-3 mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-[var(--tcn-text-faint)]"
            >
              {formatTokens.map((tok) => (
                <span key={tok}>
                  <span style={{ color: formatColor.get(tok) }}>■</span> {tok}
                </span>
              ))}
            </div>
            <div className="space-y-5">
              {disciplineBySeason.map(({ season, entries }) => (
                <div key={season}>
                  <p className="mb-2 text-sm font-semibold text-[var(--tcn-text-faint)]">{season}</p>
                  <BarList
                    entries={entries}
                    labeller={(key) => key}
                    colorer={(key) => formatColor.get(key) ?? CAT_COLORS[0]}
                    subjectLabel="format"
                  />
                </div>
              ))}
            </div>
          </Card>
        )}

        {montre("comparison") &&
          (validated.length > 0 ? (
            <AthleteComparisonChart mine={validated} preselect={preselect} />
          ) : (
            preselect !== undefined && (
              <p className="text-sm text-[var(--tcn-text-faint)]">Vous n&apos;avez pas encore de résultat vérifié à comparer.</p>
            )
          ))}

        {/* `scroll-mt-20` : l'ancre des tuiles ne passe pas sous la barre fixe mobile. */}
        <div id="epreuves" className="scroll-mt-20">
          <EventsTable participations={participations} athleteId={athlete.id} athleteName={fullName} />
        </div>

        <AthleteChallenges challenges={challenges} />

        <VolunteerActionsList athleteId={athlete.id} />

        <AthleteVariantsPanel athleteId={athlete.id} />
      </div>
    </PageShell>
  );
}

export default guardPage(AthletePage);
