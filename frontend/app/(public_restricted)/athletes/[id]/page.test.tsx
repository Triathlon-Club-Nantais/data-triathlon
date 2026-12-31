import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { Participation } from "@/lib/types";
import { ApiError, apiClient } from "@/lib/api/client";

const getAthlete = vi.fn();
const notFound = vi.fn();

vi.mock("@/lib/api/server", () => ({
  apiServer: { getAthlete: (id: number) => getAthlete(id) },
}));

// `usePathname`/`useSearchParams` : le tableau des épreuves est un composant
// client depuis qu'il porte ses filtres (#489), et il lit l'URL. Les tests de
// ces filtres vivent dans `EventsTable.test.tsx` ; ici, l'URL reste nue.
// Le vrai `notFound()` interrompt le rendu en levant.
vi.mock("next/navigation", () => ({
  notFound: () => {
    notFound();
    throw new Error("NEXT_HTTP_ERROR_FALLBACK;404");
  },
  useRouter: () => ({ refresh: vi.fn() }),
  usePathname: () => "/athletes/7",
  useSearchParams: () => new URLSearchParams(),
}));

// `AthleteAdminPanel` et `ParticipationAdminActions` sont testés pour eux-mêmes
// dans leurs propres fichiers (visibilité pouvoir par pouvoir, formulaire,
// conflit, confirmation de suppression), avec un vrai `QueryClientProvider`.
// Ici, un visiteur anonyme systématique et des requêtes neutres suffisent : la
// page publique doit être strictement celle d'avant la feature (SC-004).
const sessionCourante = vi.hoisted(() => ({ data: null as { permissions: string[] } | null }));
const quotaCourant = vi.hoisted(() => ({ data: undefined as unknown }));
vi.mock("@/lib/queries/auth", () => ({
  useSession: () => sessionCourante,
  useHydratedSession: () => sessionCourante,
  useRequestAthleteClaim: () => ({ mutate: vi.fn(), isPending: false, error: null }),
}));
vi.mock("@/lib/queries/admin/data", () => ({
  useAdminAthlete: () => ({ data: undefined }),
  useUpdateAthlete: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useDetachParticipations: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useAthleteResults: () => ({ data: undefined, isPending: false, isError: false }),
  useApplyOpposition: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useSeasonQuota: () => quotaCourant,
  useValidateSeason: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useUnvalidateSeason: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useValidatedVolunteerActions: () => ({ data: undefined, isPending: false }),
  useDeleteParticipation: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useReassignParticipation: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useAdminAthleteSearch: () => ({ data: undefined, isFetching: false }),
  useAthleteAliases: () => ({ data: undefined }),
  useRemoveAthleteAlias: () => ({ mutateAsync: vi.fn(), isPending: false }),
}));

vi.mock("@/lib/queries/admin/volunteer-actions", () => ({
  useDeleteVolunteerAction: () => ({ mutateAsync: vi.fn(), isPending: false }),
}));

import AthletePage from "./page";

const NEUTRE = { hidden: [], links: [], goal: null, pinned_participation_id: null };
const ATHLETE = { id: 7, nom: "DUPONT", prenom: "Jean", gender: "M", club: "TCN" };

function part(over: Partial<Participation> & { id: number }): Participation {
  return {
    id: over.id,
    athlete: ATHLETE,
    course: {
      id: over.id,
      name: over.course?.name ?? `Course ${over.id}`,
      event_date: "2026-05-16",
      event_type: "triathlon-m",
      provider: "manuel",
      source_url: "",
      is_relay: false,
      ...(over.course ?? {}),
    },
    club: "TCN",
    is_tcn: true,
    category: over.category ?? null,
    bib_number: null,
    rank_overall: over.rank_overall ?? null,
    rank_category: null,
    rank_gender: null,
    total_time: "01:59:00",
    status: over.status ?? "finisher",
    is_relay: over.is_relay ?? false,
    team_name: over.team_name ?? null,
    evidence_url: over.evidence_url ?? null,
    is_pending_validation: over.is_pending_validation ?? false,
    is_rejected: over.is_rejected ?? false,
    splits: null,
    created_at: null,
    course_finishers: over.course_finishers,
  };
}

// `useQueryClient()` de `VolunteerActionsList` (#818) exige le contexte réel
// même quand `@/lib/queries/admin/data` est mocké au-dessus — les deux sont
// indépendants : mocker les hooks de requête ne fournit pas le contexte que
// `useQueryClient()` lit directement.
function renderPage(ui: Awaited<ReturnType<typeof AthletePage>>) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

async function renderAthlete(participations: Participation[]) {
  getAthlete.mockResolvedValue({ athlete: ATHLETE, participations, challenges: [], public_page: NEUTRE });
  const ui = await AthletePage({ params: Promise.resolve({ id: "7" }) });
  return renderPage(ui);
}

beforeEach(() => {
  vi.clearAllMocks();
  sessionCourante.data = null;
  quotaCourant.data = undefined;

  const stock = new Map<string, string>();
  Object.defineProperty(window, "localStorage", {
    configurable: true,
    value: {
      getItem: (cle: string) => stock.get(cle) ?? null,
      setItem: (cle: string, valeur: string) => void stock.set(cle, valeur),
      removeItem: (cle: string) => void stock.delete(cle),
      clear: () => stock.clear(),
    },
  });
});

describe("AthletePage — état vide (ETAT-3)", () => {
  it("propose d'ajouter un résultat quand l'athlète n'en a aucun", async () => {
    await renderAthlete([]);

    expect(screen.getByText("Aucun résultat pour cet athlète")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Ajouter un résultat/ })).toHaveAttribute("href", "/ajouter");
  });
});

