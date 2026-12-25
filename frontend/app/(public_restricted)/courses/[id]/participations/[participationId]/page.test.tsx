import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, within } from "@testing-library/react";
import type { Participation } from "@/lib/types";

const getParticipation = vi.fn();
const getCourseSummary = vi.fn();
const getAthlete = vi.fn();
const notFound = vi.fn();

// Bouton client à session (#1371), éprouvé dans son propre test.
vi.mock("@/components/participations/ResultCardDownload", () => ({ ResultCardDownload: () => null }));
vi.mock("@/components/participations/ResultClaimAction", () => ({ ResultClaimAction: () => null }));
vi.mock("@/lib/api/server", () => ({
  apiServer: {
    getParticipation: (id: number) => getParticipation(id),
    getCourseSummary: (id: number) => getCourseSummary(id),
    getAthlete: (id: number) => getAthlete(id),
  },
}));

vi.mock("@/lib/api/client", () => ({
  ApiError: class ApiError extends Error {
    status: number;
    constructor(status: number, message: string) {
      super(message);
      this.status = status;
    }
  },
}));

// Recherche client (#1959), éprouvée dans son propre test.
vi.mock("@/components/participations/DuelPicker", () => ({
  DuelPicker: ({ children }: { children?: React.ReactNode }) => <div data-testid="duel">{children}</div>,
}));

// Le vrai `notFound()` interrompt le rendu en levant : un mock qui se contente
// d'enregistrer l'appel laisserait le composant continuer sur des données
// absentes et testerait un chemin qui n'existe pas en production.
vi.mock("next/navigation", () => ({
  notFound: () => {
    notFound();
    throw new Error("NEXT_HTTP_ERROR_FALLBACK;404");
  },
}));

import ParticipationDetailPage from "./page";

const ATHLETE = { id: 7, nom: "DUPONT", prenom: "Jean", gender: "M", club: "TCN" };

function participation(over: Partial<Participation> = {}): Participation {
  return {
    id: 42,
    athlete: ATHLETE,
    course: {
      id: 3,
      name: "Triathlon de Nantes",
      event_date: "2026-05-16",
      event_type: "triathlon-m",
      provider: "raceresult",
      source_url: "",
      is_relay: false,
    },
    club: "TCN",
    is_tcn: true,
    category: "V1H",
    bib_number: "56",
    rank_overall: 56,
    rank_category: 4,
    rank_gender: 41,
    total_time: "02:02:31",
    status: "finisher",
    is_relay: false,
    splits: { swim: "00:22:52", bike: "01:01:07", run: "00:33:45" },
    created_at: null,
    stats: null,
    ...over,
  };
}

async function renderPage(row: Participation | null, courseId = "3") {
  if (row === null) {
    const { ApiError } = await import("@/lib/api/client");
    getParticipation.mockRejectedValue(new ApiError(404, "not found"));
  }
  else getParticipation.mockResolvedValue(row);
  const ui = await ParticipationDetailPage({
    params: Promise.resolve({ id: courseId, participationId: "42" }),
  });
  return render(ui);
}

beforeEach(() => {
  vi.clearAllMocks();
  // Synthèse d'épreuve absente par défaut (#466, US2/US3) : les tests qui ne
  // portent pas sur l'histogramme n'ont pas à la configurer explicitement.
  getCourseSummary.mockResolvedValue(null);
  getAthlete.mockResolvedValue(fiche([]));
});

const STATS = {
  segments: ["swim", "bike", "run"],
  ranking_evolution: [
    { segment: "swim", scratch_position: 61, segment_position: 58 },
    { segment: "bike", scratch_position: 58, segment_position: 44 },
    { segment: "run", scratch_position: 56, segment_position: 63 },
  ],
  comparison: [{ position_label: "1er", rank: 1, percentages: { swim: 141.6, total: 128.0 } }],
  improvement: [{ segment: "bike", gains: { "0.5": 1, "1": 2, "2": 3, "5": 7, "10": 12, "25": 25 } }],
};

