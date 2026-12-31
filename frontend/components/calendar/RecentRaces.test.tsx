import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import type { Race } from "@/lib/calendar/races";

const fetchRaces = vi.fn();
vi.mock("@/lib/calendar/fetch-races", () => ({ fetchRaces: () => fetchRaces() }));

import { RecentRaces } from "./RecentRaces";

const race = (over: Partial<Race> = {}) =>
  ({ id: "r1", date: "2027-05-15", name: "Triathlon d’Angers", town: "Angers", status: "non_verifie", ...over }) as Race;

beforeEach(() => {
  // 23:30 UTC on the 15th is already the 16th in Paris: the race of the 15th was yesterday.
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2027-05-15T23:30:00Z"));
  fetchRaces.mockResolvedValue([race()]);
});
afterEach(() => vi.useRealTimers());

const show = async () => render(<>{await RecentRaces()}</>);

describe("RecentRaces", () => {
  it("lists a race with a link to the results around its date, without saying whether it is stored", async () => {
    const { container } = await show();

    expect(screen.getByRole("heading", { level: 2, name: "Courues récemment au calendrier" })).toBeInTheDocument();
    expect(screen.getByRole("listitem")).toHaveTextContent("15/05/2027");
    expect(screen.getByRole("listitem")).toHaveTextContent("Triathlon d’Angers");
    expect(screen.getByRole("listitem")).toHaveTextContent("Angers");
    expect(
      screen.getByRole("link", { name: "Voir si elle est déjà là : Triathlon d’Angers" }),
    ).toHaveAttribute("href", "/resultats?date_from=2027-05-14&date_to=2027-05-16&seasons=2026");
    expect(container).toHaveTextContent("Si vous y étiez et qu'elle manque, collez le lien des résultats ci-dessus.");
  });

  it("asks for both seasons when the margin straddles September 1st", async () => {
    vi.setSystemTime(new Date("2027-09-05T12:00:00Z"));
    fetchRaces.mockResolvedValue([race({ date: "2027-08-31" })]);
    await show();

    expect(screen.getByRole("link")).toHaveAttribute(
      "href",
      "/resultats?date_from=2027-08-30&date_to=2027-09-01&seasons=2026%2C2027",
    );
  });

  it.each([
    ["the calendar is unavailable", null],
    ["no race is in the window", [race({ date: "2027-06-20" })]],
  ])("renders nothing when %s", async (_, races) => {
    fetchRaces.mockResolvedValue(races);
    const { container } = await show();

    expect(container).toBeEmptyDOMElement();
  });
});
