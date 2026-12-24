import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Participation } from "@/lib/types";

const { getSession, getAthlete } = vi.hoisted(() => ({ getSession: vi.fn(), getAthlete: vi.fn() }));
vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return { ...original, apiClient: { ...original.apiClient, getSession, getAthlete } };
});
let searchParams = new URLSearchParams();
vi.mock("next/navigation", () => ({ usePathname: () => "/mon-espace", useSearchParams: () => searchParams }));
vi.mock("./ColonneDroite", () => ({ ColonneDroite: () => null }));
vi.mock("./ObjectifMajeur", () => ({ ObjectifMajeur: () => null }));
vi.mock("./OngletProgression", () => ({ OngletProgression: () => null }));

import { MonEspace } from "./MonEspace";

const LEA = { id: 42, prenom: "Léa", nom: "Martin" };
const course = { id: 1, name: "Epreuve", event_date: "2026-06-01", event_type: "triathlon-m", distance_km: 50, is_relay: false };
const resultat = { id: 1, athlete: LEA, course, total_time: "2:00:00", status: "finisher", is_relay: false, is_pending_validation: false } as unknown as Participation;

// staleTime 0 (the default): any new observer refetches, as after 30 s in the app.
const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
const page = () => (
  <QueryClientProvider client={client}>
    <MonEspace seasons={[2025]} federalOnly />
  </QueryClientProvider>
);

beforeEach(() => {
  document.cookie = "tcn_logged_in=1; path=/";
  getSession.mockResolvedValue({ id: 1, athlete: LEA, permissions: [], roles: [], groups: [] });
  getAthlete.mockResolvedValueOnce({ athlete: LEA, participations: [resultat], challenges: [] }).mockRejectedValue(new Error("boom"));
  vi.spyOn(window.history, "replaceState").mockImplementation((_s, _t, url) => {
    searchParams = new URLSearchParams(String(url).split("?")[1]);
  });
});

describe("MonEspace with a failing backend", () => {
  it("opens the records tab from the career already read, and keeps the page on a failed refetch", async () => {
    const { rerender } = render(page());
    await userEvent.click(await screen.findByRole("tab", { name: "Records" }));
    rerender(page());

    expect(await screen.findByRole("link", { name: /Epreuve/ })).toBeInTheDocument();
    expect(getAthlete).toHaveBeenCalledTimes(1);

    await act(() => client.refetchQueries({ queryKey: ["mon-espace"] }));

    expect(getAthlete).toHaveBeenCalledTimes(2);
    expect(screen.getByRole("link", { name: /Epreuve/ })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
