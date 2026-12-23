import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import { currentSeason } from "@/lib/utils/season";

const listEvents = vi.fn();
const listSeasons = vi.fn();

vi.mock("@/lib/api/server", () => ({
  apiServer: {
    listEvents: (filters: unknown, fetchOpts?: unknown) => listEvents(filters, fetchOpts),
    listSeasons: (opts: unknown, fetchOpts?: unknown) => listSeasons(opts, fetchOpts),
  },
  SHORT_REVALIDATE_SECONDS: 30,
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => "/resultats",
  useSearchParams: () => new URLSearchParams(),
}));

vi.mock("@/components/layout/ScopeToggle", () => ({
  ScopeToggle: () => <div data-testid="scope-toggle-stub" />,
}));

vi.mock("@/components/results/ResultsFilters", () => ({
  ResultsFilters: () => <div data-testid="results-filters-stub" />,
}));

vi.mock("@/components/results/EventList", () => ({
  EventList: () => <div data-testid="event-list-stub" />,
}));

import ResultatsPage from "./page";
import { EVENTS_PAGE_SIZE } from "@/lib/queries/events";

const FIRST_PAGE = {
  items: [],
  total_events: 3,
  total_participations: 7,
  page: 1,
  page_size: 20,
  total_pages: 1,
};

describe("ResultatsPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    listEvents.mockResolvedValue(FIRST_PAGE);
    listSeasons.mockResolvedValue([]);
  });

  it("récupère la page 1 avec la fenêtre de revalidation courte (#623)", async () => {
    const jsx = await ResultatsPage({ searchParams: Promise.resolve({}) });
    render(jsx);

    expect(listEvents).toHaveBeenCalledWith(expect.anything(), { revalidateSeconds: 30 });
  });

  it("caches the coverage fetch with the short revalidation window (#1027)", async () => {
    const jsx = await ResultatsPage({ searchParams: Promise.resolve({}) });
    render(jsx);

    const calls = listEvents.mock.calls as [{ page_size?: number }, unknown][];
    const coverageCall = calls.find(([filters]) => filters.page_size === 200);
    expect(coverageCall?.[1]).toEqual({ revalidateSeconds: 30 });
  });

  it("scope la couverture sur la saison courante par défaut (#772)", async () => {
    const jsx = await ResultatsPage({ searchParams: Promise.resolve({}) });
    render(jsx);

    const calls = listEvents.mock.calls as [{ page_size?: number; seasons?: number[] }][];
    const coverageCall = calls.find(([filters]) => filters.page_size === 200);
    expect(coverageCall?.[0]).toMatchObject({ seasons: [currentSeason()] });
  });

  it("?seasons= explicite (comparaison de plusieurs saisons) propage à la couverture (#772)", async () => {
    const jsx = await ResultatsPage({ searchParams: Promise.resolve({ seasons: "2023,2024" }) });
    render(jsx);

    const calls = listEvents.mock.calls as [{ page_size?: number; seasons?: number[] }][];
    const coverageCall = calls.find(([filters]) => filters.page_size === 200);
    expect(coverageCall?.[0]).toMatchObject({ seasons: [2023, 2024] });
  });

  it("applique la saison à la liste et aux compteurs, pas seulement à la couverture (#924)", async () => {
    const parDefaut = await ResultatsPage({ searchParams: Promise.resolve({}) });
    render(parDefaut);
    const appels = () => listEvents.mock.calls as [{ page_size?: number; seasons?: number[] }][];
    expect(appels().find(([f]) => f.page_size === EVENTS_PAGE_SIZE)?.[0]).toMatchObject({
      seasons: [currentSeason()],
    });

    listEvents.mockClear();
    const explicite = await ResultatsPage({ searchParams: Promise.resolve({ seasons: "2023,2024" }) });
    render(explicite);
    expect(appels().find(([f]) => f.page_size === EVENTS_PAGE_SIZE)?.[0]).toMatchObject({
      seasons: [2023, 2024],
    });
  });

  it("un ?sort= inconnu dans l'URL ne remonte pas tel quel à l'API (#711)", async () => {
    const jsx = await ResultatsPage({ searchParams: Promise.resolve({ sort: "banana" }) });
    render(jsx);

    const [filters] = listEvents.mock.calls[0] as [{ sort?: string }];
    expect(filters.sort).toBeUndefined();
  });

  it.each([
    [0, false],
    [3, true],
  ])("avec %i épreuve(s) trouvée(s), rend la frise de couverture : %s", async (total_events, shown) => {
    listEvents.mockResolvedValue({ ...FIRST_PAGE, total_events });

    render(await ResultatsPage({ searchParams: Promise.resolve({ name: "zzz" }) }));

    expect(!!screen.queryByText("Pas encore de données de couverture.")).toBe(shown);
  });

  it("sépare les milliers des compteurs de l'en-tête (#1080)", async () => {
    listEvents.mockResolvedValue({ ...FIRST_PAGE, total_events: 792, total_participations: 161225 });

    render(await ResultatsPage({ searchParams: Promise.resolve({}) }));

    expect(screen.getByText("792 épreuves · 161 225 résultats")).toBeInTheDocument();
  });
});
