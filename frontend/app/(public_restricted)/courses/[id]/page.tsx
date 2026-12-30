import { AnchorLink } from "@/components/layout/AnchorLink";
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { apiServer } from "@/lib/api/server";
import { rendreNullSi404 } from "@/lib/api/null-si-404";
import { idDeRoute } from "@/lib/utils/id-de-route";
import { Card, Eyebrow, MetaPill } from "@/components/tcn";
import { PageShell } from "@/components/layout/PageShell";
import { BackLink } from "@/components/layout/BackLink";
import { RaceFinishers } from "@/components/results/RaceFinishers";
import { ReliabilityMark, SplitCoverageNote } from "@/components/results/ReliabilityMark";
import { CourseSourcesPanel } from "@/components/courses/CourseSourcesPanel";
import { CourseAdminActions } from "@/components/courses/CourseAdminActions";
import { ClubBreakdown } from "@/components/courses/ClubBreakdown";
import { CourseWeather } from "@/components/courses/CourseWeather";
import { CourseChallengesNote } from "@/components/challenges/CourseChallengesNote";
import { eventTypeLabel } from "@/lib/constants";
import { participationStatusLabel } from "@/lib/labels";
import { formatToken, motCompte } from "@/lib/utils/format";
import { formatDate } from "@/lib/utils/date";
import { formatEventName } from "@/lib/utils/event";
import { Histogram } from "@/components/charts/Histogram";
import { GenderDonut } from "@/components/charts/GenderDonut";
import { CategoryBars } from "@/components/charts/CategoryBars";
import { CATEGORY_PARAM, CLUB_PARAM, SCOPE_CLUB, SCOPE_PARAM, SEXE_PARAM, genderFromSexeParam, scopeFromParam } from "@/lib/scope";
import { PAGE_SIZE_PARAM, boundPageSize, parsePageSize } from "@/lib/pageSize";
import { guardPage } from "@/components/site-access/site-access-guard";

export const metadata: Metadata = { title: "Épreuve" };


/**
 * Titres qui **disent leur portée** (#486, RES-7).
 *
 * « Répartition par catégorie » et « Top clubs » laissaient croire à un tout, alors que
 * les deux cartes ne montrent qu'un extrait — huit catégories, neuf clubs. Le titre
 * redevient exact dès qu'il nomme le nombre affiché, et reste sobre quand la liste est
 * complète : il n'y a alors rien à restreindre.
 */
function titreCategories(
  affichees: number,
  total: number,
  categories: { count: number }[],
): string {
  const couvertes = categories.reduce((somme, c) => somme + c.count, 0);
  if (couvertes >= total) return "Répartition par catégorie";
  return `Les ${affichees} catégories les plus représentées`;
}

function titreClubs(affiches: number, total: number): string {
  // « Répartition par club » et non « Top clubs » : miroir exact de sa jumelle
  // ci-dessus, et français. L'anglicisme ne disait pas non plus sa portée.
  if (total <= affiches) return "Répartition par club";
  return `Les ${affiches} clubs les plus représentés`;
}

/** Numéro de page lu dans l'URL : absent, illisible ou < 1 vaut 1, sans erreur. */
function parsePage(raw: string | undefined): number {
  const n = Number(raw);
  return Number.isInteger(n) && n >= 1 ? n : 1;
}