/**
 * La ligne du tableau qui porte ce lien.
 *
 * Depuis #481, la ligne **n'est plus** le lien : c'est un `<tr>` dont une
 * cellule porte la cible. Passer par le lien reste le moyen le plus court de
 * désigner une ligne précise, mais il faut remonter à sa ligne pour y chercher
 * les autres cellules.
 */
function ligneDe(container: HTMLElement, href: string): HTMLElement | null {
  return container.querySelector<HTMLElement>(`tr a[href='${href}']`)?.closest("tr") ?? null;
}

describe("AthletePage ?comparer= (#1701)", () => {
  it("preselects the teammate but ignores the page's own athlete", async () => {
    const charger = vi.spyOn(apiClient, "getAthlete").mockResolvedValue({ athlete: { ...ATHLETE, id: 9 }, participations: [], challenges: [] } as never);
    getAthlete.mockResolvedValue({ athlete: ATHLETE, participations: [part({ id: 1 })], challenges: [], public_page: NEUTRE });
    renderPage(await AthletePage({ params: Promise.resolve({ id: "7" }), searchParams: Promise.resolve({ comparer: "7" }) }));
    expect(charger).not.toHaveBeenCalled();
    renderPage(await AthletePage({ params: Promise.resolve({ id: "7" }), searchParams: Promise.resolve({ comparer: "9" }) }));
    await vi.waitFor(() => expect(charger).toHaveBeenCalledWith(9));
    charger.mockRestore();
  });

  it("says why there is nothing to compare when the page has no validated result (#1675)", async () => {
    const pending = [part({ id: 1, is_pending_validation: true })];
    getAthlete.mockResolvedValue({ athlete: ATHLETE, participations: pending, challenges: [], public_page: NEUTRE });
    renderPage(await AthletePage({ params: Promise.resolve({ id: "7" }), searchParams: Promise.resolve({ comparer: "9" }) }));
    expect(screen.getByText("Vous n'avez pas encore de résultat vérifié à comparer.")).toBeInTheDocument();
  });

  it("stays silent about the comparison without `?comparer=`", async () => {
    await renderAthlete([part({ id: 1, is_pending_validation: true })]);
    expect(screen.queryByText("Vous n'avez pas encore de résultat vérifié à comparer.")).not.toBeInTheDocument();
  });
});

