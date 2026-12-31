import { QueryClient, QueryClientProvider, focusManager } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi, beforeEach, onTestFinished } from "vitest";
import type { CourseBrief, CourseSource, SessionUser } from "@/lib/types";

const {
  listCourses,
  countCourses,
  setCourseReliability,
  getSession,
  getCourseSources,
  deleteCourseSource,
  rescrapeEventStream,
} = vi.hoisted(() => ({
  listCourses: vi.fn(),
  countCourses: vi.fn(),
  setCourseReliability: vi.fn(),
  getSession: vi.fn(),
  getCourseSources: vi.fn(),
  deleteCourseSource: vi.fn(),
  rescrapeEventStream: vi.fn(),
}));

const { toastWarning } = vi.hoisted(() => ({ toastWarning: vi.fn() }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: toastWarning } }));

const push = vi.fn();
const replace = vi.fn();

vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return {
    ...original,
    apiClient: {
      listCourses,
      countCourses,
      setCourseReliability,
      getSession,
      getCourseSources,
      deleteCourseSource,
    },
  };
});

vi.mock("@/lib/api/sse", () => ({ rescrapeEventStream }));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace, refresh: vi.fn() }),
  usePathname: () => "/admin/quality",
}));

import { QualityQueueTable } from "./QualityQueueTable";
import { rendreAvecRelanceSuspendue } from "@/test/requete-suspendue";

const AVEC_POUVOIR: SessionUser = {
  id: 1,
  email: "validateur@exemple.fr",
  permissions: ["quality:override"],
  roles: [],
  created_at: "2026-01-01T00:00:00Z",
} as unknown as SessionUser;

const SANS_POUVOIR: SessionUser = { ...AVEC_POUVOIR, permissions: [] } as SessionUser;

const AVEC_RESCRAPE: SessionUser = {
  ...AVEC_POUVOIR,
  permissions: ["quality:override", "courses:sources"],
} as SessionUser;

const VERTOU: CourseBrief = {
  id: 7,
  name: "Triathlon de Vertou",
  event_date: "2026-06-13",
  event_type: "triathlon-s",
  provider: "klikego",
  source_url: "https://klikego.com/x",
  is_relay: false,
  is_reliable: false,
  quality_issues: { rank_gap: 3 },
};

const CARNAC: CourseBrief = {
  ...VERTOU,
  id: 8,
  name: "Triathlon de Carnac",
  event_date: "2026-05-02",
  quality_issues: { duplicate_bib: 2 },
};

/** Même patron que `CourseSourcesPanel.test.tsx` : un flux SSE contrôlé à la
 * main, libéré au moment choisi par le test. */
function fluxControle(fin: object) {
  let liberer: () => void;
  const porte = new Promise<void>((resolve) => {
    liberer = resolve;
  });
  async function* generateur() {
    yield { phase: "saving", total: 10, imported: 2, updated: 1, skipped: 0, progress: 3 };
    await porte;
    yield fin;
  }
  return { generateur: generateur(), liberer: () => liberer() };
}

function rendre(props: Parameters<typeof QualityQueueTable>[0] = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <QualityQueueTable {...props} />
    </QueryClientProvider>,
  );
}

const DEUX_SOURCES: CourseSource[] = [
  { id: 1, url: "https://klikego.com/x", provider: "klikego", is_active: true, last_scraped_at: null },
  { id: 2, url: "https://breizhchrono.com/x", provider: "breizhchrono", is_active: false, last_scraped_at: null },
];

beforeEach(() => {
  push.mockReset();
  replace.mockReset();
  listCourses.mockReset();
  countCourses.mockReset();
  setCourseReliability.mockReset();
  getSession.mockReset();
  getCourseSources.mockReset();
  deleteCourseSource.mockReset();
  listCourses.mockResolvedValue([VERTOU, CARNAC]);
  countCourses.mockResolvedValue({ total: 2 });
  getSession.mockResolvedValue(AVEC_POUVOIR);
  getCourseSources.mockResolvedValue(DEUX_SOURCES);
  setCourseReliability.mockResolvedValue({
    id: 7,
    is_reliable: true,
    is_reliable_computed: false,
    reliability_override: true,
    quality_issues: { rank_gap: 3 },
  });
});