async function CoursePage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<Record<string, string | undefined>>;
}) {
  const { id } = await params;
  const sp = await searchParams;
  const page = parsePage(sp.page);
  const q = sp.q?.trim() || undefined;
  const scope = scopeFromParam(sp[SCOPE_PARAM]);
  const gender = genderFromSexeParam(sp[SEXE_PARAM]);
  // Liste blanche : le sélecteur du classement ne sait représenter que quatre
  // tailles, une URL bricolée le désaccorderait (cf. `lib/pageSize.ts`).
  const pageSizeDemandee = parsePageSize(sp[PAGE_SIZE_PARAM]);

  // Trois appels distincts, et c'est structurant : la synthèse porte sur
  // l'épreuve entière, le classement sur la sélection courante. Chercher un nom
  // ne doit pas faire tomber l'histogramme à une barre (#163). Les sources ne
  // conditionnent jamais le 404 : une épreuve sans source migrée reste une
  // épreuve valide (#284), elle n'affiche simplement aucun chip.
  // Filtres venus des cartes de synthèse (#486). Transmis verbatim : l'API
  // compare en égalité exacte au libellé que la carte a elle-même proposé.
  const club = sp[CLUB_PARAM]?.trim() || undefined;
  const category = sp[CATEGORY_PARAM]?.trim() || undefined;

  /**
   * Lien vers le classement filtré, les autres paramètres d'URL conservés.
   *
   * `typeof v === "string"` et non `v != null` : Next rend un `string[]` pour une clé
   * répétée (`?club=a&club=b`), que `URLSearchParams` sérialiserait en `"a,b"` —
   * corrompant en silence tous les paramètres reportés dans les liens des cartes.
   */
  function lienFiltre(modifications: Record<string, string | null>): string {
    const params = new URLSearchParams(
      Object.entries(sp).filter(([, v]) => typeof v === "string") as [string, string][],
    );
    for (const [cle, valeur] of Object.entries(modifications)) {
      if (valeur === null) params.delete(cle);
      else params.set(cle, valeur);
    }
    // Une sélection réduite atterrirait sinon sur une page vide.
    params.delete("page");
    const query = params.toString();
    return `/courses/${id}${query ? `?${query}` : ""}#titre-classement`;
  }

  /**
   * Le club n'est pas un filtre comme les autres.
   *
   * La synthèse fusionne les variantes d'orthographe du TCN sous le libellé canonique
   * (#200), qui n'est le verbatim d'**aucune** ligne en base : un `?club=` en égalité
   * exacte sur ce nom ne ramènerait personne, sous une carte qui vient d'annoncer son
   * effectif. La ligne du club passe donc par `scope=club`, dont le prédicat vit côté
   * serveur (`app/core/club.py`, #76) et couvre les quatre orthographes.
   *
   * Les deux filtres s'excluent : cumuler `scope=club` et un club tiers rend un
   * classement vide par construction.
   */
  function lienClub(nom: string, estTcn: boolean): string {
    return estTcn
      ? lienFiltre({ [SCOPE_PARAM]: SCOPE_CLUB, [CLUB_PARAM]: null })
      : lienFiltre({ [CLUB_PARAM]: nom, [SCOPE_PARAM]: null });
  }

  const courseId = idDeRoute(id);
  const enSynthese = apiServer.getCourseSummary(courseId).catch(rendreNullSi404);
  // « Tout » dépend de la taille de l'épreuve (#1355) : la synthèse passe alors
  // devant le classement, ~100 ms de plus sur cette seule demande.
  const pageSize =
    pageSizeDemandee === "all" ? boundPageSize("all", (await enSynthese)?.total ?? 0) : pageSizeDemandee;
  const [data, summary, sources] = await Promise.all([
    apiServer
      .getCourse(courseId, { page, page_size: pageSize, q, scope, club, category, gender })
      .catch(rendreNullSi404),
    enSynthese,
    // Lancées ici seulement : partie plus tôt, une source en échec ne serait
    // écoutée par personne si la synthèse lève avant ce `Promise.all`.
    apiServer.getCourseSources(courseId).catch(rendreNullSi404),
  ]);
  if (!data || !summary) notFound();
  const { course, participations } = data;

  const { total, finishers, dnf, dns, dsq, unknown, tcn_count: tcnCount } = summary;
  const enAttente = data.pending_participations?.length ?? 0;

  // ── Répartition genre ──
  const genderTotal = summary.male + summary.female;
  const hasGender = genderTotal > 0;
  const malePct = hasGender ? (summary.male / genderTotal) * 100 : 0;
  const femalePct = hasGender ? (summary.female / genderTotal) * 100 : 0;

  // ── Top clubs ──
  // Le drapeau TCN vient du backend, seul dépositaire de la définition (#76).
  const clubs = summary.clubs;

  return (
    <PageShell>
      <div style={{ marginBottom: 24 }}>
        {/* Lien seul plutôt que `PageHeader` : son `h1` changerait la typographie
            du titre (Anton en `clamp()`). Parent fixe, comme le profil athlète (#488). */}
        <div style={{ marginBottom: 12 }}>
          {/* 44 px sous `md` (patron #953) : seul chemin de remontée au doigt. */}
          <BackLink href="/resultats" label="Résultats" className="tcn-cible-tactile my-0" />
        </div>
        <Eyebrow style={{ marginBottom: 6 }}>Résultats complets</Eyebrow>
        <h1 style={{ fontFamily: "var(--tcn-font-display)", fontSize: "clamp(30px, 5vw, 46px)", fontWeight: 400, color: "var(--tcn-ink)", lineHeight: 1, margin: 0, marginBottom: 12 }}>{formatEventName(course.name, course.is_relay)}</h1>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 10 }}>
          <MetaPill label="Type">{eventTypeLabel(course.event_type)}</MetaPill>
          <MetaPill label="Format">{formatToken(course.event_type, course.distance_km)}</MetaPill>
          {course.event_date && <MetaPill label="Date">{formatDate(course.event_date)}</MetaPill>}
          <CourseWeather course={course} />
          <MetaPill label="Participants">{total}</MetaPill>
          {/* Hors du total, mais dit sur toutes les pages : les lignes en
              attente ne s'affichent qu'en fin de classement (#1273). */}
          {enAttente > 0 && <MetaPill label="En attente de validation">{enAttente}</MetaPill>}
          <MetaPill label={participationStatusLabel("finisher", { form: "many" })}>{finishers}</MetaPill>
          {dnf > 0 && <MetaPill label={participationStatusLabel("DNF", { form: "many" })}>{dnf}</MetaPill>}
          {dns > 0 && <MetaPill label={participationStatusLabel("DNS", { form: "many" })}>{dns}</MetaPill>}
          {dsq > 0 && <MetaPill label={participationStatusLabel("DSQ", { form: "many" })}>{dsq}</MetaPill>}
          {unknown > 0 && <MetaPill label="Indéterminés">{unknown}</MetaPill>}
          {tcnCount > 0 && <MetaPill accent dot>{motCompte(tcnCount, "athlète")} TCN</MetaPill>}
          <ReliabilityMark isReliable={course.is_reliable} issues={course.quality_issues} />
          <CourseSourcesPanel courseId={course.id} initialSources={sources ?? []} />
        </div>
        {/* Le classement suit trois écrans de synthèse sur mobile. */}
        <AnchorLink href="#titre-classement" className="tcn-cible-tactile mt-2 inline-flex items-center text-sm font-semibold text-accent-ink hover:underline">
          <span>
            Voir le classement <span aria-hidden="true">↓</span>
          </span>
        </AnchorLink>
        <SplitCoverageNote median={summary.split_gap_median} rows={summary.split_gap_rows} />
        <CourseAdminActions course={course} total={total} tcnCount={tcnCount} />
      </div>

      <div className="mb-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <Card padding={24} style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 18 }}>
          <h2 style={{ fontFamily: "var(--tcn-font-display)", fontSize: 18, fontWeight: 400, color: "var(--tcn-ink)", margin: 0, alignSelf: "flex-start" }}>Répartition genre</h2>
          <GenderDonut malePct={malePct} femalePct={femalePct} hasGender={hasGender} />
        </Card>

        <Card padding={24}>
          <h2 style={{ fontFamily: "var(--tcn-font-display)", fontSize: 18, fontWeight: 400, color: "var(--tcn-ink)", margin: 0, marginBottom: 18 }}>{titreCategories(summary.categories.length, summary.categories_total, summary.categories)}</h2>
          <CategoryBars
            categories={summary.categories}
            total={summary.categories_total}
            hrefFor={(nom) => lienFiltre({ [CATEGORY_PARAM]: nom })}
          />
        </Card>

        <Card padding={24} className="sm:col-span-2 lg:col-span-1">
          {/* `aria-labelledby` : l'écran porte deux tableaux (celui-ci et le
              classement). Sans nom, un lecteur d'écran les annonce tous deux
              « tableau » sans dire lequel. */}
          <h2 id="titre-top-clubs" style={{ fontFamily: "var(--tcn-font-display)", fontSize: 18, fontWeight: 400, color: "var(--tcn-ink)", margin: 0, marginBottom: 14 }}>{titreClubs(clubs.length, summary.clubs_total)}</h2>
          <ClubBreakdown
            clubs={clubs}
            total={summary.clubs_total}
            hrefFor={lienClub}
          />
        </Card>
      </div>

      {summary.histogram && (
        <Card padding={28} style={{ marginBottom: 18 }}>
          <h2 style={{ fontFamily: "var(--tcn-font-display)", fontSize: 22, fontWeight: 400, color: "var(--tcn-ink)", margin: 0, marginBottom: 4 }}>Distribution des temps des arrivants</h2>
          <div style={{ fontSize: 13, color: "var(--tcn-text-muted)", marginBottom: 18 }}>Nombre d&apos;athlètes par tranche de {summary.histogram.bucket_sec / 60} minutes</div>
          <Histogram
            bars={summary.histogram.bars}
            max={Math.max(...summary.histogram.bars)}
            startSec={summary.histogram.start_sec}
            bucketSec={summary.histogram.bucket_sec}
          />
        </Card>
      )}

      <CourseChallengesNote challenges={summary.challenges} />

      <RaceFinishers
        participations={participations}
        summary={summary}
        total={data.total}
        page={data.page}
        pageSize={data.page_size}
        eventType={course.event_type}
        pending={data.pending_participations}
        gender={gender}
        unknownGenderCount={summary.total - summary.male - summary.female}
      />
    </PageShell>
  );
}

export default guardPage(CoursePage);
