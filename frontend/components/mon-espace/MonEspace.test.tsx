import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AthleteDetail, Participation, SessionUser } from "@/lib/types";

const { getSession, getAthlete, getSeasonGoals } = vi.hoisted(() => ({ getSession: vi.fn(), getAthlete: vi.fn(), getSeasonGoals: vi.fn() }));
vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return { ...original, apiClient: { ...original.apiClient, getSession, getAthlete, getSeasonGoals } };
});
vi.mock("next/navigation", () => ({
  usePathname: () => "/mon-espace",
  useSearchParams: () => new URLSearchParams("sports=all&seasons=2026"),
}));
vi.mock("./OngletsMonEspace", () => ({
  OngletsMonEspace: ({ participations }: { participations: unknown[] }) => <div data-testid="onglets">{participations.length}</div>,
}));

vi.mock("./ColonneDroite", () => ({ ColonneDroite: () => <div data-testid="colonne-droite" /> }));

import { ApiError } from "@/lib/api/client";
import { currentSeason } from "@/lib/utils/season";
import { MonEspace } from "./MonEspace";

const LEA = { id: 42, prenom: "Léa", nom: "Martin" };
const session = (extra: Partial<SessionUser>) =>
  ({ id: 1, athlete: null, athlete_claim: null, permissions: [], roles: [], groups: [], ...extra }) as unknown as SessionUser;

let numero = 0;
function resultat(date: string, extra: Partial<Participation> = {}): Participation {
  numero += 1;
  return {
    id: numero, athlete: LEA,
    course: { id: numero, name: `E${numero}`, event_date: date, event_type: "triathlon-m", provider: "k", source_url: "", is_relay: false, is_reliable: true, distance_km: 10 },
    rank_overall: 20, course_finishers: 100, total_time: "1:00:00", status: "finisher", is_relay: false, is_pending_validation: false,
    ...extra,
  } as Participation;
}
const detail = (participations: Participation[]) => ({ athlete: LEA, participations, challenges: [] }) as unknown as AthleteDetail;

function afficher(seasons = [2026], federalOnly = true) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MonEspace seasons={seasons} federalOnly={federalOnly} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  getSeasonGoals.mockResolvedValue([]);
  document.cookie = "tcn_logged_in=1; path=/";
});
afterEach(() => vi.useRealTimers());