describe("ParticipationDetailPage", () => {
  it("propose un retour vers la course et vers les résultats de l'athlète", async () => {
    await renderPage(participation({ stats: STATS }));

    expect(screen.getByRole("link", { name: /retour à l'épreuve/i }).getAttribute("href")).toBe(
      "/courses/3",
    );
    expect(
      screen.getByRole("link", { name: /retour aux résultats de l'athlète/i }).getAttribute("href"),
    ).toBe("/athletes/7");
  });

  it("ouvre la page de la course depuis son nom", async () => {
    await renderPage(participation({ stats: STATS }));

    const titre = screen.getByRole("link", { name: "Triathlon de Nantes" });
    expect(titre.getAttribute("href")).toBe("/courses/3");
  });

  it("n'affiche pas d'action d'ajout de triathlon sur une page de résultat", async () => {
    await renderPage(participation({ stats: STATS }));

    expect(screen.queryByRole("link", { name: /ajouter un triathlon/i })).toBeNull();
  });

  it("garde les deux retours quand les statistiques sont indisponibles", async () => {
    await renderPage(participation({ stats: null }));

    expect(screen.getByRole("link", { name: /retour à l'épreuve/i }).getAttribute("href")).toBe(
      "/courses/3",
    );
  });

  it("rend l'état « comparaison indisponible » quand stats est null", async () => {
    await renderPage(participation({ stats: null }));

    expect(screen.getByText(/comparaison au classement indisponible/i)).toBeTruthy();
    expect(screen.getByText(/intégralité des résultats/i)).toBeTruthy();
  });

  it("affiche le résultat de l'athlète même quand les statistiques sont indisponibles (#462)", async () => {
    await renderPage(participation({ stats: null }));

    expect(screen.getByText("DUPONT Jean")).toBeTruthy();
    expect(screen.getByText("02:02:31")).toBeTruthy();
    expect(screen.getByText("56")).toBeTruthy();
  });

  it("ne garde qu'un seul niveau de titre h1 quand les statistiques sont indisponibles", async () => {
    await renderPage(participation({ stats: null }));

    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
  });

  it("propose un retour vers les résultats de l'athlète depuis l'état indisponible", async () => {
    await renderPage(participation({ stats: null }));

    const retour = screen.getByRole("link", { name: /résultats de l'athlète/i });
    expect(retour.getAttribute("href")).toBe("/athletes/7");
  });

  it("n'affiche aucun tableau ni graphique quand les statistiques sont indisponibles", async () => {
    await renderPage(participation({ stats: null }));

    expect(screen.queryByRole("table")).toBeNull();
    // Le graphique porte un rôle explicite ; les seuls SVG restants sont les
    // chevrons décoratifs des liens de retour.
    expect(screen.queryByRole("img", { name: /évolution de la position/i })).toBeNull();
  });

  it("traite comme introuvable une participation qui n'appartient pas à la course de l'URL", async () => {
    await expect(renderPage(participation({ stats: null }), "999")).rejects.toThrow();

    expect(notFound).toHaveBeenCalled();
  });

  it("traite comme introuvable une participation inexistante", async () => {
    await expect(renderPage(null)).rejects.toThrow();

    expect(notFound).toHaveBeenCalled();
  });

  it("affiche l'histogramme des temps avec le repère de l'athlète quand la synthèse est disponible (US2, #466)", async () => {
    getCourseSummary.mockResolvedValue({
      histogram: { bars: [2, 5, 3], start_sec: 0, bucket_sec: 1800 },
    });

    await renderPage(participation({ stats: null, total_time: "00:22:31" }));

    expect(
      screen.getByRole("img", { name: /distribution des temps.*le temps de l'athlète/is }),
    ).toBeTruthy();
    expect(screen.getByText(/par tranche de 30 minutes.*temps de l'athlète est repéré/)).toBeTruthy();
  });

  it("ne dit pas le temps repéré quand il tombe hors des tranches (#1586)", async () => {
    getCourseSummary.mockResolvedValue({
      histogram: { bars: [2, 5, 3], start_sec: 0, bucket_sec: 1800 },
    });

    await renderPage(participation({ stats: null, total_time: "05:00:00" }));

    expect(screen.getByText(/par tranche de 30 minutes/)).toBeTruthy();
    expect(screen.queryByText(/temps de l'athlète est repéré/)).toBeNull();
  });

  it("n'affiche pas de bloc histogramme quand la synthèse d'épreuve est indisponible", async () => {
    getCourseSummary.mockRejectedValue(
      new (await import("@/lib/api/client")).ApiError(404, "not found"),
    );

    await renderPage(participation({ stats: null }));

    expect(screen.queryByText(/distribution des temps/i)).toBeNull();
  });

  it("keeps the participation rendered when the course summary fails with a 500 (#1026)", async () => {
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
    getCourseSummary.mockRejectedValue(
      new (await import("@/lib/api/client")).ApiError(500, "Boum"),
    );

    await renderPage(participation({ stats: null }));

    expect(screen.getByRole("link", { name: /retour à l'épreuve/i })).toBeTruthy();
    expect(screen.queryByText(/distribution des temps/i)).toBeNull();
    expect(consoleError).toHaveBeenCalled();
    consoleError.mockRestore();
  });
});

describe("ParticipationDetailPage — résultat en attente de validation (#1281)", () => {
  it("dit que la comparaison attend la validation, pas qu'elle est indisponible", async () => {
    await renderPage(participation({ stats: null, is_pending_validation: true }));

    expect(screen.getByText(/comparaison en attente de validation/i)).toBeTruthy();
    expect(screen.queryByText(/intégralité des résultats/i)).toBeNull();
  });

  it("n'affiche aucun rang, ni scratch ni catégorie", async () => {
    getCourseSummary.mockResolvedValue({
      categories: [{ name: "V1H", count: 12 }],
      categories_total: 12,
    });

    await renderPage(participation({ stats: null, is_pending_validation: true }));

    expect(screen.queryByText("56")).toBeNull();
    expect(screen.queryByText(/4e/)).toBeNull();
    expect(screen.getByText(/répartition par catégorie/i)).toBeTruthy();
  });

  it.each([
    ["en attente", { is_pending_validation: true }],
    ["non conforme", { is_pending_validation: true, is_rejected: true }],
  ])("ne place pas un résultat %s dans la distribution des temps", async (_, over) => {
    getCourseSummary.mockResolvedValue({
      histogram: { bars: [2, 5, 3], start_sec: 0, bucket_sec: 1800 },
    });

    await renderPage(participation({ stats: null, total_time: "00:22:31", ...over }));

    const histogramme = screen.getByRole("img", { name: /distribution des temps/i });
    expect(histogramme.getAttribute("aria-label")).not.toMatch(/temps de l'athlète/i);
    expect(screen.queryByText(/temps de l'athlète est repéré/i)).toBeNull();
  });

  it("does not mark a 00:00:00 time in the time distribution (#1480)", async () => {
    getCourseSummary.mockResolvedValue({
      histogram: { bars: [2, 5, 3], start_sec: 0, bucket_sec: 1800 },
    });

    await renderPage(participation({ stats: null, total_time: "00:00:00" }));

    const histogramme = screen.getByRole("img", { name: /distribution des temps/i });
    expect(histogramme.getAttribute("aria-label")).not.toMatch(/temps de l'athlète/i);
    expect(screen.queryByText(/temps de l'athlète est repéré/i)).toBeNull();
  });

  it("dit d'un résultat non conforme qu'il n'entre pas au classement", async () => {
    await renderPage(
      participation({ stats: null, is_pending_validation: true, is_rejected: true }),
    );

    expect(screen.getByText(/signalé non conforme/i)).toBeTruthy();
  });
});

describe("ParticipationDetailPage — panne du backend (#923)", () => {
  const rendre = () =>
    ParticipationDetailPage({ params: Promise.resolve({ id: "3", participationId: "42" }) });

  it("traite un identifiant non numérique comme introuvable, sans appeler l'API", async () => {
    await expect(
      ParticipationDetailPage({ params: Promise.resolve({ id: "3", participationId: "xyz" }) }),
    ).rejects.toThrow();
    expect(notFound).toHaveBeenCalled();
    expect(getParticipation).not.toHaveBeenCalled();
  });

  it("laisse remonter un 500 sans le déguiser en participation introuvable", async () => {
    const panne = new (await import("@/lib/api/client")).ApiError(500, "Boum");
    getParticipation.mockRejectedValue(panne);

    await expect(rendre()).rejects.toBe(panne);
    expect(notFound).not.toHaveBeenCalled();
  });

  it("laisse remonter une erreur réseau sans appeler notFound", async () => {
    const coupure = new TypeError("fetch failed");
    getParticipation.mockRejectedValue(coupure);

    await expect(rendre()).rejects.toBe(coupure);
    expect(notFound).not.toHaveBeenCalled();
  });
});

function fiche(participations: Participation[], hidden: string[] = []) {
  return { athlete: ATHLETE, participations, public_page: { hidden, links: [] } };
}

describe("ParticipationDetailPage — édition précédente (#1956)", () => {
  const base = participation();
  const course = { ...base.course, has_reliable_splits: true };
  const current = { ...participation({ course }), course_finishers: 340 };
  const previous = {
    ...participation({
      id: 40,
      rank_overall: 80,
      total_time: "02:05:00",
      splits: { swim: "00:22:00", bike: "01:03:00", run: "00:34:00" },
      course: { ...course, id: 2, name: "Triathlon de Nantes 2025", event_date: "2025-05-17" },
    }),
    course_finishers: 310,
  };
  const bloc = () => screen.queryByRole("region", { name: "Édition précédente" });

  it("montre les deux noms, les deux dates, les rangs et l'écart par segment", async () => {
    getAthlete.mockResolvedValue(fiche([current, previous]));
    await renderPage(current);
    const texte = bloc()!.textContent;
    for (const attendu of [
      "Triathlon de Nantes 2025", "16/05/2026", "17/05/2025", "56e sur 340", "80e sur 310", "+52 s", "−2 min 29 s",
    ]) {
      expect(texte).toContain(attendu);
    }
  });

  it("écarte les segments d'une épreuve aux temps intermédiaires incomplets", async () => {
    getAthlete.mockResolvedValue(
      fiche([current, { ...previous, course: { ...previous.course, has_reliable_splits: false } }]),
    );
    await renderPage(current);
    expect(bloc()!.textContent).not.toContain("Natation");
    expect(bloc()!.textContent).toContain("−2 min 29 s");
  });

  it.each([
    ["l'édition courante", { ...current, course: { ...current.course, ranked_by_laps: true } }, previous],
    ["la précédente", current, { ...previous, course: { ...previous.course, ranked_by_laps: true } }],
  ])("n'affiche ni écart ni légende quand %s est classée aux tours", async (_cas, mine, before) => {
    getAthlete.mockResolvedValue(fiche([mine, before]));
    await renderPage(mine);
    expect(within(bloc()!).queryByRole("columnheader", { name: "Écart" })).not.toBeInTheDocument();
    expect(bloc()!.textContent).not.toContain("−2 min 29 s");
    expect(bloc()!.textContent).not.toContain("plus lent");
    expect(bloc()!.textContent).toContain("classée au nombre de tours");
  });

  it.each([
    ["aucune édition antérieure", fiche([current])],
    ["progression masquée par l'athlète", fiche([current, previous], ["progression"])],
    ["comparaison masquée par l'athlète", fiche([current, previous], ["comparison"])],
  ])("n'affiche rien : %s", async (_cas, donnees) => {
    getAthlete.mockResolvedValue(donnees);
    await renderPage(current);
    expect(bloc()).not.toBeInTheDocument();
  });

  it("garde la page quand la fiche athlète est indisponible", async () => {
    getAthlete.mockRejectedValue(new Error("502"));
    vi.spyOn(console, "error").mockImplementation(() => {});
    await renderPage(current);
    expect(bloc()).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 })).toBeInTheDocument();
  });
});

describe("ParticipationDetailPage — comparaison à un arrivant (#1959)", () => {
  const base = participation();
  const course = { ...base.course, has_reliable_splits: true };
  const current = participation({ course });
  const other = participation({
    id: 43,
    athlete: { ...ATHLETE, id: 8, nom: "Durand", prenom: "Camille" },
    rank_overall: 55,
    total_time: "02:01:00",
    splits: { swim: "00:24:00", bike: "01:00:00" },
    course,
  });

  async function renderDuel(row: Participation | Error, vs: string | string[] = "43", mine = current) {
    getParticipation.mockImplementation((id: number) => {
      if (id === 42) return Promise.resolve(mine);
      return row instanceof Error ? Promise.reject(row) : Promise.resolve(row);
    });
    const ui = await ParticipationDetailPage({
      params: Promise.resolve({ id: "3", participationId: "42" }),
      searchParams: Promise.resolve({ vs }),
    });
    return render(ui);
  }

  it("ajoute les écarts par segment de l'athlète choisi", async () => {
    await renderDuel(other);
    const texte = screen.getByTestId("duel").textContent;
    for (const attendu of ["Jean DUPONT", "Camille Durand", "55e", "−1 min 8 s", "+1 min 7 s", "+1 min 31 s"]) {
      expect(texte).toContain(attendu);
    }
    // Pas de course à pied chez l'autre : le segment sort.
    expect(texte).not.toContain("Course");
  });

  it("n'affiche ni écart ni légende sur une épreuve classée aux tours", async () => {
    const laps = { ...course, ranked_by_laps: true };
    getAthlete.mockResolvedValue(fiche([]));
    await renderDuel({ ...other, course: laps }, "43", { ...current, course: laps });
    const duel = screen.getByTestId("duel");
    expect(within(duel).queryByRole("columnheader", { name: "Écart" })).not.toBeInTheDocument();
    expect(duel.textContent).toContain("02:01:00");
    expect(duel.textContent).not.toContain("+1 min 31 s");
    expect(duel.textContent).not.toContain("plus lent");
  });

  it("nomme les deux athlètes au-dessus du tableau, avec des en-têtes courts au nom accessible complet", async () => {
    await renderDuel(other);
    const duel = within(screen.getByTestId("duel"));
    for (const [letter, name] of [["A", "Jean DUPONT"], ["B", "Camille Durand"]]) {
      expect(duel.getByRole("listitem", { name: `${letter} : ${name}` })).toBeInTheDocument();
      const header = duel.getByRole("columnheader", { name: `${letter} : ${name}` });
      expect(header.querySelector("[aria-hidden]")).toHaveTextContent(letter);
    }
  });

  it.each([
    ["autre épreuve", participation({ id: 43, course: { ...course, id: 9 } })],
    ["non vérifié", { ...other, is_pending_validation: true }],
    ["refusé", { ...other, is_rejected: true }],
    ["relais", { ...other, is_relay: true }],
    ["abandon", { ...other, status: "DNF" }],
    ["personne opposée ou masquée", { ...other, athlete: { ...ATHLETE, nom: "Anonyme 3-d12", prenom: "" } }],
    ["introuvable", new Error("404")],
  ])("écarte sans erreur un choix invalide, même message : %s", async (_cas, row) => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    await renderDuel(row);
    // Le même message que pour une comparaison masquée : il ne révèle aucun réglage.
    expect(screen.getByTestId("duel").textContent).toBe("La comparaison avec cet athlète n'est pas disponible.");
  });

  it.each(["abc", "0", "42", "99999999999", ["43", "44"]])("ignore l'identifiant %s sans le lire", async (vs) => {
    await renderDuel(other, vs);
    expect(getParticipation).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId("duel")).toHaveTextContent("n'est pas disponible");
  });

  it("respecte l'athlète choisi qui masque la comparaison", async () => {
    getAthlete.mockImplementation((id: number) => Promise.resolve(fiche([], id === 8 ? ["comparison"] : [])));
    await renderDuel(other);
    expect(screen.getByTestId("duel")).toHaveTextContent("n'est pas disponible");
    expect(screen.getByTestId("duel")).not.toHaveTextContent("Durand");
  });

  it.each([
    ["DNF", { status: "DNF" }],
    ["DNS", { status: "DNS" }],
    ["DSQ", { status: "DSQ" }],
    ["relais", { is_relay: true }],
    ["en attente", { is_pending_validation: true }],
  ])("ne propose rien pour un résultat %s", async (_cas, over) => {
    await renderPage(participation(over));
    expect(screen.queryByTestId("duel")).not.toBeInTheDocument();
  });

  it("ne propose rien pour un résultat sans nom", async () => {
    await renderPage(participation({ athlete: { ...ATHLETE, nom: "Anonyme 3-d12", prenom: "" } }));
    expect(screen.queryByTestId("duel")).not.toBeInTheDocument();
  });

  it("lit l'athlète choisi sans attendre la fiche", async () => {
    getAthlete.mockImplementation(() => new Promise(() => {}));
    void renderDuel(other);
    await vi.waitFor(() => expect(getParticipation).toHaveBeenCalledWith(43));
  });

  it("ne propose rien quand l'athlète masque la comparaison", async () => {
    getAthlete.mockResolvedValue(fiche([], ["comparison"]));
    await renderPage(current);
    expect(screen.queryByTestId("duel")).not.toBeInTheDocument();
  });
});
