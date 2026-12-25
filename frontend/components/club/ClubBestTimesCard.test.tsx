import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render as renderRTL, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ClubBestTime } from "@/lib/types";
import { seasonLabel } from "@/lib/utils/season";

const { getClubBestTimes } = vi.hoisted(() => ({ getClubBestTimes: vi.fn() }));
vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return { ...original, apiClient: { ...original.apiClient, getClubBestTimes } };
});

import { ClubBestTimesCard } from "./ClubBestTimesCard";

function render(ui: ReactElement) {
  return renderRTL(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>);
}

beforeEach(() => {
  getClubBestTimes.mockReset();
});

function line(id: number, over: Partial<ClubBestTime> = {}): ClubBestTime {
  return {
    participation_id: id,
    course_id: 100 + id,
    athlete_id: 7,
    athlete_name: "Alice DUPONT",
    event_name: `Course ${id}`,
    event_type: "triathlon-m",
    event_date: "2026-05-16",
    gender: "F",
    total_time: "02:05:30",
    ...over,
  };
}

describe("ClubBestTimesCard", () => {
  it("renders nothing when the club has no comparable time", () => {
    const { container } = render(<ClubBestTimesCard seasonLines={[]} allLines={[]} season={2026} />);

    expect(container).toBeEmptyDOMElement();
  });

  it("names the sex when the filter leaves no best time", () => {
    render(
      <ClubBestTimesCard
        seasonLines={[line(2, { gender: "M" })]}
        allLines={[line(2, { gender: "M" })]}
        season={2026}
        gender="F"
      />,
    );

    expect(screen.getByText("Aucun meilleur temps chez les femmes.")).toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("renders one line per format and gender, linking to the participation", () => {
    render(
      <ClubBestTimesCard
        seasonLines={[line(1), line(2, { gender: "M", athlete_name: "Jean MARTIN", total_time: "01:58:00" })]}
        allLines={[line(1)]}
        season={2026}
      />,
    );

    expect(screen.getByRole("heading", { name: "Meilleurs temps du club" })).toBeInTheDocument();
    const links = screen.getAllByRole("link", { name: /meilleur temps sur M/ });
    expect(links.map((link) => link.getAttribute("href"))).toEqual([
      "/courses/101/participations/1",
      "/courses/102/participations/2",
    ]);
    expect(links[0]).toHaveTextContent("Triathlon");
    expect(links[0]).toHaveTextContent("Femmes");
    expect(links[0]).toHaveTextContent("Alice DUPONT");
    expect(links[0]).toHaveTextContent("Course 1");
    expect(links[0]).toHaveTextContent("02:05:30");
    expect(links[1]).toHaveTextContent("Hommes");
    expect(screen.queryByText(/record/i)).not.toBeInTheDocument();
  });

  it("opens on all seasons when the current season has no time yet, and says so in its tab", async () => {
    render(<ClubBestTimesCard seasonLines={[]} allLines={[line(1)]} season={2026} />);

    expect(screen.getByRole("tab", { name: "Toutes les saisons" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("link", { name: /meilleur temps sur M/ })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("tab", { name: seasonLabel(2026) }));

    expect(screen.getByText(/Aucun temps comparable sur cette saison/)).toBeInTheDocument();
  });

  it("shows only the selected sex best times", () => {
    const m = line(2, { gender: "M", athlete_name: "Jean MARTIN" });
    render(<ClubBestTimesCard seasonLines={[line(1), m]} allLines={[line(1), m]} season={2026} gender="F" />);

    expect(screen.getAllByRole("link", { name: /meilleur temps sur M/ })).toHaveLength(1);
    expect(screen.queryByText(/Jean MARTIN/)).not.toBeInTheDocument();
    expect(screen.getByText(/Alice DUPONT/)).toBeInTheDocument();
  });

  it("loads a segment on its first choice, with the page filters, and shows its time", async () => {
    getClubBestTimes.mockResolvedValue([
      line(3, { segment_time: "00:22:21", athlete_name: "Nora PETIT" }),
      line(4, { segment_time: "00:18:32", gender: "M" }),
    ]);
    render(<ClubBestTimesCard seasonLines={[line(1)]} allLines={[line(1)]} season={2026} federalOnly gender="F" />);
    expect(getClubBestTimes).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole("button", { name: "Natation" }));

    const link = await screen.findByRole("link", { name: /meilleur temps de natation sur M/ });
    expect(link).toHaveTextContent("00:22:21");
    expect(link).not.toHaveTextContent("02:05:30");
    expect(screen.getByText(/Les distances varient/)).toBeInTheDocument();
    expect(screen.queryByText(/record/i)).not.toBeInTheDocument();
    expect(getClubBestTimes.mock.calls).toEqual([
      [{ segment: "swim", federal_only: true, season: 2026 }],
      [{ segment: "swim", federal_only: true }],
    ]);
  });

  it("says when a segment has no comparable time, and keeps the way back to the total", async () => {
    getClubBestTimes.mockResolvedValue([]);
    render(<ClubBestTimesCard seasonLines={[line(1)]} allLines={[line(1)]} season={2026} />);

    await userEvent.click(screen.getByRole("button", { name: "Vélo" }));
    expect(await screen.findByText("Aucun temps comparable sur cette saison.")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Total" }));
    expect(screen.getByRole("link", { name: /meilleur temps sur M/ })).toHaveTextContent("02:05:30");
  });

  it("announces a segment to screen readers, and nothing before a choice", async () => {
    getClubBestTimes.mockResolvedValue([line(3, { segment_time: "00:22:21" })]);
    render(<ClubBestTimesCard seasonLines={[line(1)]} allLines={[line(1)]} season={2026} />);
    expect(screen.getByRole("status")).toBeEmptyDOMElement();

    await userEvent.click(screen.getByRole("button", { name: "Natation" }));

    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Natation : meilleurs temps affichés"));
  });

  it("says when a segment cannot be loaded, and tries again on demand", async () => {
    getClubBestTimes.mockRejectedValue(new Error("down"));
    render(<ClubBestTimesCard seasonLines={[line(1)]} allLines={[line(1)]} season={2026} />);

    await userEvent.click(screen.getByRole("button", { name: "Course à pied" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/pas pu être chargés/);

    getClubBestTimes.mockResolvedValue([line(3, { segment_time: "00:40:42" })]);
    await userEvent.click(screen.getByRole("button", { name: "Réessayer" }));

    expect(await screen.findByRole("link", { name: /meilleur temps de course à pied sur M/ })).toHaveTextContent("00:40:42");
    expect(screen.getByRole("heading", { name: "Meilleurs temps du club" })).toHaveFocus();
  });
});