describe("AthletePage", () => {
  it("rend le nom de l'athlète comme un <h1> (A11Y-2)", async () => {
    await renderAthlete([part({ id: 1 })]);

    expect(screen.getByRole("heading", { level: 1, name: "Jean DUPONT" })).toBeInTheDocument();
  });

  it("rend le titre du tableau des épreuves comme un <h2> (A11Y-2)", async () => {
    await renderAthlete([part({ id: 1 })]);

    expect(screen.getByRole("heading", { level: 2, name: "Toutes les épreuves" })).toBeInTheDocument();
  });

  it("affiche le meilleur classement rapporté au champ (#1212)", async () => {
    await renderAthlete([
      part({ id: 1, rank_overall: 42, course_finishers: 300 }),
      part({ id: 2, rank_overall: 20, course_finishers: 80 }),
      // #488 : le régime complet des tuiles commence à 3 épreuves validées.
      part({ id: 3, rank_overall: 60, course_finishers: 90 }),
    ]);

    // Le meilleur centile est 42e sur 300 (14 %), pas la meilleure place brute (20e sur 80, 25 %).
    const tile = screen.getByText("Meilleur classement").parentElement?.parentElement as HTMLElement;
    expect(within(tile).getByText("42e")).toBeInTheDocument();
    expect(within(tile).getByText("sur 300 · Top 14 %").textContent).toBe("sur 300 · Top 14\u202f%");
    expect(screen.queryByText("Meilleure place")).not.toBeInTheDocument();
    expect(screen.queryByText("Meilleur ratio")).not.toBeInTheDocument();
  });

  it("affiche le nombre de classés à côté de la place, dans le tableau", async () => {
    await renderAthlete([part({ id: 1, rank_overall: 42, course_finishers: 300 })]);

    expect(screen.getByText("/300")).toBeInTheDocument();
  });

  it("retombe sur la place seule quand le classement est incohérent", async () => {
    await renderAthlete([
      part({ id: 1, rank_overall: 42, course_finishers: 20 }),
      part({ id: 2, rank_overall: 50, course_finishers: 20 }),
      part({ id: 3, rank_overall: 60, course_finishers: 20 }),
    ]);

    // Ni le « /N » de la ligne, ni un percentile : la place reste seule.
    expect(screen.queryByText("/20")).not.toBeInTheDocument();
    expect(screen.queryByText(/^Top \d+%$/)).not.toBeInTheDocument();
    const tile = screen.getByText("Meilleur classement").parentElement?.parentElement as HTMLElement;
    expect(within(tile).getByText("42e")).toBeInTheDocument();
    expect(within(tile).queryByText(/sur 20/)).not.toBeInTheDocument();
    // AC3 : « incomplete » ne déclenche PAS le signal `is_reliable=false`.
    expect(screen.queryByTestId("unreliable-marker")).not.toBeInTheDocument();
  });

  it("signale visuellement une course non fiable (AC1) avec tooltip FR (AC2)", async () => {
    await renderAthlete([
      part({
        id: 1,
        rank_overall: 3,
        course_finishers: 300,
        course: {
          id: 1,
          name: "Course 1",
          event_date: "2026-05-16",
          event_type: "triathlon-m",
          provider: "manuel",
          source_url: "",
          is_relay: false,
          is_reliable: false,
          quality_issues: { duplicate_bib: 2, rank_gap: 1 },
        },
      }),
    ]);

    // Scopé à la grille : depuis #461, le marqueur existe aussi dans l'arbre
    // carte (masqué par CSS, toujours dans le DOM).
    const marker = within(screen.getByTestId("epreuves-grille")).getByTestId("unreliable-marker");
    expect(marker).toBeInTheDocument();
    // AC2 : tooltip natif via `title`, en français.
    const title = marker.getAttribute("title") ?? "";
    expect(title).toContain("2 dossards en doublon");
    expect(title).toContain("1 trou dans le classement");
    // AC1 bis : le « /N » disparaît quand la course est non fiable.
    expect(screen.queryByText("/300")).not.toBeInTheDocument();
  });

  it("rend un tooltip générique si `is_reliable=false` sans quality_issues détaillé", async () => {
    // Cas plausible : ancien import où is_reliable a été mis à false sans
    // détail (backfill, migration). L'utilisateur doit tout de même comprendre
    // pourquoi le ratio manque.
    await renderAthlete([
      part({
        id: 1,
        rank_overall: 3,
        course_finishers: 300,
        course: {
          id: 1,
          name: "Course 1",
          event_date: "2026-05-16",
          event_type: "triathlon-m",
          provider: "manuel",
          source_url: "",
          is_relay: false,
          is_reliable: false,
        },
      }),
    ]);

    // Scopé à la grille (voir plus haut).
    const marker = within(screen.getByTestId("epreuves-grille")).getByTestId("unreliable-marker");
    expect(marker.getAttribute("title") ?? "").toMatch(/fiabilité/i);
  });

  // Cellule « Place » d'un non-finisher (issue #125) : plutôt qu'un tiret muet,
  // on rend le sigle du statut. Texte sobre (pas de badge rouge alarmant : les
  // non-finishers sont un état normal, cf. non-goals). DSQ garde son rang entre
  // parenthèses si le chronométreur l'a fourni.
  it("affiche « DNF » à la place du tiret pour un abandon sans rang (AC1)", async () => {
    // Ciblage sur la ligne du tableau (par son lien) : « — » apparaît aussi
    // dans les StatCards vides du haut de page, hors périmètre de cette cellule.
    const { container } = await renderAthlete([part({ id: 1, status: "DNF" })]);
    const row = ligneDe(container, "/courses/1/participations/1");
    expect(row).not.toBeNull();
    expect(within(row as HTMLElement).getByText("DNF")).toBeInTheDocument();
    expect(within(row as HTMLElement).queryByText("—")).not.toBeInTheDocument();
  });

  it("affiche « DNS » pour un non-partant sans rang (AC2)", async () => {
    await renderAthlete([part({ id: 1, status: "DNS" })]);
    expect(screen.getByText("DNS")).toBeInTheDocument();
  });

  it("affiche « DSQ » pour une disqualification sans rang (AC2)", async () => {
    await renderAthlete([part({ id: 1, status: "DSQ" })]);
    expect(screen.getByText("DSQ")).toBeInTheDocument();
  });

  it("affiche « DSQ(42/300) » quand un rang provisoire subsiste sur une course fiable", async () => {
    // Le chronométreur a laissé un rang malgré la disqualification. On rend le
    // rang entre parenthèses, avec le /N habituel des finishers classés.
    const { container } = await renderAthlete([
      part({ id: 1, status: "DSQ", rank_overall: 42, course_finishers: 300 }),
    ]);
    expect(screen.getByText("DSQ(42/300)")).toBeInTheDocument();
    // Aucune pastille orange de finisher dans la ligne : le rang est
    // descriptif, pas glorieux. La StatCard « Meilleure place » du haut de
    // page peut encore afficher « 42 », hors périmètre.
    const row = ligneDe(container, "/courses/1/participations/1");
    expect(row).not.toBeNull();
    expect(within(row as HTMLElement).queryByText(/^42$/)).not.toBeInTheDocument();
  });

  it("masque le /N sur un DSQ classé si la course est non fiable", async () => {
    // Cohérent avec le comportement finisher : sur is_reliable=false, le
    // dénominateur disparaît (il serait faux), mais on garde le rang brut
    // fourni par le chronométreur. Le marker ⚠ signale la limite.
    await renderAthlete([
      part({
        id: 1,
        status: "DSQ",
        rank_overall: 42,
        course_finishers: 300,
        course: {
          id: 1,
          name: "Course 1",
          event_date: "2026-05-16",
          event_type: "triathlon-m",
          provider: "manuel",
          source_url: "",
          is_relay: false,
          is_reliable: false,
        },
      }),
    ]);
    expect(screen.getByText("DSQ(42)")).toBeInTheDocument();
    expect(screen.queryByText("DSQ(42/300)")).not.toBeInTheDocument();
    // Scopé à la grille (voir plus haut).
    expect(
      within(screen.getByTestId("epreuves-grille")).getByTestId("unreliable-marker"),
    ).toBeInTheDocument();
  });

  it("garde le marker ⚠ à côté d'un statut de non-finisher (AC5)", async () => {
    // AC5 : le signal is_reliable=false est indépendant du rang et du statut.
    // Il doit apparaître sur un DNF non fiable, alors qu'aujourd'hui le marker
    // n'est rendu que dans la branche « rang présent ».
    await renderAthlete([
      part({
        id: 1,
        status: "DNF",
        course: {
          id: 1,
          name: "Course 1",
          event_date: "2026-05-16",
          event_type: "triathlon-m",
          provider: "manuel",
          source_url: "",
          is_relay: false,
          is_reliable: false,
        },
      }),
    ]);
    expect(screen.getByText("DNF")).toBeInTheDocument();
    // Scopé à la grille (voir plus haut).
    expect(
      within(screen.getByTestId("epreuves-grille")).getByTestId("unreliable-marker"),
    ).toBeInTheDocument();
  });

  it("garde le tiret muet pour un finisher sans rang (AC3)", async () => {
    // Statut « finisher » sans rang connu (course en cours, données
    // incomplètes) : on ne change pas le comportement existant. On cible la
    // ligne du tableau (via son lien) parce que d'autres cellules de la page
    // affichent aussi un « — » quand une stat manque.
    const { container } = await renderAthlete([part({ id: 1, status: "finisher" })]);
    const row = ligneDe(container, "/courses/1/participations/1");
    expect(row).not.toBeNull();
    expect(within(row as HTMLElement).getByText("—")).toBeInTheDocument();
    expect(within(row as HTMLElement).queryByText("DNF")).not.toBeInTheDocument();
  });

  it("affiche la carte Meilleurs temps à partir de trois épreuves validées (#1361)", async () => {
    await renderAthlete([part({ id: 1 }), part({ id: 2 }), part({ id: 3 })]);

    expect(screen.getByRole("heading", { name: "Meilleurs temps" })).toBeInTheDocument();
  });

  it("tait la carte Meilleurs temps sous trois épreuves : la tuile Temps dit déjà le temps", async () => {
    await renderAthlete([part({ id: 1 })]);

    expect(screen.queryByRole("heading", { name: "Meilleurs temps" })).not.toBeInTheDocument();
  });

  it("ouvre le détail de la participation, et non plus la page de la course", async () => {
    const { container } = await renderAthlete([part({ id: 1, rank_overall: 12 })]);

    expect(container.querySelector("a[href='/courses/1/participations/1']")).not.toBeNull();
    expect(container.querySelector("a[href='/courses/1']")).toBeNull();
  });

  // --- Saisie manuelle et validation (#270) ---

  it("marque une participation en attente de validation, et pas les autres (FR-019)", async () => {
    await renderAthlete([
      part({ id: 1, is_pending_validation: true }),
      part({ id: 2, is_pending_validation: false }),
    ]);

    // Scopé aux lignes du tableau (`PendingBadge`, dans un `<a>`) : la StatCard
    // « Épreuves » porte désormais son propre repère textuel qui matche aussi
    // cette regex (#438), sans être une ligne du tableau.
    const rows = screen
      .getAllByText(/en attente de validation/i)
      .filter((el) => el.closest("tr"));
    expect(rows).toHaveLength(1);
    const pendingRow = rows[0].closest("tr");
    expect(pendingRow?.querySelector("a[href='/courses/1/participations/1']")).not.toBeNull();
  });

  it("distingue une participation rejetée d'une simple attente", async () => {
    await renderAthlete([
      part({ id: 1, is_pending_validation: true, is_rejected: true }),
      part({ id: 2, is_pending_validation: true, is_rejected: false }),
    ]);

    // Le badge affiché doit être "Non conforme", pas "En attente de validation",
    // pour la participation dont is_rejected est vrai.
    expect(screen.getByText(/non conforme/i)).toBeInTheDocument();
    // Scopé aux lignes du tableau (comme le test précédent) : la carte
    // "Épreuves" porte aussi un indice "N en attente de validation" qui
    // matcherait sinon la même regex (#438).
    const rows = screen
      .getAllByText(/en attente de validation/i)
      .filter((el) => el.closest("tr"));
    expect(rows).toHaveLength(1);
  });

  it("rend le lien de vérification cliquable quand c'est une URL http(s)", async () => {
    await renderAthlete([
      part({ id: 1, evidence_url: "https://club.example/resultats" }),
    ]);

    // Scopé à la grille : depuis #461, le même lien existe aussi dans
    // l'arbre carte (masqué par CSS, toujours dans le DOM).
    const lien = within(screen.getByTestId("epreuves-grille")).getByRole("link", { name: /voir la preuve/i });
    expect(lien).toHaveAttribute("href", "https://club.example/resultats");
  });

  it("affiche le lien de vérification avec l'affordance d'un bouton, icône incluse", async () => {
    await renderAthlete([
      part({ id: 1, evidence_url: "https://club.example/resultats" }),
    ]);

    // Scopé à la grille (voir plus haut).
    const lien = within(screen.getByTestId("epreuves-grille")).getByRole("link", { name: /voir la preuve/i });
    // Icône décorative : masquée aux lecteurs d'écran, le nom accessible
    // reste porté par le texte "Voir la preuve" ci-dessus.
    expect(lien.querySelector("svg[aria-hidden='true']")).not.toBeNull();
    // Affordance de bouton discret : la classe partagée avec `tcn/Button`.
    expect(lien.className).toMatch(/tcn-btn/);
  });

  it("n'affiche pas de lien cliquable pour une valeur qui n'est pas une URL http(s)", async () => {
    await renderAthlete([part({ id: 1, evidence_url: "javascript:alert(1)" })]);

    expect(screen.queryByRole("link", { name: /voir la preuve/i })).not.toBeInTheDocument();
  });

  it("propose de sélectionner l'athlète affiché depuis son profil (#323)", async () => {
    await renderAthlete([part({ id: 1, rank_overall: 12 })]);

    expect(await screen.findByRole("button", { name: "Choisir cet athlète, Jean DUPONT" })).toBeInTheDocument();
  });

  // --- L'athlète retenu, un état signifié dans l'en-tête (#467) ---

  it("nomme le bénéfice du choix dans l'en-tête d'un profil non retenu (#467)", async () => {
    await renderAthlete([part({ id: 1, rank_overall: 12 })]);

    expect(
      await screen.findByText(
        "Choisir cet athlète pour retrouver ses résultats en un geste.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByTestId("athlete-avatar")).toHaveAttribute("data-selected", "false");
  });

  it("signifie « C'est vous » dans l'en-tête du profil de l'athlète retenu (#467)", async () => {
    window.localStorage.setItem("tcn-athlete", JSON.stringify({ id: 7, prenom: "Jean", nom: "DUPONT" }));
    await renderAthlete([part({ id: 1, rank_overall: 12 })]);

    expect(await screen.findByText("C'est vous")).toBeInTheDocument();
    expect(screen.getByTestId("athlete-avatar")).toHaveAttribute("data-selected", "true");
    expect(screen.queryByText(/retrouver ses résultats en un geste/)).not.toBeInTheDocument();
  });

  // --- KPI et participations en attente de validation (#438) ---

  it("ne rend aucune tuile quand la seule participation est en attente, et dit pourquoi (#438, #488)", async () => {
    const { container } = await renderAthlete([
      part({ id: 1, is_pending_validation: true, rank_overall: 1, course_finishers: 50 }),
    ]);

    // Aucune tuile : sans résultat validé, les quatre KPI ne rendaient que des
    // zéros et des tirets. Une ligne explique l'absence plutôt que de la subir.
    expect(screen.queryByText("Meilleur classement")).not.toBeInTheDocument();
    expect(screen.queryByText("Format favori")).not.toBeInTheDocument();
    expect(
      screen.getByText("Aucun résultat vérifié pour l'instant, 1 en attente de validation."),
    ).toBeInTheDocument();

    // Le tableau détaillé, lui, continue d'afficher la participation en
    // attente, badge compris — scopé à sa ligne pour ne pas confondre avec
    // le repère de la StatCard « Épreuves » ci-dessus.
    const pendingRow = ligneDe(container, "/courses/1/participations/1");
    expect(pendingRow).not.toBeNull();
    expect(within(pendingRow as HTMLElement).getByText("En attente de validation")).toBeInTheDocument();
  });

  it("compte les StatCard sur les participations validées, malgré une en attente (#438)", async () => {
    await renderAthlete([
      part({ id: 1, rank_overall: 5, course_finishers: 50 }),
      part({ id: 3, rank_overall: 9, course_finishers: 50 }),
      part({ id: 4, rank_overall: 30, course_finishers: 50 }),
      part({ id: 2, is_pending_validation: true, rank_overall: 1, course_finishers: 50 }),
    ]);

    const episCard = screen.getByText("Épreuves").parentElement?.parentElement;
    expect(within(episCard as HTMLElement).getByText("3")).toBeInTheDocument();
    expect(within(episCard as HTMLElement).getByText("1 en attente de validation")).toBeInTheDocument();

    // La meilleure place validée est 5, pas le rang 1 de la participation en attente.
    const placeCard = screen.getByText("Meilleur classement").parentElement?.parentElement;
    expect(within(placeCard as HTMLElement).getByText("5e")).toBeInTheDocument();
  });

  it("ne tient pas compte d'un relais dans la meilleure place ni le top 10 (#894)", async () => {
    await renderAthlete([
      part({ id: 1, rank_overall: 5, course_finishers: 50 }),
      part({ id: 3, rank_overall: 30, course_finishers: 50 }),
      part({ id: 2, rank_overall: 1, course_finishers: 50, is_relay: true }),
    ]);

    const placeCard = screen.getByText("Meilleur classement").parentElement?.parentElement;
    expect(within(placeCard as HTMLElement).getByText("5e")).toBeInTheDocument();
    const top10Card = screen.getByText("Top 10").parentElement?.parentElement;
    expect(within(top10Card as HTMLElement).getByText("1")).toBeInTheDocument();
    // Revue UI/UX #1001 : la tuile dit qu'elle écarte un relais, et le ratio
    // suit la même règle (5ᵉ sur 50, pas le relais 1ᵉʳ sur 50).
    expect(within(top10Card as HTMLElement).getByText("Hors relais")).toBeInTheDocument();
    expect(within(placeCard as HTMLElement).getByText("sur 50 · Top 10 %, hors relais")).toBeInTheDocument();
  });

  it("n'annonce pas « Hors relais » sans relais classé", async () => {
    await renderAthlete([
      part({ id: 1, rank_overall: 5, course_finishers: 50 }),
      part({ id: 2, rank_overall: 8, course_finishers: 50 }),
      part({ id: 3, rank_overall: 30, course_finishers: 50 }),
    ]);

    expect(screen.queryByText("Hors relais")).not.toBeInTheDocument();
  });

  it("écarte aussi un relais dont seule l'épreuve est marquée relais (revue #1001)", async () => {
    await renderAthlete([
      part({ id: 1, rank_overall: 5, course_finishers: 50 }),
      part({ id: 3, rank_overall: 30, course_finishers: 50 }),
      part({ id: 2, rank_overall: 1, course_finishers: 50, course: { is_relay: true } as never }),
    ]);

    const placeCard = screen.getByText("Meilleur classement").parentElement?.parentElement;
    expect(within(placeCard as HTMLElement).getByText("5e")).toBeInTheDocument();
  });

  it("n'affiche pas de repère « en attente » sur « Épreuves » quand tout est validé (#438)", async () => {
    await renderAthlete([part({ id: 1, rank_overall: 5, course_finishers: 50 })]);

    const episCard = screen.getByText("Épreuves").parentElement?.parentElement;
    expect(episCard).not.toBeNull();
    expect(within(episCard as HTMLElement).queryByTestId("statcard-hint")).not.toBeInTheDocument();
  });
});

describe("AthletePage — tuiles proportionnées au volume (PROF-4, #488)", () => {
  it("sous le seuil, ne rend que ce qui est certain — et aucun tiret nu", async () => {
    await renderAthlete([
      part({
        id: 1,
        rank_overall: 12,
        course_finishers: 300,
        course: { name: "Triathlon de Nantes" } as Participation["course"],
      }),
    ]);

    expect(screen.getByText("Épreuves")).toBeInTheDocument();
    expect(screen.getByText("Discipline")).toBeInTheDocument();
    expect(screen.getByText("Temps")).toBeInTheDocument();
    expect(screen.queryByText("Meilleur classement")).not.toBeInTheDocument();
    expect(screen.queryByText("Top 10")).not.toBeInTheDocument();
    expect(screen.queryByText("Format favori")).not.toBeInTheDocument();

    // Le critère central de PROF-4, scopé à la grille : le tableau plus bas a
    // ses propres tirets légitimes (finisher sans rang, AC3 de #438).
    const grille = screen.getByText("Épreuves").closest("div.grid");
    expect(grille).not.toBeNull();
    expect(grille?.textContent).not.toContain("—");
  });

  it("sous le seuil, propose d'ajouter une épreuve", async () => {
    await renderAthlete([part({ id: 1, rank_overall: 12 })]);

    const ajouter = screen.getByRole("link", { name: "Ajouter une épreuve" });
    expect(ajouter).toHaveAttribute("href", "/ajouter");
    expect(ajouter).toHaveClass("tcn-cible-tactile");
  });

  it("sans aucune participation, ne rend ni tuile ni second appel à l'action", async () => {
    await renderAthlete([]);

    expect(screen.queryByText("Épreuves")).not.toBeInTheDocument();
    // L'`EmptyState` d'`EventsTable` (ETAT-3) porte déjà le seul CTA de l'écran.
    expect(screen.queryByRole("link", { name: /Ajouter une épreuve/ })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Ajouter un résultat/ })).toBeInTheDocument();
  });

  it("au seuil, retrouve les quatre tuiles", async () => {
    await renderAthlete([
      part({ id: 1, rank_overall: 12, course_finishers: 300 }),
      part({ id: 2, rank_overall: 20, course_finishers: 300 }),
      part({ id: 3, rank_overall: 30, course_finishers: 300 }),
    ]);

    for (const label of ["Épreuves", "Meilleur classement", "Top 10", "Format favori"]) {
      expect(screen.getByText(label)).toBeInTheDocument();
    }
  });
});

