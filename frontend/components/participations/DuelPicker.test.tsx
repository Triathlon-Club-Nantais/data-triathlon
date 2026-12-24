import { describe, it, expect, vi, beforeEach } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { DuelPicker } from "./DuelPicker";

const getCourse = vi.fn();
vi.mock("@/lib/api/client", () => ({
  apiClient: { getCourse: (...args: unknown[]) => getCourse(...args) },
}));
vi.mock("next/navigation", () => ({ usePathname: () => "/courses/3/participations/42" }));

const row = (id: number, prenom: string, nom: string, over: object = {}) => ({
  id,
  athlete: { id, prenom, nom },
  course: { id: 3, is_relay: false },
  status: "finisher",
  is_relay: false,
  is_pending_validation: false,
  rank_overall: id,
  total_time: "02:00:00",
  ...over,
});

const picker = <DuelPicker courseId={3} participationId={42} />;
const renderPicker = () =>
  render(<QueryClientProvider client={new QueryClient()}>{picker}</QueryClientProvider>);
const search = () => userEvent.type(screen.getByRole("searchbox"), "dur");

beforeEach(() => vi.clearAllMocks());

describe("DuelPicker (#1959)", () => {
  it("propose les seuls arrivants nommés du classement, sans les lignes en attente", async () => {
    getCourse.mockResolvedValue({
      total: 6,
      participations: [
        row(1, "Camille", "Durand"),
        row(42, "Alix", "Durant"),
        row(2, "", "Anonyme 3-d12"),
        row(3, "", "?DOSSARD #9998"),
        row(4, "Sacha", "Durieux", { status: "DNF" }),
        row(5, "Lou", "Duroc", { is_relay: true }),
      ],
      pending_participations: [row(6, "Noa", "Durif", { is_pending_validation: true })],
    });
    renderPicker();
    await search();

    const lien = await screen.findByRole("link", { name: /Camille Durand/ });
    expect(lien).toHaveAttribute("href", "/courses/3/participations/42?vs=1");
    expect(screen.getAllByRole("link")).toHaveLength(1);
    expect(getCourse).toHaveBeenCalledWith(3, { q: "dur", page_size: 20 });
  });

  it("n'interroge rien sous deux caractères", async () => {
    renderPicker();
    await userEvent.type(screen.getByRole("searchbox"), "d");
    expect(getCourse).not.toHaveBeenCalled();
  });

  it("n'affirme pas l'absence sans réponse", async () => {
    getCourse.mockReturnValue(new Promise(() => {}));
    renderPicker();
    await search();
    await vi.waitFor(() => expect(getCourse).toHaveBeenCalled());
    expect(screen.queryByText(/Aucun athlète/)).not.toBeInTheDocument();
  });
});
