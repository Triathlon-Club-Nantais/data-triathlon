import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { currentSeason } from "@/lib/utils/season";

const getClubSeasonReport = vi.fn();
const listSeasons = vi.fn();

vi.mock("@/lib/api/server", () => ({
  SHORT_REVALIDATE_SECONDS: 30,
  apiServer: {
    getClubSeasonReport: (opts: unknown) => getClubSeasonReport(opts),
    listSeasons: (opts: unknown) => listSeasons(opts),
  },
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => "/club/bilan",
  useSearchParams: () => new URLSearchParams(),
}));

import SeasonReportPage from "./page";

const figures = {
  season: 2025,
  participations: 120,
  events: 30,
  athletes: 45,
  licensees_raced: 40,
  podiums: 9,
  by_type: { "triathlon-m": 50, "triathlon-s": 30, "duathlon-s": 40 },
};

beforeEach(() => {
  getClubSeasonReport.mockReset().mockResolvedValue({
    current: figures,
    previous: { ...figures, season: 2024, participations: 100, licensees_raced: null, by_type: { "triathlon-m": 100 } },
    excluded_disciplines: ["trail"],
    podiums: [
      { event_name: "Triathlon de Nantes", event_date: "2025-10-04", rank: 2, scope: "category", names: ["Alex DUPONT"] },
    ],
  });
  listSeasons.mockReset().mockResolvedValue([{ start_year: 2025 }, { start_year: 2024 }]);
});

async function renderPage(searchParams: Record<string, string | undefined> = {}) {
  render(await SeasonReportPage({ searchParams: Promise.resolve(searchParams) }));
}

function row(name: string): string[] {
  return within(screen.getByRole("row", { name: new RegExp(`^${name}`) }))
    .getAllByRole("cell")
    .map((cell) => cell.textContent);
}

describe("/club/bilan", () => {
  it("demande la saison de l'URL, la saison en cours à défaut", async () => {
    await renderPage({ season: "2024" });
    expect(getClubSeasonReport).toHaveBeenLastCalledWith({ season: 2024, federal_only: true });

    await renderPage();
    expect(getClubSeasonReport).toHaveBeenLastCalledWith({ season: currentSeason(), federal_only: true });
  });

  it("compare les chiffres à la saison précédente, disciplines regroupées", async () => {
    await renderPage({ season: "2025" });

    expect(row("Participations")).toEqual(["120", "100", "+20"]);
    expect(row("Licenciés ayant couru")).toEqual(["40", "—", "—"]);
    expect(row("Triathlon")).toEqual(["80", "100", "-20"]);
    expect(row("Duathlon")).toEqual(["40", "0", "+40"]);
  });

  it("liste les podiums nommés, dit combien ne le sont pas, et s'imprime", async () => {
    const print = vi.spyOn(window, "print").mockImplementation(() => {});
    await renderPage({ season: "2025" });

    expect(screen.getByText("Alex DUPONT")).toBeInTheDocument();
    expect(screen.getByText(/8 autres podiums/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Imprimer" }));
    expect(print).toHaveBeenCalled();
  });

  it.each([
    [
      ["course-a-pied", "course-a-pied-10k", "cyclisme", "cyclisme-clm", "natation", "trail"],
      "Disciplines exclues : Course à pied, Cyclisme, Natation et Trail.",
    ],
    [["cyclisme-clm"], "Discipline exclue : Cyclisme (CLM)."],
    [[], "Toutes les disciplines sont comptées."],
  ])("écrit le périmètre réglé en admin %j", async (excluded_disciplines, sentence) => {
    getClubSeasonReport.mockResolvedValue({ current: figures, previous: figures, podiums: [], excluded_disciplines });
    await renderPage({ season: "2024" });
    expect(screen.getByText(new RegExp(sentence.replace(/[().]/g, "\\$&")))).toBeInTheDocument();
  });

  it("dit que tout est compté quand les autres disciplines sont incluses", async () => {
    await renderPage({ season: "2024", sports: "all" });
    expect(screen.getByText(/Toutes les disciplines sont comptées\./)).toBeInTheDocument();
  });

  it("date les chiffres de la saison en cours, pas d'une saison close", async () => {
    vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-10-31T23:30:00Z") });
    await renderPage({ season: "2025" });
    expect(screen.queryByText(/Saison en cours/)).not.toBeInTheDocument();

    await renderPage({ season: "2026" });
    expect(screen.getByText(/Saison en cours, chiffres au 01\/11\/2026/)).toBeInTheDocument();
    vi.useRealTimers();
  });

  it.each(["1500", "2101"])("revient à la saison en cours pour ?season=%s", async (season) => {
    await renderPage({ season });
    expect(getClubSeasonReport).toHaveBeenLastCalledWith({ season: currentSeason(), federal_only: true });
  });

  it("remplace le tableau des disciplines par une phrase quand rien n'a été couru", async () => {
    const empty = { ...figures, participations: 0, by_type: {} };
    getClubSeasonReport.mockResolvedValue({ current: empty, previous: empty, podiums: [], excluded_disciplines: [] });
    await renderPage({ season: "2025" });

    expect(screen.getByText("Aucune participation sur ces deux saisons.")).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: "Participations par discipline" })).not.toBeInTheDocument();
  });

  it("explique le tiret des licenciés par l'absence de liste", async () => {
    await renderPage({ season: "2025" });

    expect(screen.getByText(/Aucune liste de licenciés pour la saison 2024 — 2025\./)).toBeInTheDocument();
  });
});
