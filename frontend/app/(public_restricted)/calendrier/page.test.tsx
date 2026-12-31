import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render as renderBare, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { parseFeed } from "@/lib/calendar/races";

const { fetchRaces } = vi.hoisted(() => ({ fetchRaces: vi.fn() }));
vi.mock("@/lib/calendar/fetch-races", () => ({ fetchRaces }));
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams() }));

import CalendrierPage from "./page";

const render = (ui: React.ReactElement) => renderBare(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>);

describe("CalendrierPage", () => {
  afterEach(() => vi.useRealTimers());

  it("tells a feed failure apart from an empty calendar, with a way out", async () => {
    fetchRaces.mockResolvedValue(null);
    render(await CalendrierPage());

    expect(screen.getByText("Calendrier indisponible")).toBeInTheDocument();
    expect(screen.queryByText("Aucune épreuve à venir")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "le site de Clément" })).toHaveAttribute(
      "href",
      "https://tcn-calendrier-2027.cldudouyt.workers.dev/",
    );
  });

  it("shows only the races from today in Paris", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2027-05-14T22:30:00Z"));
    const race = (id: string, date: string) => ({ id, date, name: id, department: "44", kind: "Triathlon", formats: "S" });
    fetchRaces.mockResolvedValue(parseFeed({ events: [race("Hier", "2027-05-14"), race("Jour même", "2027-05-15")] }));
    render(await CalendrierPage());

    expect(screen.getByRole("heading", { name: "Jour même" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Hier" })).not.toBeInTheDocument();
  });

  it("links to the guide section that explains the formats (#2260)", async () => {
    fetchRaces.mockResolvedValue(null);
    render(await CalendrierPage());

    expect(screen.getByRole("link", { name: "Que veulent dire XS, S, M et L ?" })).toHaveAttribute("href", "/guide#mots");
  });
});
