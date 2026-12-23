import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { parseFeed } from "@/lib/calendar/races";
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
