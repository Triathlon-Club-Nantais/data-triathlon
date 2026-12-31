import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Race } from "@/lib/calendar/races";
import type { SeasonGoal } from "@/lib/types";

const { getSeasonGoals, updateSeasonGoal } = vi.hoisted(() => ({ getSeasonGoals: vi.fn(), updateSeasonGoal: vi.fn() }));
vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return { ...original, apiClient: { ...original.apiClient, getSeasonGoals, updateSeasonGoal } };
});

import { GoalRaceStatus } from "./GoalRaceStatus";

const GOAL: SeasonGoal = {
  id: 7, season: 2026, kind: "race", event_type: "triathlon-m", target: 9000, best_time: null, count: null,
  reached: false, course_id: null, calendar_race_id: "tri/nantes#m", race_name: "Triathlon de Nantes",
  race_date: "2027-05-15", major: true, public: true, shared_with_club: true, outcome: "upcoming",
};
const RACE: Race = {
  id: "tri/nantes#m", date: "2027-05-15", name: "Triathlon de Nantes", department: "44", kind: "Triathlon",
  formats: "M", town: "Nantes", access: "", journey: "", lastMile: "", status: "ouvert", openAt: null, openWindow: null,
  fullFormats: [], lastCheckedAt: "2026-12-20", registrationUrl: "https://example.org/inscription",
  pageUrl: "https://example.org", coords: null,
};

const readCalendar = vi.fn();
const calendar = (over: Partial<Race> = {}) => readCalendar.mockImplementation(async () => Response.json([{ ...RACE, ...over }]));