describe("AthletePage: KPI tiles link to the results behind them (#1875)", () => {
  it("does not link a « Top 10 » of zero", async () => {
    await renderAthlete([
      part({ id: 1, rank_overall: 40 }),
      part({ id: 2, rank_overall: 50 }),
      part({ id: 3, rank_overall: 60 }),
    ]);
    expect(screen.getByText("Top 10")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /^Top 10/ })).not.toBeInTheDocument();
  });

  it("links the three tiles", async () => {
    const { container } = await renderAthlete([
      part({ id: 1, rank_overall: 42, course_finishers: 300 }),
      part({ id: 2, rank_overall: 20, course_finishers: 80 }),
      part({ id: 3, rank_overall: 10, course_finishers: 10 }),
    ]);

    expect(screen.getByRole("link", { name: /^Meilleur classement.*42e.*voir ce résultat$/ })).toHaveAttribute(
      "href",
      "/courses/1/participations/1",
    );
    for (const name of [/^Épreuves.*voir le tableau des épreuves$/, /^Top 10.*voir le tableau des épreuves$/]) {
      expect(screen.getByRole("link", { name })).toHaveAttribute("href", "#epreuves");
    }
    const anchor = container.querySelector("#epreuves");
    expect(anchor).toHaveClass("scroll-mt-20");
    expect(within(anchor as HTMLElement).getByRole("heading", { name: "Toutes les épreuves" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /^Format favori/ })).not.toBeInTheDocument();
  });

  it("leaves « Meilleur classement » inert without a ranked result", async () => {
    await renderAthlete([part({ id: 1 }), part({ id: 2 }), part({ id: 3 })]);

    expect(screen.queryByRole("link", { name: /^Meilleur classement/ })).not.toBeInTheDocument();
    expect(screen.getByText("Meilleur classement")).toBeInTheDocument();
  });
});

