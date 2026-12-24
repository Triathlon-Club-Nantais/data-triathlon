import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import { currentSeason } from "@/lib/utils/season";

const listEvents = vi.fn();
const listSeasons = vi.fn();
const eventList = vi.fn();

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
  EventList: (props: unknown) => {
    eventList(props);
    return <div data-testid="event-list-stub" />;
  },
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
    const jsx = await ResultatsPage({ searchParams: Promise.resolve({ sort: "name" }) });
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

  it.each([
    [{}, [currentSeason()]],
    [{ seasons: "2023,2024" }, [2023, 2024]],
  ])("applique la saison à la liste filtrée et à ses compteurs (#924) : %o", async (searchParams, seasons) => {
    render(await ResultatsPage({ searchParams: Promise.resolve({ ...searchParams, sort: "name" }) }));

    const calls = listEvents.mock.calls as [{ page_size?: number; seasons?: number[] }][];
    expect(calls.find(([f]) => f.page_size === EVENTS_PAGE_SIZE)?.[0]).toMatchObject({ seasons });
  });

  it("asks only once for the default list and takes its first page from the coverage events (#2010)", async () => {
    const epreuves = Array.from({ length: 250 }, (_, i) => ({ id: i + 1 }));
    listEvents.mockImplementation(async ({ page, page_size }: { page: number; page_size: number }) => ({
      items: epreuves.slice((page - 1) * page_size, page * page_size),
      total_events: 250,
      total_participations: 9000,
    }));

    render(await ResultatsPage({ searchParams: Promise.resolve({}) }));

    expect(listEvents.mock.calls.map(([f]) => [f.page, f.page_size])).toEqual([[1, 200], [2, 200]]);
    expect(eventList.mock.calls[0][0].initial).toEqual({
      items: epreuves.slice(0, EVENTS_PAGE_SIZE),
      total_events: 250,
      total_participations: 9000,
    });
    expect(screen.getByText("250 épreuves · 9 000 résultats")).toBeInTheDocument();
  });

  it.each([{ name: "a" }, { event_type: "triathlon-m" }, { event_name: "a" }, { date_from: "2026-01-01" }, { date_to: "2026-01-01" }, { sort: "name" }])(
    "keeps its own first page call with %o",
    async (searchParams) => {
      render(await ResultatsPage({ searchParams: Promise.resolve(searchParams) }));

      expect(listEvents.mock.calls.map(([f]) => f.page_size).sort()).toEqual([200, EVENTS_PAGE_SIZE].sort());
    },
  );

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