describe("QualityQueueTable", () => {
  it("ne prend pas une relance suspendue pour une file vide (#1294)", async () => {
    listCourses.mockRejectedValue(new Error("Service indisponible"));

    await rendreAvecRelanceSuspendue(<QualityQueueTable />, ["admin-courses"]);

    expect(screen.queryByText(/aucune épreuve à revalider/i)).not.toBeInTheDocument();
  });

  it("lists by default only the courses its badge counts (#1232)", async () => {
    rendre();

    await waitFor(() =>
      expect(listCourses).toHaveBeenCalledWith(expect.objectContaining({ awaiting_review: true })),
    );
    expect(countCourses).toHaveBeenCalledWith(expect.objectContaining({ awaiting_review: true }));
    expect(listCourses).not.toHaveBeenCalledWith(expect.objectContaining({ unreliable: true }));
  });

  it("the toggle also shows the courses already judged doubtful (#1232)", async () => {
    rendre({ includeJudged: true, filtres: { name: "Vertou" } });

    await waitFor(() =>
      expect(listCourses).toHaveBeenCalledWith(expect.objectContaining({ unreliable: true })),
    );
    expect(listCourses).not.toHaveBeenCalledWith(expect.objectContaining({ awaiting_review: true }));
    const bascule = screen.getByRole("checkbox", { name: "Voir aussi les épreuves déjà jugées" });
    expect(bascule).toBeChecked();

    await userEvent.click(bascule);

    expect(push).toHaveBeenCalledWith("/admin/quality?name=Vertou");
  });

  it("returns to the last page when the last row of the last one is gone (#1974)", async () => {
    listCourses.mockResolvedValue([]);
    countCourses.mockResolvedValue({ total: 40 });
    rendre({ page: 3, filtres: { name: "Vertou" }, includeJudged: true });

    await waitFor(() =>
      expect(replace).toHaveBeenCalledWith("/admin/quality?name=Vertou&jugees=1&page=2"),
    );
    expect(screen.queryByText(/aucun résultat|aucune épreuve à revalider/i)).not.toBeInTheDocument();
  });

  it("leaves the empty page even when the total cannot be read (#1974)", async () => {
    listCourses.mockResolvedValue([]);
    countCourses.mockRejectedValue(new Error("panne"));
    rendre({ page: 9 });

    await waitFor(() => expect(replace).toHaveBeenCalledWith("/admin/quality"));
  });

  it("turning the toggle on keeps the filters and goes back to page 1 (#1232)", async () => {
    rendre({ page: 3, filtres: { name: "Vertou" } });

    await userEvent.click(
      await screen.findByRole("checkbox", { name: "Voir aussi les épreuves déjà jugées" }),
    );

    expect(push).toHaveBeenCalledWith("/admin/quality?name=Vertou&jugees=1");
  });

  it("affiche les anomalies de chaque épreuve en libellés lisibles (AC2)", async () => {
    rendre();

    expect(await screen.findByText(/3 trous dans le classement/i)).toBeInTheDocument();
    expect(screen.getByText(/2 dossards en doublon/i)).toBeInTheDocument();
  });

  it("le nom de l'épreuve est un lien vers sa page publique (#719)", async () => {
    rendre();

    const lien = await screen.findByRole("link", { name: "Triathlon de Vertou" });
    expect(lien).toHaveAttribute("href", "/courses/7");
    expect(lien).toHaveClass("@max-[30rem]:py-1");
  });

  it("« Marquer fiable » envoie le verdict favorable (AC4)", async () => {
    rendre();
    const ligne = (await screen.findByText("Triathlon de Vertou")).closest("tr")!;

    await userEvent.click(within(ligne).getByRole("button", { name: /^marquer fiable$/i }));
    const modale = await screen.findByRole("dialog");
    await userEvent.click(within(modale).getByRole("button", { name: /^marquer fiable$/i }));

    await waitFor(() =>
      expect(setCourseReliability).toHaveBeenCalledWith(
        7,
        expect.objectContaining({ reliability_override: true }),
      ),
    );
  });

  it("n'offre aucun geste de verdict sans le pouvoir", async () => {
    getSession.mockResolvedValue(SANS_POUVOIR);
    rendre();

    await screen.findByText("Triathlon de Vertou");
    expect(screen.queryByRole("button", { name: /^marquer fiable$/i })).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /marquer douteuse/i }),
    ).not.toBeInTheDocument();
  });

  it("le filtre par anomalie restreint les lignes affichées", async () => {
    rendre();
    await screen.findByText("Triathlon de Vertou");

    await userEvent.click(screen.getByRole("combobox", { name: /anomalie/i }));
    await userEvent.click(await screen.findByRole("option", { name: "Trous dans le classement" }));

    expect(screen.getByText("Triathlon de Vertou")).toBeInTheDocument();
    expect(screen.queryByText("Triathlon de Carnac")).not.toBeInTheDocument();
  });

  it("distingue la file vide du filtre qui vide la page (AC…)", async () => {
    // Le filtre d'anomalie agit côté client, sur la page affichée (limite
    // assumée) : un code qui matchait sur la page 1 peut ne plus matcher sur
    // la page 2, sans que la file soit vide pour autant — deux messages
    // différents, pas le même.
    listCourses.mockImplementation((opts: { page?: number } = {}) =>
      Promise.resolve(opts.page === 2 ? [CARNAC] : [VERTOU, CARNAC]),
    );
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { rerender } = render(
      <QueryClientProvider client={client}>
        <QualityQueueTable />
      </QueryClientProvider>,
    );

    await screen.findByText("Triathlon de Vertou");
    await userEvent.click(screen.getByRole("combobox", { name: /anomalie/i }));
    await userEvent.click(await screen.findByRole("option", { name: "Trous dans le classement" }));
    expect(screen.getByText("Triathlon de Vertou")).toBeInTheDocument();
    expect(screen.queryByText("Triathlon de Carnac")).not.toBeInTheDocument();

    rerender(
      <QueryClientProvider client={client}>
        <QualityQueueTable page={2} />
      </QueryClientProvider>,
    );

    expect(
      await screen.findByText(/aucune épreuve ne porte cette anomalie sur cette page/i),
    ).toBeInTheDocument();
    expect(screen.queryByText(/aucune épreuve à revalider/i)).not.toBeInTheDocument();
  });

  it("annonce une file vide sans faire disparaître ses filtres", async () => {
    listCourses.mockResolvedValue([]);
    countCourses.mockResolvedValue({ total: 0 });
    rendre();

    expect(await screen.findByText(/aucune épreuve à revalider/i)).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: /anomalie/i })).toBeInTheDocument();
  });

  it("distingue la file vide d'un filtre par nom sans correspondance", async () => {
    listCourses.mockResolvedValue([]);
    countCourses.mockResolvedValue({ total: 0 });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <QualityQueueTable filtres={{ name: "vertou" }} />
      </QueryClientProvider>,
    );

    expect(await screen.findByText(/aucun résultat/i)).toBeInTheDocument();
    expect(screen.queryByText("Aucune épreuve à revalider")).not.toBeInTheDocument();
  });

  it("affiche l'identifiant de chaque épreuve (#1215)", async () => {
    rendre();

    expect(await screen.findByText("n° 7")).toBeInTheDocument();
  });

  it("recherche une épreuve par son identifiant (#1215)", async () => {
    rendre();
    await screen.findByText("Triathlon de Vertou");

    await userEvent.type(screen.getByLabelText("ID", { exact: true }), "1108{Enter}");

    expect(push).toHaveBeenCalledWith(expect.stringContaining("id=1108"));
  });

  it("le filtre par date part dans la requête (#119)", async () => {
    rendre();
    await screen.findByText("Triathlon de Vertou");

    fireEvent.change(screen.getByLabelText(/^du$/i), { target: { value: "2026-05-01" } });
    await userEvent.click(screen.getByRole("button", { name: /^filtrer$/i }));

    expect(push).toHaveBeenCalledWith(
      expect.stringContaining("date_from=2026-05-01"),
    );
  });

  it("« Entrée » applique les filtres, sans attendre le clic (constat 7)", async () => {
    rendre();
    await screen.findByText("Triathlon de Vertou");

    await userEvent.type(screen.getByLabelText(/nom de l'épreuve/i), "Vertou{Enter}");

    expect(push).toHaveBeenCalledWith(expect.stringContaining("name=Vertou"));
  });

  it("« Réinitialiser », visible dès qu'un filtre est actif, le vide", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <QualityQueueTable filtres={{ name: "vertou" }} />
      </QueryClientProvider>,
    );
    await screen.findByText("Triathlon de Vertou");

    await userEvent.click(screen.getByRole("button", { name: /réinitialiser/i }));

    expect(push).toHaveBeenCalledWith("/admin/quality");
  });

  it("le re-scrape recharge la file en fin de flux, la ligne ne reste pas avec ses anciennes anomalies", async () => {
    getSession.mockResolvedValue(AVEC_RESCRAPE);
    const { generateur, liberer } = fluxControle({
      phase: "done", total: 10, imported: 1, updated: 9, skipped: 0,
      reconciled: 0, orphans_removed: 0,
    });
    rescrapeEventStream.mockReturnValue(generateur);
    const user = userEvent.setup();
    rendre();
    const ligne = (await screen.findByText("Triathlon de Vertou")).closest("tr")!;
    expect(listCourses).toHaveBeenCalledTimes(1);

    await user.click(within(ligne).getByRole("button", { name: /relire la source/i }));
    liberer();

    await waitFor(() => expect(listCourses.mock.calls.length).toBeGreaterThan(1));
  });

  it("signale les manches en échec du re-scrape de ligne (#1895)", async () => {
    getSession.mockResolvedValue(AVEC_RESCRAPE);
    const { generateur, liberer } = fluxControle({
      phase: "done", total: 10, imported: 1, updated: 9, skipped: 0,
      reconciled: 0, orphans_removed: 0, failures: [{ heat_slug: "xs-relais", reason: "503" }],
    });
    rescrapeEventStream.mockReturnValue(generateur);
    const user = userEvent.setup();
    rendre();
    const ligne = (await screen.findByText("Triathlon de Vertou")).closest("tr")!;

    await user.click(within(ligne).getByRole("button", { name: /relire la source/i }));
    liberer();

    await waitFor(() => expect(toastWarning).toHaveBeenCalledWith(expect.stringContaining("(xs-relais)")));
  });

  it("ne montre la progression que sur la ligne dont le re-scrape est en cours", async () => {
    getSession.mockResolvedValue(AVEC_RESCRAPE);
    const { generateur, liberer } = fluxControle({
      phase: "done", total: 10, imported: 1, updated: 9, skipped: 0,
      reconciled: 0, orphans_removed: 0,
    });
    rescrapeEventStream.mockReturnValue(generateur);
    const user = userEvent.setup();
    rendre();
    const ligneVertou = (await screen.findByText("Triathlon de Vertou")).closest("tr")!;
    const ligneCarnac = screen.getByText("Triathlon de Carnac").closest("tr")!;

    await user.click(within(ligneVertou).getByRole("button", { name: /relire la source/i }));

    expect(
      await within(ligneVertou).findByRole("button", { name: /relecture en cours/i }),
    ).toBeInTheDocument();
    // L'autre ligne reste identifiable par son propre nom, sans revendiquer
    // « en cours » — et le hook n'étant pas multi-lignes, elle reste
    // désactivée le temps du flux (réserve documentée dans le rapport final).
    expect(
      within(ligneCarnac).getByRole("button", { name: /relire la source de triathlon de carnac/i }),
    ).toBeDisabled();

    liberer();
    await waitFor(() =>
      expect(
        within(ligneVertou).queryByRole("button", { name: /relecture en cours/i }),
      ).not.toBeInTheDocument(),
    );
  });

  it("says the reread scope once for the whole table, tied to every row button", async () => {
    getSession.mockResolvedValue(AVEC_RESCRAPE);
    rendre();
    await screen.findByText("Triathlon de Vertou");

    const boutons = await screen.findAllByRole("button", { name: /^Relire la source de / });
    expect(screen.getAllByText(/relit toute la source/i)).toHaveLength(1);
    for (const bouton of boutons) {
      expect(bouton).toHaveAccessibleDescription(/relit toute la source/i);
      expect(bouton).toHaveAttribute("title", "Relire la source");
    }
  });

  it("annonce la progression du re-scrape dans une région live (constat 9)", async () => {
    getSession.mockResolvedValue(AVEC_RESCRAPE);
    const { generateur, liberer } = fluxControle({
      phase: "done", total: 10, imported: 1, updated: 9, skipped: 0,
      reconciled: 0, orphans_removed: 0,
    });
    rescrapeEventStream.mockReturnValue(generateur);
    const user = userEvent.setup();
    rendre();
    const ligne = (await screen.findByText("Triathlon de Vertou")).closest("tr")!;

    await user.click(within(ligne).getByRole("button", { name: /relire la source/i }));

    expect(await screen.findByRole("status")).toHaveTextContent(
      /relecture de la source de triathlon de vertou.*3 sur 10 résultats/i,
    );

    liberer();
    // Montée en permanence (une région live insérée déjà remplie n'est pas
    // annoncée par plusieurs lecteurs d'écran) : au repos, elle reste dans le
    // DOM, vidée plutôt que retirée.
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent(""));
  });

  it("le filtre qui vide la page affichée n'emmure pas la pagination (régression)", async () => {
    // La page contient des lignes, le filtre d'anomalie n'en retient aucune,
    // mais `comptage.total` — non affecté par ce filtre client — porte
    // toujours plusieurs pages : le bouton « Suivant › » doit rester
    // atteignable, faute de quoi le seul moyen de sortir de cet état serait
    // de relâcher le filtre.
    listCourses.mockImplementation((opts: { page?: number } = {}) =>
      Promise.resolve(opts.page === 2 ? [CARNAC] : [VERTOU, CARNAC]),
    );
    countCourses.mockResolvedValue({ total: 45 });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { rerender } = render(
      <QueryClientProvider client={client}>
        <QualityQueueTable />
      </QueryClientProvider>,
    );
    await screen.findByText("Triathlon de Vertou");

    await userEvent.click(screen.getByRole("combobox", { name: /anomalie/i }));
    await userEvent.click(await screen.findByRole("option", { name: "Trous dans le classement" }));

    rerender(
      <QueryClientProvider client={client}>
        <QualityQueueTable page={2} />
      </QueryClientProvider>,
    );

    expect(
      await screen.findByText(/aucune épreuve ne porte cette anomalie sur cette page/i),
    ).toBeInTheDocument();
    const suivant = screen.getByRole("button", { name: /suivant/i });
    expect(suivant).toBeInTheDocument();
    expect(suivant).toBeEnabled();
  });

  // --- Sources d'une épreuve, dépliées dans la file (#739) --------------------

  it("ne charge les sources qu'au dépliage, pas au chargement de la file", async () => {
    rendre();
    await screen.findByText("Triathlon de Vertou");

    expect(getCourseSources).not.toHaveBeenCalled();
  });

  it("un chevron déplie les sources de l'épreuve, chargées à la demande", async () => {
    const user = userEvent.setup();
    rendre();
    await screen.findByText("Triathlon de Vertou");

    await user.click(screen.getByRole("button", { name: /afficher les sources.*vertou/i }));

    await waitFor(() => expect(getCourseSources).toHaveBeenCalledWith(7));
    expect(await screen.findByText("Breizh Chrono")).toBeInTheDocument();
  });

  it("ne prend pas une relance suspendue des sources pour une épreuve sans source (#1294)", async () => {
    focusManager.setFocused(false);
    onTestFinished(() => focusManager.setFocused(undefined));
    getCourseSources.mockRejectedValue(new Error("Service indisponible"));
    const client = new QueryClient({ defaultOptions: { queries: { retry: 1, retryDelay: 0 } } });
    // Exécuté avant le retour du focus : voir `rendreAvecRelanceSuspendue`.
    onTestFinished(() => client.clear());
    const user = userEvent.setup();
    render(
      <QueryClientProvider client={client}>
        <QualityQueueTable />
      </QueryClientProvider>,
    );
    await screen.findByText("Triathlon de Vertou");

    await user.click(screen.getByRole("button", { name: /afficher les sources.*vertou/i }));

    await waitFor(() =>
      expect(client.getQueryCache().find({ queryKey: ["course-sources", 7] })?.state.fetchStatus).toBe(
        "paused",
      ),
    );
    expect(screen.queryByText(/aucune source enregistrée/i)).not.toBeInTheDocument();
  });

  it("replier masque à nouveau les sources", async () => {
    const user = userEvent.setup();
    rendre();
    await screen.findByText("Triathlon de Vertou");

    await user.click(screen.getByRole("button", { name: /afficher les sources.*vertou/i }));
    await screen.findByText("Breizh Chrono");
    await user.click(screen.getByRole("button", { name: /masquer les sources.*vertou/i }));

    expect(screen.queryByText("Breizh Chrono")).not.toBeInTheDocument();
  });

  it("propose « Supprimer » sur la source passive dans la ligne dépliée", async () => {
    getSession.mockResolvedValue(AVEC_RESCRAPE);
    const user = userEvent.setup();
    rendre();
    await screen.findByText("Triathlon de Vertou");

    await user.click(screen.getByRole("button", { name: /afficher les sources.*vertou/i }));

    expect(
      await screen.findByRole("button", { name: /supprimer.*breizh chrono/i }),
    ).toBeInTheDocument();
  });

  it("déplier une autre ligne ne touche pas la première", async () => {
    const user = userEvent.setup();
    rendre();
    await screen.findByText("Triathlon de Vertou");

    await user.click(screen.getByRole("button", { name: /afficher les sources.*vertou/i }));
    await screen.findByText("Breizh Chrono");
    await user.click(screen.getByRole("button", { name: /afficher les sources.*carnac/i }));

    // Deux lignes dépliées à la fois : une seconde requête, pas un remplacement.
    await waitFor(() => expect(getCourseSources).toHaveBeenCalledWith(8));
    expect(screen.getAllByText("Breizh Chrono")).toHaveLength(2);
  });

  it("un re-scrape depuis la ligne dépliée recharge la file et les sources (#948)", async () => {
    getSession.mockResolvedValue(AVEC_RESCRAPE);
    async function* flux() {
      yield {
        phase: "done", total: 1, imported: 1, updated: 0, skipped: 0,
        reconciled: 0, orphans_removed: 0,
      };
    }
    rescrapeEventStream.mockReturnValue(flux());
    const user = userEvent.setup();
    rendre();
    await screen.findByText("Triathlon de Vertou");
    await user.click(screen.getByRole("button", { name: /afficher les sources.*vertou/i }));
    await screen.findByText("Breizh Chrono");
    expect(listCourses).toHaveBeenCalledTimes(1);
    expect(getCourseSources).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: "Relire la source" }));

    await waitFor(() => expect(listCourses.mock.calls.length).toBeGreaterThan(1));
    await waitFor(() => expect(getCourseSources.mock.calls.length).toBeGreaterThan(1));
  });

  it("labels the edit button on a phone and leaves nested source tables unbroken (#2046)", async () => {
    getSession.mockResolvedValue({ ...AVEC_POUVOIR, permissions: ["courses:write"] });
    rendre();

    const edit = await screen.findByRole("button", { name: "Éditer Triathlon de Vertou" });
    expect(within(edit).getByText("Éditer")).toHaveClass("@min-[30rem]:hidden");
    await userEvent.click(screen.getByRole("button", { name: /Afficher les sources — Triathlon de Vertou/ }));
    const detail = screen.getAllByRole("cell").find((cell) => cell.getAttribute("colspan") === "5")!;
    expect(detail.className).toContain("@max-[30rem]:wrap-normal!");
  });

  it("keeps focus in the queue after a verdict empties page 2 (#2048)", async () => {
    listCourses.mockResolvedValueOnce([VERTOU]).mockResolvedValue([]);
    countCourses.mockResolvedValueOnce({ total: 51 }).mockResolvedValue({ total: 50 });
    rendre({ page: 2 });

    await userEvent.click(await screen.findByRole("button", { name: "Marquer fiable" }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Marquer fiable" }));

    await waitFor(() => expect(replace).toHaveBeenCalledWith("/admin/quality"));
    expect(screen.getByRole("group", { name: "File de revalidation" })).toHaveFocus();
  });

  it("keeps focus in the queue after a verdict removes the row (#2048)", async () => {
    listCourses.mockResolvedValueOnce([VERTOU, CARNAC]).mockResolvedValue([CARNAC]);
    rendre();
    const ligne = (await screen.findByText("Triathlon de Vertou")).closest("tr")!;

    await userEvent.click(within(ligne).getByRole("button", { name: /^marquer fiable$/i }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: /^marquer fiable$/i }));

    await waitFor(() => expect(screen.queryByText("Triathlon de Vertou")).not.toBeInTheDocument());
    await waitFor(() => expect(screen.getByRole("group", { name: "File de revalidation" })).toHaveFocus());
  });

  it("shows only the name filter on a phone, the others behind a button (#2046)", async () => {
    rendre();

    const more = await screen.findByRole("button", { name: "Plus de filtres" });
    expect(more.className).toContain("sm:hidden");
    expect(more).toHaveAttribute("aria-expanded", "false");
    for (const id of ["filtre-id-repliable", "filtres-secondaires"]) {
      expect(document.getElementById(id)!.className).toContain("hidden");
    }
    await userEvent.click(more);
    expect(more).toHaveAttribute("aria-expanded", "true");
  });

  it("opens the collapsed filters on arrival when one is active (#2046)", async () => {
    rendre({ filtres: { id: "7", date_from: "2026-01-01" } });

    const less = await screen.findByRole("button", { name: "Moins de filtres" });
    expect(less).toHaveAttribute("aria-expanded", "true");
    await userEvent.click(less);
    expect(screen.getByRole("button", { name: "Plus de filtres (2 actifs)" })).toBeInTheDocument();
  });

  it("turns each row into a card on a phone, keeping the table roles (#2046)", async () => {
    rendre();

    const table = await screen.findByRole("table");
    expect(table).toHaveClass("@max-[30rem]:block");
    expect(table.closest('[class~="@container"]')).not.toBeNull();
    expect(table).toHaveAttribute("role", "table");
    expect(within(table).getAllByRole("columnheader")).toHaveLength(5);
    expect(within(table).getAllByRole("cell")).toHaveLength(10);
  });
});

describe("QualityQueueTable — labels on phones (#2282)", () => {
  it.each([
    ["Marquer douteuse — Triathlon de Vertou", "Marquer douteuse"],
    ["Revenir à l'avis calculé — Triathlon de Vertou", "Revenir à l'avis calculé"],
    ["Relire la source de Triathlon de Vertou", "Relire la source"],
    ["Éditer Triathlon de Vertou", "Éditer"],
  ])("gives « %s » a visible text that fits", async (name, text) => {
    getSession.mockResolvedValue({
      ...AVEC_POUVOIR,
      permissions: ["quality:override", "courses:sources", "courses:write"],
    });
    rendre();

    const button = await screen.findByRole("button", { name });
    expect(within(button).getByText(text)).toHaveClass("@min-[30rem]:hidden");
    expect(button).toHaveClass("@max-[30rem]:min-w-fit", "@max-[30rem]:px-3");
  });
});