describe("AthletePage: season validation panel stays out of the header (#927)", () => {
  it("renders the season validation card below the header, not in its actions slot", async () => {
    sessionCourante.data = { permissions: ["athletes:season_validate"] };
    quotaCourant.data = { validated_count: 2, has_volunteer_action: false, season_validated: false };
    await renderAthlete([part({ id: 1, rank_overall: 12 })]);

    const bouton = await screen.findByRole("button", { name: "Valider la saison" });
    const titre = screen.getByRole("heading", { level: 1, name: "Jean DUPONT" });
    const entete = titre.closest(".mb-7");
    expect(entete).not.toBeNull();
    expect(entete).not.toContainElement(bouton);
  });
});

describe("AthletePage — l'en-tête identifie l'athlète (PROF-5, #488)", () => {
  it("affiche le club en surtitre, le genre et la catégorie en pastilles", async () => {
    // Un club distinct de « TCN » : la valeur voyage aussi dans la
    // participation, et on veut viser le surtitre sans ambiguïté.
    getAthlete.mockResolvedValue({
      challenges: [],
      public_page: NEUTRE,
      athlete: { ...ATHLETE, club: "Triathlon Club Nantais" },
      participations: [part({ id: 1, rank_overall: 12, category: "V2H" })],
    });
    renderPage(await AthletePage({ params: Promise.resolve({ id: "7" }) }));

    expect(screen.getByText("Triathlon Club Nantais")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Jean DUPONT" })).toBeInTheDocument();
    // Les pastilles rendent `<span>{label}</span>{valeur}` : on vise le
    // contenu du chip, pas un nœud texte isolé — « M » vaut aussi pour le
    // jeton de discipline de la tuile « Discipline » juste en dessous.
    expect(screen.getByText("Catégorie").parentElement).toHaveTextContent("V2H");
    expect(screen.getByText("Genre").parentElement).toHaveTextContent("M");
  });

  // `/club/athletes` est réservé à `pages:preview` (#811) : le retour vise
  // l'espace club, accessible à tout visiteur de la fiche (#925).
  it("offre un retour vers l'espace club, jamais vers /club/athletes", async () => {
    const { container } = await renderAthlete([part({ id: 1, rank_overall: 12 })]);

    expect(screen.getByRole("link", { name: /Espace club/ })).toHaveAttribute("href", "/club");
    expect(container.querySelector('a[href^="/club/athletes"]')).toBeNull();
  });

  it("retombe sur « Résultats enregistrés » quand l'athlète n'a pas de club", async () => {
    getAthlete.mockResolvedValue({
      challenges: [],
      public_page: NEUTRE,
      athlete: { ...ATHLETE, club: null },
      participations: [part({ id: 1, rank_overall: 12 })],
    });
    renderPage(await AthletePage({ params: Promise.resolve({ id: "7" }) }));

    expect(screen.getByText("Résultats enregistrés")).toBeInTheDocument();
  });

  it("omet la pastille de catégorie quand aucune participation n'en porte", async () => {
    await renderAthlete([part({ id: 1, rank_overall: 12 })]);

    expect(screen.queryByText("Catégorie")).not.toBeInTheDocument();
    // Le genre, lui, vient de l'athlète et reste affiché.
    expect(screen.getByText("Genre").parentElement).toHaveTextContent("M");
  });

  // #488, revue UI/UX : l'année de relevé était en `title`, sur un `<span>`
  // non focusable — inaccessible au clavier et au tactile. Elle s'écrit
  // désormais dans la pastille elle-même, aucun `title` ne subsiste.
  it("écrit l'année de relevé dans la pastille de catégorie, sans `title`", async () => {
    await renderAthlete([
      part({
        id: 1,
        rank_overall: 12,
        category: "V2",
        course: { event_date: "2021-06-10" } as Participation["course"],
      }),
    ]);

    const pastille = screen.getByText("Catégorie").parentElement as HTMLElement;
    expect(pastille).toHaveTextContent("V2 (2021)");
    expect(pastille).not.toHaveAttribute("title");
  });

  it("rend la seule catégorie, sans parenthèses, quand l'année est inconnue", async () => {
    await renderAthlete([
      part({
        id: 1,
        rank_overall: 12,
        category: "V2",
        course: { event_date: null } as unknown as Participation["course"],
      }),
    ]);

    const pastille = screen.getByText("Catégorie").parentElement as HTMLElement;
    expect(pastille).toHaveTextContent("V2");
    expect(pastille).not.toHaveTextContent("(");
  });
});

describe("AthletePage: claimed athlete badge (#1693)", () => {
  async function renderClaimed(claimed: boolean) {
    getAthlete.mockResolvedValue({ athlete: { ...ATHLETE, gender: null }, participations: [], challenges: [], claimed, public_page: NEUTRE });
    renderPage(await AthletePage({ params: Promise.resolve({ id: "7" }) }));
  }

  it("shows a plain badge, outside the tab order, when a member account claims the page", async () => {
    await renderClaimed(true);

    const badge = screen.getByText("Fiche rattachée à l'athlète");
    expect(badge.closest("[tabindex]")).toBeNull();
    expect(badge).toHaveStyle({ fontWeight: "600" });
  });

  it("shows no badge on an unclaimed page", async () => {
    await renderClaimed(false);

    expect(screen.queryByText("Fiche rattachée à l'athlète")).not.toBeInTheDocument();
  });
});

// --- Répartition par saison : couleurs et légende (#655, #656) ---

describe("AthletePage — répartition par saison, couleurs et légende (#655, #656)", () => {
  it("distingue les jetons de format par une couleur différente, pas une teinte unique pour toutes les barres (#655)", async () => {
    const { getByTestId } = await renderAthlete([
      part({
        id: 1,
        rank_overall: 12,
        course: {
          id: 1,
          name: "Course 1",
          event_date: "2026-05-16",
          event_type: "triathlon-m",
          provider: "manuel",
          source_url: "",
          is_relay: false,
        },
      }),
      part({
        id: 2,
        rank_overall: 20,
        course: {
          id: 2,
          name: "Course 2",
          event_date: "2026-05-20",
          event_type: "triathlon-s",
          provider: "manuel",
          source_url: "",
          is_relay: false,
        },
      }),
    ]);

    const section = getByTestId("repartition-saison");
    const bars = [...section.querySelectorAll("[data-bar]")] as HTMLElement[];
    expect(bars).toHaveLength(2);
    // Avant #655, `colorer` n'était jamais passé : les deux barres partageaient
    // exactement `var(--accent-ink)`, quel que soit le jeton de format.
    expect(bars[0].style.background).not.toBe(bars[1].style.background);
    expect(bars[0].style.background).not.toBe("var(--accent-ink)");
    expect(bars[1].style.background).not.toBe("var(--accent-ink)");
  });

  it("affiche une légende qui associe chaque jeton de format affiché à sa couleur (#656)", async () => {
    const { getByTestId } = await renderAthlete([
      part({
        id: 1,
        rank_overall: 12,
        course: {
          id: 1,
          name: "Course 1",
          event_date: "2026-05-16",
          event_type: "triathlon-m",
          provider: "manuel",
          source_url: "",
          is_relay: false,
        },
      }),
      part({
        id: 2,
        rank_overall: 20,
        course: {
          id: 2,
          name: "Course 2",
          event_date: "2026-05-20",
          event_type: "triathlon-s",
          provider: "manuel",
          source_url: "",
          is_relay: false,
        },
      }),
    ]);

    const section = getByTestId("repartition-saison");
    const legende = within(section).getByTestId("legende-format");
    expect(legende).toHaveTextContent("M");
    expect(legende).toHaveTextContent("S");
  });
});

describe("AthletePage — absence et panne du backend (#923)", () => {
  const rendre = () => AthletePage({ params: Promise.resolve({ id: "7" }) });

  it("traite un identifiant non numérique comme une fiche introuvable, sans appeler l'API", async () => {
    await expect(AthletePage({ params: Promise.resolve({ id: "abc" }) })).rejects.toThrow();
    expect(notFound).toHaveBeenCalled();
    expect(getAthlete).not.toHaveBeenCalled();
  });

  it("traite un 404 de l'API comme une fiche introuvable", async () => {
    getAthlete.mockRejectedValue(new ApiError(404, "Athlète introuvable"));

    await expect(rendre()).rejects.toThrow();
    expect(notFound).toHaveBeenCalled();
  });

  it("laisse remonter un 500 sans le déguiser en fiche introuvable", async () => {
    const panne = new ApiError(500, "Boum");
    getAthlete.mockRejectedValue(panne);

    await expect(rendre()).rejects.toBe(panne);
    expect(notFound).not.toHaveBeenCalled();
  });

  it("laisse remonter une erreur réseau sans appeler notFound", async () => {
    const coupure = new TypeError("fetch failed");
    getAthlete.mockRejectedValue(coupure);

    await expect(rendre()).rejects.toBe(coupure);
    expect(notFound).not.toHaveBeenCalled();
  });
});

describe("AthletePage: public page settings (#1692)", () => {
  const six = [1, 2, 3, 4, 5, 6].map((id) => part({ id, rank_overall: id }));
  async function rendre(public_page: object) {
    getAthlete.mockResolvedValue({ athlete: ATHLETE, participations: six, challenges: [], claimed: true, public_page: { ...NEUTRE, ...public_page } });
    return renderPage(await AthletePage({ params: Promise.resolve({ id: "7" }) }));
  }

  it("shows every block on a neutral page", async () => {
    await rendre({});
    expect(screen.getByText("Meilleurs temps")).toBeInTheDocument();
    expect(screen.getByText("Progression")).toBeInTheDocument();
    expect(screen.getByTestId("repartition-saison")).toBeInTheDocument();
    expect(screen.queryByText("Résultat épinglé")).not.toBeInTheDocument();
    expect(screen.queryByText("Objectif de la saison")).not.toBeInTheDocument();
  });

  it("removes only the best times block when hidden", async () => {
    const { container } = await rendre({ hidden: ["best_times"] });
    expect(container.innerHTML).not.toContain("Meilleurs temps");
    expect(screen.getByText("Progression")).toBeInTheDocument();
  });

  it("removes only the progression card when hidden", async () => {
    await rendre({ hidden: ["progression"] });
    expect(screen.queryByText("Progression")).not.toBeInTheDocument();
    expect(screen.getByText("Meilleurs temps")).toBeInTheDocument();
    expect(screen.getByTestId("repartition-saison")).toBeInTheDocument();
  });

  it("removes the comparison chart when hidden", async () => {
    const avec = await rendre({});
    expect(screen.getByText("Comparer avec un coéquipier")).toBeInTheDocument();
    avec.unmount();
    await rendre({ hidden: ["comparison"] });
    expect(screen.queryByText("Comparer avec un coéquipier")).not.toBeInTheDocument();
  });

  it("shows links and the pinned result", async () => {
    await rendre({ links: [{ url: "https://strava.com/x", label: "Strava" }], pinned_participation_id: 3 });
    expect(screen.getByRole("link", { name: "Strava (nouvel onglet)" })).toHaveAttribute("rel", "noopener nofollow ugc");
    expect(screen.getByText("Résultat épinglé")).toBeInTheDocument();
  });

  it("renders nothing for a pin missing from the participations", async () => {
    await rendre({ pinned_participation_id: 999 });
    expect(screen.queryByText("Résultat épinglé")).not.toBeInTheDocument();
  });

  it("shows the public goal", async () => {
    const goal = { id: 1, season: 2026, kind: "count", event_type: null, target: 3, best_time: null, count: 1,
      reached: false, course_id: null, race_name: null, race_date: null, major: false, public: true, outcome: "upcoming" };
    await rendre({ goal });
    expect(screen.getByText("3 épreuves")).toBeInTheDocument();
  });
});
