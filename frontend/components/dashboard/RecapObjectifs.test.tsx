import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { SeasonGoal } from "@/lib/types";

const { getSeasonGoals } = vi.hoisted(() => ({ getSeasonGoals: vi.fn() }));
vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return { ...original, apiClient: { ...original.apiClient, getSeasonGoals } };
});

import { RecapObjectifs } from "./RecapObjectifs";

const TEMPS: SeasonGoal = {
  id: 1, season: 2024, kind: "time", event_type: "triathlon-m", target: 9000,
  best_time: "2:35:10", count: null, reached: false,
  course_id: null, race_name: null, race_date: null, major: false, public: false, outcome: "missed",
};
const NOMBRE: SeasonGoal = {
  id: 2, season: 2024, kind: "count", event_type: null, target: 6, best_time: null, count: 6, reached: true,
  course_id: null, race_name: null, race_date: null, major: false, public: false, outcome: "reached",
};

function afficher() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const rendu = render(
    <QueryClientProvider client={client}>
      <RecapObjectifs season={2024} />
    </QueryClientProvider>,
  );
  return { ...rendu, client };
}

function settled(client: QueryClient) {
  return vi.waitFor(() => expect(client.isFetching()).toBe(0)).then(() =>
    expect(client.getQueryCache().getAll().every((q) => q.state.status !== "pending")).toBe(true),
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  getSeasonGoals.mockResolvedValue([TEMPS, NOMBRE]);
});

describe("RecapObjectifs (#1669)", () => {
  it("requests the recap season", async () => {
    afficher();
    await screen.findByText("Mes objectifs");
    expect(getSeasonGoals).toHaveBeenCalledWith(2024);
  });

  it("shows each goal with its final outcome", async () => {
    afficher();
    const temps = (await screen.findByText("Triathlon M en moins de 2:30:00")).closest("li") as HTMLElement;
    expect(temps).toHaveTextContent("Meilleur temps : 2:35:10");
    expect(temps).toHaveTextContent("Non atteint");
    const nombre = screen.getByText("6 épreuves").closest("li") as HTMLElement;
    expect(nombre).toHaveTextContent("6 sur 6");
    expect(nombre).toHaveTextContent("Atteint");
    expect(nombre).not.toHaveTextContent("Non atteint");
  });

  it("shows no result for a target race without result", async () => {
    getSeasonGoals.mockResolvedValue([{
      ...TEMPS, id: 3, kind: "race", target: null, event_type: null, best_time: null,
      race_name: "Triathlon de Nantes", race_date: "2024-06-01", outcome: "awaiting_results",
    }]);
    afficher();
    const course = (await screen.findByText(/Triathlon de Nantes/)).closest("li") as HTMLElement;
    expect(course).toHaveTextContent("Sans résultat");
    expect(course).not.toHaveTextContent("Non atteint");
  });

  it.each([
    ["relay", "Temps non comparé : épreuve courue en relais"],
    ["unreliable", "Temps non comparé : résultats de l'épreuve jugés non fiables"],
    ["laps", "Temps non comparé : épreuve classée au nombre de tours"],
  ] as const)("says why a target time is not judged (%s)", async (not_judged, raison) => {
    getSeasonGoals.mockResolvedValue([{
      ...TEMPS, id: 5, kind: "race", best_time: null, not_judged,
      race_name: "Triathlon de Nantes", race_date: "2024-06-01", outcome: "awaiting_results",
    }]);
    afficher();
    const course = (await screen.findByText(/Triathlon de Nantes/)).closest("li") as HTMLElement;
    expect(course).toHaveTextContent(raison);
    expect(course).toHaveTextContent("Non jugé");
    expect(course).not.toHaveTextContent("Sans résultat");
  });

  it("shows no pill for an upcoming target race", async () => {
    getSeasonGoals.mockResolvedValue([{
      ...TEMPS, id: 4, kind: "race", target: null, event_type: null, best_time: null,
      race_name: "Run du coin", race_date: "2024-07-01", outcome: "upcoming",
    }]);
    afficher();
    const course = (await screen.findByText(/Run du coin/)).closest("li") as HTMLElement;
    expect(course).not.toHaveTextContent("Non atteint");
    expect(course).not.toHaveTextContent("Sans résultat");
    expect(course).not.toHaveTextContent("Atteint");
  });

  it("renders nothing without goals", async () => {
    getSeasonGoals.mockResolvedValue([]);
    const { container, client } = afficher();
    await settled(client);
    expect(container).toBeEmptyDOMElement();
  });

  it("renders nothing when goals fail to load", async () => {
    getSeasonGoals.mockRejectedValue(new Error("boom"));
    const { container, client } = afficher();
    await settled(client);
    expect(container).toBeEmptyDOMElement();
  });

  it("is read only", async () => {
    afficher();
    await screen.findByText("Mes objectifs");
    expect(screen.queryAllByRole("button")).toHaveLength(0);
  });
});