describe("MonEspace access", () => {
  it("invites an anonymous visitor to log in", async () => {
    document.cookie = "tcn_logged_in=; path=/; max-age=0";
    afficher();

    expect(await screen.findByRole("link", { name: "Se connecter" })).toHaveAttribute("href", "/login");
    expect(getAthlete).not.toHaveBeenCalled();
  });

  it("invites a logged-in non-member to ask to join the club", async () => {
    getSession.mockResolvedValue(session({ is_member: false }));
    afficher();

    expect(await screen.findByText("Cette page est réservée aux adhérents du club.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Demander à rejoindre le club" })).toHaveAttribute("href", "/mon-compte#demande-adhesion");
    expect(screen.queryByRole("button", { name: /Trouvez votre fiche/ })).toBeNull();
  });

  it("says a non-member's join request is awaiting validation", async () => {
    getSession.mockResolvedValue(session({ is_member: false, member_request: { status: "pending" } as never }));
    afficher();

    expect(await screen.findByRole("link", { name: "Voir ma demande d'adhésion (en attente)" })).toHaveAttribute(
      "href",
      "/mon-compte#demande-adhesion",
    );
    expect(screen.queryByRole("link", { name: "Demander à rejoindre le club" })).toBeNull();
  });

  it("still shows a legacy pending claim to a non-member", async () => {
    getSession.mockResolvedValue(session({ is_member: false, athlete_claim: { id: 1, athlete: LEA, status: "pending", created_at: "" } }));
    afficher();

    expect(await screen.findByText(/demande de rattachement.*en attente/i)).toHaveTextContent(
      "Revenez sur cette page pour connaître la réponse. Elle affichera vos résultats si la demande est validée.",
    );
  });

  it("invites a logged-in member without a linked athlete to claim a profile", async () => {
    getSession.mockResolvedValue(session({ is_member: true }));
    afficher();

    expect(await screen.findByRole("button", { name: /Trouvez votre fiche/ })).toHaveClass("text-left");
    expect(screen.queryByRole("link", { name: "Se connecter" })).toBeNull();
    await waitFor(() => expect(getAthlete).not.toHaveBeenCalled());
  });

  it("says a pending claim is awaiting the club", async () => {
    getSession.mockResolvedValue(session({ is_member: true, athlete_claim: { id: 1, athlete: LEA, status: "pending", created_at: "" } }));
    afficher();

    expect(await screen.findByText(/demande de rattachement.*en attente/i)).toBeInTheDocument();
  });

  it("renders figures and both column slots for a linked member, comparing with the previous season to date", async () => {
    getSession.mockResolvedValue(session({ athlete: LEA }));
    vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-10-15T10:00:00Z") });
    getAthlete.mockResolvedValue(
      detail([resultat("2025-10-01"), resultat("2025-11-20"), resultat("2026-09-20"), resultat("2026-10-01")]),
    );
    afficher();

    expect(await screen.findByTestId("mon-espace-centre")).toBeInTheDocument();
    expect(screen.getByTestId("mon-espace-droite")).toContainElement(screen.getByTestId("colonne-droite"));
    expect(screen.getByTestId("onglets")).toHaveTextContent("2");
    expect(getAthlete.mock.calls).toEqual([[42, { federal_only: true }]]);
    // The 2025-11-20 result is after the same date a year earlier and does not count: +1.
    await waitFor(() => expect(screen.getAllByTestId("ecart")[0]).toHaveTextContent("+1"));
    expect(screen.getByText("Épreuves").nextSibling).toHaveTextContent("2");
  });

  it("shows a friendly message and an instruction when the athlete cannot be loaded", async () => {
    getSession.mockResolvedValue(session({ athlete: LEA }));
    getAthlete.mockRejectedValue(new Error("boom 500 internal"));
    afficher();

    const alerte = await screen.findByRole("alert");
    expect(alerte).toHaveTextContent("Réessayez plus tard.");
    expect(alerte).not.toHaveTextContent("boom 500 internal");
  });

  it("retries a failed session read", async () => {
    getSession.mockRejectedValue(new ApiError(503, "Service indisponible"));
    afficher();

    const retry = await screen.findByRole("button", { name: "Réessayer" });
    expect(screen.getByRole("alert")).toHaveTextContent("Service indisponible");
    getSession.mockResolvedValue(session({ is_member: true }));
    await userEvent.click(retry);

    expect(await screen.findByRole("button", { name: /Trouvez votre fiche/ })).toBeInTheDocument();
  });

  it("keeps the message and the focused button while the career is read again", async () => {
    getSession.mockResolvedValue(session({ athlete: LEA }));
    getAthlete.mockRejectedValueOnce(new ApiError(503, "indisponible"));
    afficher();

    const retry = await screen.findByRole("button", { name: "Réessayer" });
    let resolve: (value: AthleteDetail) => void = () => {};
    getAthlete.mockReturnValue(new Promise<AthleteDetail>((r) => (resolve = r)));
    await userEvent.click(retry);

    await waitFor(() => expect(retry).toHaveTextContent("Nouvelle tentative…"));
    expect(retry).toHaveAttribute("aria-disabled", "true");
    expect(retry).toHaveFocus();
    expect(screen.getByRole("alert")).toHaveTextContent("Réessayez plus tard.");
    await userEvent.click(retry);
    expect(getAthlete).toHaveBeenCalledTimes(2);

    resolve(detail([]));
    expect(await screen.findByTestId("mon-espace-centre")).toBeInTheDocument();
  });

  it("offers no retry when the career is refused", async () => {
    getSession.mockResolvedValue(session({ athlete: LEA }));
    getAthlete.mockRejectedValue(new ApiError(403, "refus"));
    afficher();

    expect(await screen.findByRole("alert")).toHaveTextContent("Votre rôle ne permet pas de consulter vos résultats.");
    expect(screen.queryByRole("button", { name: "Réessayer" })).toBeNull();
  });

  it("does not compare when several seasons are selected", async () => {
    getSession.mockResolvedValue(session({ athlete: LEA }));
    getAthlete.mockResolvedValue(detail([resultat("2026-10-01")]));
    afficher([2026, 2025]);

    expect(await screen.findByTestId("mon-espace-centre")).toBeInTheDocument();
    expect(getAthlete).toHaveBeenCalledTimes(1);
    expect(screen.queryByTestId("ecart")).toBeNull();
  });

  it("still renders the tabs when the selected season has no club race (#1668)", async () => {
    getSession.mockResolvedValue(session({ athlete: LEA }));
    getAthlete.mockResolvedValue(detail([]));
    afficher();

    expect(await screen.findByTestId("onglets")).toHaveTextContent("0");
    expect(screen.queryByRole("link", { name: /^Voir la saison/ })).toBeNull();
  });

  it("leads out of an empty season to the latest one with a race, keeping the other filters", async () => {
    getSession.mockResolvedValue(session({ athlete: LEA }));
    vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-10-15T10:00:00Z") });
    getAthlete.mockResolvedValue(detail([resultat("2023-10-01"), resultat("2025-06-14"), resultat("2024-05-01")]));
    afficher();

    const lien = await screen.findByRole("link", { name: "Voir la saison 2024 — 2025" });
    expect(lien).toHaveAttribute("href", "/mon-espace?sports=all&seasons=2024");
    expect(lien).toHaveClass("whitespace-nowrap");
    expect(lien.parentElement).toHaveTextContent("Pas d'épreuve cette saison, sans compter les autres disciplines.");
  });

  it.each([
    ["the empty current season", [2026], true],
    ["an empty past season", [2025], false],
    ["several empty seasons", [2026, 2025], false],
  ])("offers the calendar on %s: %s", async (_case, seasons, offered) => {
    vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-10-15T10:00:00Z") });
    getSession.mockResolvedValue(session({ athlete: LEA }));
    getAthlete.mockResolvedValue(detail([]));
    afficher(seasons);

    await screen.findByText(/Pas d'épreuve/);
    const link = screen.queryByRole("link", { name: /Voir le calendrier/ });
    if (offered) expect(link).toHaveAttribute("href", "/calendrier");
    else expect(link).toBeNull();
  });

  it("keeps the tabs mounted when a season is added, so a goal being typed is not lost (#2180)", async () => {
    getSession.mockResolvedValue(session({ athlete: LEA }));
    getAthlete.mockResolvedValue(detail([]));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const page = (seasons: number[]) => (
      <QueryClientProvider client={client}>
        <MonEspace seasons={seasons} federalOnly />
      </QueryClientProvider>
    );
    const { rerender } = render(page([2026]));
    const tabs = await screen.findByTestId("onglets");
    rerender(page([2026, 2025]));
    expect(screen.getByTestId("onglets")).toBe(tabs);
  });

  it("names the federal filter on an empty season and offers the other disciplines", async () => {
    getSession.mockResolvedValue(session({ athlete: LEA }));
    getAthlete.mockResolvedValue(detail([]));
    afficher();

    expect(await screen.findByRole("link", { name: "Inclure les autres disciplines" })).toHaveAttribute("href", "/mon-espace?sports=all&seasons=2026");
    expect(screen.getByText(/sans compter les autres disciplines/)).toBeInTheDocument();
  });

  it("offers to add a race to an athlete with an empty career", async () => {
    getSession.mockResolvedValue(session({ athlete: LEA }));
    getAthlete.mockResolvedValue(detail([]));
    afficher([currentSeason()], false);

    await screen.findByText("Pas d'épreuve cette saison.");
    expect(screen.queryByRole("link", { name: "Inclure les autres disciplines" })).toBeNull();
    expect(screen.getByRole("link", { name: /Ajouter un résultat/ })).toHaveAttribute("href", "/ajouter");
  });

  it("announces an empty season just above the tabs, with the way to add a result", async () => {
    getSession.mockResolvedValue(session({ athlete: LEA }));
    getAthlete.mockResolvedValue(detail([resultat("2023-10-01")]));
    afficher();

    const link = await screen.findByRole("link", { name: /Ajouter un résultat/ });
    expect(link).toHaveAttribute("href", "/ajouter");
    const notice = screen.getByText(/Pas d'épreuve/).parentElement!;
    expect(notice).toContainElement(link);
    expect(notice.nextElementSibling).toBe(screen.getByTestId("onglets"));
  });

  it("does not call the backend again when the season changes", async () => {
    getSession.mockResolvedValue(session({ athlete: LEA }));
    getAthlete.mockResolvedValue(detail([resultat("2025-10-01"), resultat("2026-10-01"), resultat("2026-10-02")]));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const page = (saison: number) => (
      <QueryClientProvider client={client}>
        <MonEspace seasons={[saison]} federalOnly />
      </QueryClientProvider>
    );
    const { rerender } = render(page(2026));
    expect(await screen.findByTestId("onglets")).toHaveTextContent("2");

    rerender(page(2025));

    expect(screen.getByTestId("onglets")).toHaveTextContent("1");
    expect(getAthlete).toHaveBeenCalledTimes(1);

    rerender(page(2023));

    expect(screen.getByRole("link", { name: /^Voir la saison/ })).toBeInTheDocument();
    expect(getAthlete).toHaveBeenCalledTimes(1);
  });

  it("does not offer another season when the selected one has races", async () => {
    getSession.mockResolvedValue(session({ athlete: LEA }));
    getAthlete.mockResolvedValue(detail([resultat("2026-10-01")]));
    afficher();

    await screen.findByTestId("onglets");
    expect(screen.queryByRole("link", { name: /^Voir la saison/ })).toBeNull();
  });
});