const client = () => new QueryClient({ defaultOptions: { queries: { retry: false } } });
const tree = (goal: Partial<SeasonGoal>, queryClient: QueryClient) => (
  <QueryClientProvider client={queryClient}>
    <GoalRaceStatus goal={{ ...GOAL, ...goal }} />
  </QueryClientProvider>
);
const show = (goal: Partial<SeasonGoal> = {}) => render(tree(goal, client()));

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-25T10:00:00Z") });
  vi.clearAllMocks();
  calendar();
  vi.stubGlobal("fetch", readCalendar);
  getSeasonGoals.mockResolvedValue([GOAL]);
  updateSeasonGoal.mockResolvedValue(GOAL);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("GoalRaceStatus before the race (#2173)", () => {
  it("shows open registrations and where to register", async () => {
    show();

    expect(await screen.findByText("Inscriptions ouvertes")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "S'inscrire : Triathlon de Nantes" })).toHaveAttribute("href", "https://example.org/inscription");
    expect(screen.queryByRole("button")).toBeNull();
  });

  it.each([
    ["Inscriptions non vérifiées", { status: "non_verifie" as const }],
    ["Inscriptions fermées", { status: "ferme" as const }],
    ["Ouverture le 10/01/2027", { status: "annonce" as const, openAt: "2027-01-10" }],
  ])("says « %s » without a registration link", async (label, over) => {
    calendar({ ...over, registrationUrl: null });
    show();

    expect(await screen.findByText(label)).toBeInTheDocument();
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("flags a cancelled race and does not offer its new date", async () => {
    calendar({ status: "annule", registrationUrl: null, date: "2027-06-12" });
    show();

    expect(await screen.findByText("Épreuve annulée")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("changes the date only when asked, and keeps the rest of the goal", async () => {
    calendar({ date: "2027-06-12", name: "Nantes Tri" });
    const queryClient = client();
    const { rerender } = render(tree({}, queryClient));

    const update = await screen.findByRole("button", { name: "Mettre à jour la date de l'objectif : Triathlon de Nantes" });
    expect(screen.getByText(/12\/06\/2027/)).toBeInTheDocument();
    expect(updateSeasonGoal).not.toHaveBeenCalled();

    await userEvent.click(update);

    expect(updateSeasonGoal).toHaveBeenCalledWith(7, {
      kind: "race", event_type: "triathlon-m", target: 9000, major: true, public: true, shared_with_club: true,
      calendar_race_id: "tri/nantes#m", race_name: "Triathlon de Nantes", race_date: "2027-06-12",
    });
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Date de l'objectif mise à jour."));
    rerender(tree({ race_date: "2027-06-12" }, queryClient));
    expect(screen.queryByRole("button")).toBeNull();
    expect(document.body).not.toHaveFocus();
  });

  it("does not restore a sharing removed on another device", async () => {
    calendar({ date: "2027-06-12" });
    getSeasonGoals.mockResolvedValue([{ ...GOAL, public: false, shared_with_club: false, target: 8000 }]);
    show();

    await userEvent.click(await screen.findByRole("button"));

    await waitFor(() => expect(updateSeasonGoal).toHaveBeenCalled());
    expect(updateSeasonGoal.mock.calls[0][1]).toMatchObject({ public: false, shared_with_club: false, target: 8000, race_date: "2027-06-12" });
  });

  it.each([
    ["deleted", []],
    ["moved to another race", [{ ...GOAL, calendar_race_id: "autre" }]],
  ])("writes nothing on a goal %s elsewhere", async (_case, goals) => {
    calendar({ date: "2027-06-12" });
    getSeasonGoals.mockResolvedValue(goals);
    show();

    await userEvent.click(await screen.findByRole("button"));

    expect(await screen.findByRole("alert")).toHaveTextContent("Rechargez la page");
    expect(updateSeasonGoal).not.toHaveBeenCalled();
  });

  it("shows why the date could not be updated", async () => {
    calendar({ date: "2027-06-12" });
    updateSeasonGoal.mockRejectedValue(new Error("Erreur réseau"));
    show();

    await userEvent.click(await screen.findByRole("button"));

    expect(await screen.findByRole("alert")).toHaveTextContent("Erreur réseau");
    expect(screen.getByRole("button")).toBeInTheDocument();
  });

  it("does not offer a date outside the current season, which the server refuses", async () => {
    calendar({ date: "2027-09-18" });
    show();

    expect(await screen.findByText(/18\/09\/2027.*hors de la saison en cours/)).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it.each([
    ["the race left the calendar", () => calendar({ id: "autre" })],
    ["the calendar is down", () => readCalendar.mockImplementation(async () => new Response(null, { status: 503 }))],
  ])("stays silent when %s", async (_case, arrange) => {
    arrange();
    show();

    await waitFor(() => expect(readCalendar).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 0));
    expect(document.body).toHaveTextContent(/^$/);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it.each([
    ["a goal without a calendar race", { calendar_race_id: null }],
    ["a finished race", { outcome: "reached" as const }],
    ["a time that is not compared", { outcome: "awaiting_results" as const, not_judged: "relay" as const }],
  ])("does not read the calendar for %s", async (_case, goal) => {
    show(goal);

    await new Promise((r) => setTimeout(r, 0));
    expect(readCalendar).not.toHaveBeenCalled();
  });
});

describe("GoalRaceStatus after the race (#2173)", () => {
  it("offers to look up the races of the date, then to add it, without claiming the results are missing", () => {
    show({ outcome: "awaiting_results", calendar_race_id: null, race_date: "2026-10-12" });

    expect(screen.getByRole("link", { name: "les épreuves du 12/10/2026" })).toHaveAttribute(
      "href", "/resultats?date_from=2026-10-12&date_to=2026-10-12&seasons=2026",
    );
    expect(screen.getByRole("link", { name: "l'ajouter" })).toHaveAttribute("href", "/ajouter");
    expect(document.body).toHaveTextContent(
      "Cherchez-la parmi les épreuves du 12/10/2026. Si elle n'y est pas, vous pouvez l'ajouter.",
    );
  });

  it("looks up a date of a past season in its own season (#2259)", () => {
    show({ outcome: "awaiting_results", calendar_race_id: null, race_date: "2026-08-31" });

    expect(screen.getByRole("link", { name: "les épreuves du 31/08/2026" })).toHaveAttribute(
      "href", "/resultats?date_from=2026-08-31&date_to=2026-08-31&seasons=2025",
    );
  });

  describe("when the calendar knows the race", () => {
    const PAST = { outcome: "awaiting_results" as const, race_date: "2026-12-06" };

    it("offers the new date of a postponed race instead of its results", async () => {
      show(PAST);

      expect(await screen.findByRole("button", { name: /^Mettre à jour la date/ })).toBeInTheDocument();
      expect(screen.getByText(/15\/05\/2027/)).toBeInTheDocument();
      expect(screen.queryByRole("link", { name: "l'ajouter" })).toBeNull();
    });

    it("says the race was cancelled", async () => {
      calendar({ status: "annule", registrationUrl: null, date: "2026-12-06" });
      show(PAST);

      expect(await screen.findByText("Épreuve annulée")).toBeInTheDocument();
      expect(screen.queryByRole("link", { name: "l'ajouter" })).toBeNull();
    });

    it.each([
      ["took place as planned", () => calendar({ date: "2026-12-06" })],
      ["left the calendar", () => calendar({ id: "autre" })],
      ["cannot be read", () => readCalendar.mockImplementation(async () => new Response(null, { status: 503 }))],
    ])("still offers to add a race that %s", async (_case, arrange) => {
      arrange();
      show(PAST);

      await waitFor(() => expect(readCalendar).toHaveBeenCalled());
      await new Promise((r) => setTimeout(r, 0));
      expect(screen.getByRole("link", { name: "l'ajouter" })).toBeInTheDocument();
      expect(screen.queryByText("Inscriptions ouvertes")).toBeNull();
    });

    it("looks up the date a postponed race really took place (#2259)", async () => {
      calendar({ date: "2026-12-08" });
      show(PAST);

      expect(await screen.findByRole("link", { name: "les épreuves du 08/12/2026" })).toHaveAttribute(
        "href", "/resultats?date_from=2026-12-08&date_to=2026-12-08&seasons=2026",
      );
    });
  });

  it.each([
    ["an imported race", { course_id: 3 }],
    ["a time that is not compared", { not_judged: "relay" as const }],
  ])("offers nothing for %s", (_case, goal) => {
    show({ outcome: "awaiting_results", ...goal });

    expect(screen.queryByRole("link")).toBeNull();
  });
});
