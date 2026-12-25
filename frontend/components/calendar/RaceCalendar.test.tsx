import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render as renderBare, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { parseFeed } from "@/lib/calendar/races";

const { getSession } = vi.hoisted(() => ({ getSession: vi.fn() }));
vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return { ...original, apiClient: { ...original.apiClient, getSession } };
});

vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(window.location.search) }));

import { RaceCalendar } from "./RaceCalendar";

vi.mock("./RaceMap", () => ({ RaceMap: () => <div data-testid="map" /> }));

const race = (over: Record<string, unknown>) => ({
  date: "2027-05-15",
  department: "44",
  kind: "Triathlon",
  formats: "S, M",
  registrationStatus: "non_verifie",
  coords: [47.2, -1.5],
  ...over,
});

const races = parseFeed({
  events: [
    race({
      id: "a",
      name: "Triathlon de Vertou",
      town: "Vertou",
      registrationStatus: "ouvert",
      registrationUrl: "https://example.org/go",
      registrationEvidence: "preuve",
      lastCheckedAt: "2026-12-18T23:29:00+01:00",
    }),
    race({ id: "b", name: "Swimrun de Pornic", date: "2027-06-01", coords: null }),
  ],
})!;

function render(ui: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return renderBare(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

beforeEach(() => {
  document.cookie = "tcn_logged_in=1; path=/";
  window.history.replaceState(null, "", "/calendrier");
  getSession.mockReset().mockResolvedValue({ athlete: null, permissions: [], roles: [], groups: [] });
});

describe("RaceCalendar", () => {
  it("groups by month and offers registration only when verified open", () => {
    render(<RaceCalendar races={races} />);

    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual(["mai 2027", "juin 2027"]);
    expect(screen.getByRole("link", { name: "S'inscrire : Triathlon de Vertou" })).toHaveAttribute(
      "href",
      "https://example.org/go",
    );
    expect(screen.getAllByRole("link", { name: /S'inscrire/ })).toHaveLength(1);
    expect(screen.getByText("Vérifié le 18/12/2026")).toBeInTheDocument();
    expect(screen.getByText("Commune à confirmer", { exact: false })).toBeInTheDocument();
  });

  it("announces the filtered count and resets from the empty state", async () => {
    const user = userEvent.setup();
    render(<RaceCalendar races={races} />);
    expect(screen.getByRole("status")).toHaveTextContent("2 épreuves");

    await user.type(screen.getByRole("searchbox"), "zzz");
    expect(screen.getByRole("status")).toHaveTextContent("0 épreuve");
    expect(screen.getByRole("button", { name: "Exporter (.ics)" })).toBeDisabled();

    await user.click(screen.getByRole("button", { name: "Réinitialiser les filtres" }));
    expect(screen.getByRole("status")).toHaveTextContent("2 épreuves");
  });

  it("filters by registration status", async () => {
    const user = userEvent.setup();
    render(<RaceCalendar races={races} />);

    await user.click(screen.getByRole("combobox", { name: "État des inscriptions" }));
    await user.click(await screen.findByRole("option", { name: "Inscriptions ouvertes" }));

    expect(screen.getByRole("status")).toHaveTextContent("1 épreuve");
    expect(screen.queryByRole("heading", { name: "Swimrun de Pornic" })).not.toBeInTheDocument();
  });

  it("says how many races are missing from the map", async () => {
    const user = userEvent.setup();
    render(<RaceCalendar races={races} />);

    await user.click(screen.getByRole("button", { name: "Carte" }));

    expect(await screen.findByTestId("map")).toBeInTheDocument();
    expect(screen.getByText(/1 épreuve sans position ne figure pas sur la carte/)).toBeInTheDocument();
  });

  it("downloads the shown races and keeps the blob URL until the next tick", async () => {
    // Safari loses the download when the URL is revoked in the same tick.
    const revoke = vi.fn();
    vi.stubGlobal("URL", Object.assign(class extends URL {}, { createObjectURL: () => "blob:ics", revokeObjectURL: revoke }));
    let revokedAtClick = true;
    let downloaded = "";
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      downloaded = `${this.download} ${this.href}`;
      revokedAtClick = revoke.mock.calls.length > 0;
    });
    render(<RaceCalendar races={races} />);
    vi.useFakeTimers();

    fireEvent.click(screen.getByRole("button", { name: "Exporter (.ics)" }));

    expect(downloaded).toBe("calendrier-tcn.ics blob:ics");
    expect(revokedAtClick).toBe(false);
    expect(revoke).not.toHaveBeenCalled();
    vi.runAllTimers();
    expect(revoke).toHaveBeenCalledWith("blob:ics");

    vi.useRealTimers();
    click.mockRestore();
    vi.unstubAllGlobals();
  });
});

describe("RaceCalendar address (#2179)", () => {
  it("writes the search, the filters and the view without a history entry, and takes them back on reset", async () => {
    const user = userEvent.setup();
    window.history.replaceState(null, "", "/calendrier?autre=1");
    const entries = window.history.length;
    render(<RaceCalendar races={races} />);
    expect(window.location.search).toBe("?autre=1");

    await user.type(screen.getByRole("searchbox"), "vertou");
    await user.click(screen.getByRole("combobox", { name: "État des inscriptions" }));
    await user.click(await screen.findByRole("option", { name: "Inscriptions non vérifiées" }));
    await user.click(screen.getByRole("button", { name: "Carte" }));

    expect(Object.fromEntries(new URLSearchParams(window.location.search))).toEqual({
      autre: "1", q: "vertou", inscriptions: "non_verifie", vue: "carte",
    });
    expect(window.history.length).toBe(entries);

    await user.click(screen.getByRole("button", { name: "Réinitialiser les filtres" }));
    expect(window.location.search).toBe("?autre=1&vue=carte");
  });

  it("puts the filters back when the navigation link clears the address", () => {
    window.history.replaceState(null, "", "/calendrier?q=pornic");
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const page = () => (
      <QueryClientProvider client={client}>
        <RaceCalendar races={races} />
      </QueryClientProvider>
    );
    const { rerender } = renderBare(page());

    window.history.replaceState(null, "", "/calendrier");
    rerender(page());

    expect(screen.getByRole("searchbox")).toHaveValue("pornic");
    expect(window.location.search).toBe("?q=pornic");
  });

  it("opens a shared link on the same view", async () => {
    window.history.replaceState(null, "", "/calendrier?q=pornic&departement=44&discipline=Triathlon&vue=carte");
    render(<RaceCalendar races={races} />);

    expect(screen.getByRole("searchbox")).toHaveValue("pornic");
    expect(screen.getByRole("status")).toHaveTextContent("1 épreuve");
    expect(screen.getByRole("combobox", { name: "Département" })).toHaveTextContent("Loire-Atlantique (44)");
    expect(await screen.findByTestId("map")).toBeInTheDocument();
  });

  it("ignores unknown values", () => {
    window.history.replaceState(null, "", "/calendrier?departement=99&discipline=xx&inscriptions=zz&vue=yy");
    render(<RaceCalendar races={races} />);

    expect(screen.getByRole("status")).toHaveTextContent("2 épreuves");
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
    expect(screen.getByRole("button", { name: "Filtres" })).toBeInTheDocument();
  });
});

describe("RaceCalendar filters on phones (#2179)", () => {
  it("folds the three lists under a button that says its state and how many are active", async () => {
    const user = userEvent.setup();
    window.history.replaceState(null, "", "/calendrier?q=triathlon&departement=44&inscriptions=ouvert");
    render(<RaceCalendar races={races} />);

    const button = screen.getByRole("button", { name: "Filtres (2 actifs)" });
    expect(button).toHaveAttribute("aria-expanded", "false");
    const panel = document.getElementById(button.getAttribute("aria-controls")!)!;
    expect(panel).toContainElement(screen.getByRole("combobox", { name: "Département" }));
    expect(panel).not.toContainElement(screen.getByRole("searchbox"));
    expect(panel).toHaveClass("hidden", "sm:contents");

    await user.click(button);
    expect(button).toHaveAttribute("aria-expanded", "true");
    expect(panel).not.toHaveClass("hidden");
  });
});

describe("RaceCalendar goal link (#2174)", () => {
  const LINK = { name: /^En faire mon objectif/ };
  const feed = parseFeed({
    events: [
      race({ id: "tri/nantes#s", name: "Triathlon de Nantes", date: "2027-05-15" }),
      race({ id: "next", name: "Saison suivante", date: "2027-09-12" }),
      race({
        id: "off", name: "Annulée", date: "2027-06-01", registrationStatus: "annule",
        registrationEvidence: "preuve", lastCheckedAt: "2026-12-18", officialUrl: "https://example.org/",
      }),
    ],
  })!;
  const attached = { athlete: { id: 42, prenom: "Léa", nom: "Martin" }, permissions: [], roles: [], groups: [] };

  beforeEach(() => vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-25T10:00:00Z") }));
  afterEach(() => vi.useRealTimers());

  it("leads a member to the goal form, only from a race of the season that still stands", async () => {
    getSession.mockResolvedValue(attached);
    render(<RaceCalendar races={feed} />);

    expect(await screen.findByRole("link", { name: "En faire mon objectif : Triathlon de Nantes" })).toHaveAttribute(
      "href",
      "/mon-espace?onglet=objectifs&epreuve=tri%2Fnantes%23s",
    );
    expect(screen.getAllByRole("link", LINK)).toHaveLength(1);
  });

  it("stays hidden from an account without an athlete page", async () => {
    render(<RaceCalendar races={feed} />);
    await vi.waitFor(() => expect(getSession).toHaveBeenCalled());
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(screen.queryByRole("link", LINK)).toBeNull();
  });
});
