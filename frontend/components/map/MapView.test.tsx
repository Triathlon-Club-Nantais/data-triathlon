import { describe, expect, it, vi, beforeEach, afterEach } from "vitest";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { queryKeys } from "@/lib/queries/keys";
import type { GeoEvent } from "@/lib/types";
import { rendreAvecRelanceSuspendue } from "@/test/requete-suspendue";

const { getEventsGeo, dragging, fitBounds } = vi.hoisted(() => ({
  getEventsGeo: vi.fn(),
  fitBounds: vi.fn(),
  dragging: { enable: vi.fn(), disable: vi.fn() },
}));
vi.mock("@/lib/api/client", async (originale) => {
  const reel = await originale<typeof import("@/lib/api/client")>();
  return { ...reel, apiClient: { getEventsGeo } };
});

// Leaflet manipule la géométrie du conteneur, que jsdom ne mesure pas. Seule la
// composition nous intéresse ici : les états, la microcopie et la liste jumelle.
// `dragging` est une référence stable (hors de la factory) : `useMap()` doit
// rendre le **même** objet à chaque appel pour que les tests puissent asserter
// ses appels — sinon `VerrouGlisse` verrouille/déverrouille un mock jetable et
// rien ne prouve qu'il agit vraiment sur la carte.
const conteneur = document.createElement("div");
const zoomDeCarte = { getContainer: () => conteneur, getZoom: vi.fn(() => 7), on: vi.fn(), off: vi.fn() };
vi.mock("react-leaflet", () => ({
  MapContainer: ({ children }: { children?: React.ReactNode }) => <div data-testid="carte">{children}</div>,
  TileLayer: () => null,
  CircleMarker: ({ children }: { children?: React.ReactNode }) => <div>{children}</div>,
  Popup: ({ children }: { children?: React.ReactNode }) => <div>{children}</div>,
  useMap: () => ({ fitBounds, dragging, ...zoomDeCarte }),
}));

import { MapView as Carte, rayonCercle } from "./MapView";

function pointeurGrossier() {
  const matchMedia = vi.fn().mockReturnValue({ matches: true });
  vi.stubGlobal("matchMedia", matchMedia);
  return matchMedia;
}

describe("rayonCercle", () => {
  it("ne descend jamais sous 12 px — 24 px de diamètre, le plancher tactile WCAG 2.2 2.5.8 (#479)", () => {
    expect(rayonCercle(1, 1000)).toBeGreaterThanOrEqual(12);
  });

  it("reste borné à 40 px pour la plus grosse épreuve", () => {
    expect(rayonCercle(1000, 1000)).toBe(40);
  });
});

function epreuve(over: Partial<GeoEvent> = {}): GeoEvent {
  return { course_id: 42, event_name: "Triathlon de Nantes", event_date: "2026-06-14", event_type: "triathlon", count: 320, tcn_count: 2, lat: 47.2, lon: -1.5, ...over };
}

function MapView({ scope, seasons = [2025] }: { scope?: string; seasons?: number[] }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={client}>
      <Carte scope={scope} seasons={seasons} />
    </QueryClientProvider>
  );
}

describe("MapView", () => {
  beforeEach(() => {
    getEventsGeo.mockReset();
    fitBounds.mockReset();
    dragging.enable.mockReset();
    dragging.disable.mockReset();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("shows a skeleton while pending, a suspended retry included", async () => {
    getEventsGeo.mockRejectedValue(new Error("réseau"));
    const { container } = await rendreAvecRelanceSuspendue(<Carte seasons={[2025]} />, ["events-geo"]);

    expect(container.querySelector('[data-slot="skeleton"]')).toBeInTheDocument();
    expect(screen.queryByText(/Aucune épreuve/)).not.toBeInTheDocument();
  });

  it("asks the API for the selected seasons and scope", async () => {
    getEventsGeo.mockResolvedValue([epreuve()]);
    render(<MapView scope="club" seasons={[2025, 2024]} />);

    await screen.findByTestId("carte");
    expect(getEventsGeo).toHaveBeenCalledWith({ scope: "club", seasons: [2025, 2024] });
  });

  it("names the empty season", async () => {
    getEventsGeo.mockResolvedValue([]);
    render(<MapView seasons={[2024]} />);

    expect(await screen.findByText(/la saison 2024 — 2025/)).toBeInTheDocument();
  });

  it("frames the displayed races, leaving a very distant one out of the initial view", async () => {
    getEventsGeo.mockResolvedValue([
      epreuve(),
      epreuve({ course_id: 2, lat: 48.1, lon: -1.7 }),
      epreuve({ course_id: 3, event_name: "Tahiti", lat: -17.5, lon: -149.5 }),
    ]);
    render(<MapView />);

    await waitFor(() => expect(fitBounds).toHaveBeenCalled());
    const bounds = fitBounds.mock.lastCall![0];
    expect(bounds.getSouth()).toBeCloseTo(47.2);
    expect(bounds.getWest()).toBeCloseTo(-1.7);
    // Toujours sur la carte et dans la liste : seul le cadrage l'ignore.
    expect(screen.getAllByRole("link", { name: "Tahiti" }).length).toBeGreaterThan(0);
  });

  it("overlaps the tiles only at a fractional zoom", async () => {
    getEventsGeo.mockResolvedValue([epreuve()]);
    zoomDeCarte.getZoom.mockReturnValueOnce(7.5);
    render(<MapView />);

    await waitFor(() => expect(conteneur).toHaveClass("tcn-zoom-fractionnaire"));
    const ajuster = zoomDeCarte.on.mock.lastCall![1];
    ajuster();
    expect(conteneur).not.toHaveClass("tcn-zoom-fractionnaire");
  });

  it("invite à ajouter une épreuve quand la carte est vide", async () => {
    getEventsGeo.mockResolvedValue([]);
    render(<MapView />);

    expect(await screen.findByRole("link", { name: /ajouter/i })).toHaveAttribute("href", "/ajouter");
  });

  it("dit ce qui a échoué et offre de réessayer", async () => {
    getEventsGeo.mockRejectedValueOnce(new Error("réseau"));
    render(<MapView />);

    const reessayer = await screen.findByRole("button", { name: "Réessayer" });
    expect(screen.getByText(/n'ont pas pu être chargés/)).toBeInTheDocument();

    getEventsGeo.mockResolvedValue([epreuve()]);
    await userEvent.click(reessayer);

    expect(await screen.findByTestId("carte")).toBeInTheDocument();
    expect(getEventsGeo).toHaveBeenCalledTimes(2);
  });

  it("retries the season list that failed with the map", async () => {
    getEventsGeo.mockRejectedValue(new Error("réseau"));
    const listSeasons = vi.fn().mockRejectedValue(new Error("réseau"));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    function Seasons() {
      useQuery({ queryKey: queryKeys.seasons(undefined), queryFn: listSeasons });
      return null;
    }
    render(
      <QueryClientProvider client={client}>
        <Seasons />
        <Carte seasons={[2025]} />
      </QueryClientProvider>,
    );

    await userEvent.click(await screen.findByRole("button", { name: "Réessayer" }));
    await waitFor(() => expect(listSeasons).toHaveBeenCalledTimes(2));
  });

  // Leaflet est simulé : seule la classe qui enferme ses z-index est vérifiable ici.
  it("keeps the Leaflet layers under the menus of the page", async () => {
    getEventsGeo.mockResolvedValue([epreuve()]);
    render(<MapView />);
    expect((await screen.findByTestId("carte")).parentElement).toHaveClass("isolate");
  });

  it("parle d'épreuves, comme le reste de l'écran, et jamais de courses", async () => {
    getEventsGeo.mockResolvedValue([]);
    render(<MapView />);

    await screen.findByRole("link", { name: /ajouter/i });
    expect(document.body.textContent).not.toMatch(/course/i);
  });

  it("le nom de l'épreuve, dans la popup, mène à sa fiche", async () => {
    // La liste de repli porte le même lien (#495 volet 2) — les deux existent.
    getEventsGeo.mockResolvedValue([epreuve({ course_id: 42 })]);
    render(<MapView />);

    const carte = await screen.findByTestId("carte");
    expect(within(carte).getByRole("link", { name: "Triathlon de Nantes" })).toHaveAttribute(
      "href",
      "/courses/42",
    );
  });

  it("sur pointeur grossier, exige un geste délibéré avant de glisser la carte", async () => {
    // ACT-10 (1) : un doigt posé pour défiler la page déplaçait la carte à la
    // place — piège de défilement classique (WCAG 2.2 2.5.7).
    pointeurGrossier();
    getEventsGeo.mockResolvedValue([epreuve()]);
    render(<MapView />);
    await screen.findByTestId("carte");

    // `VerrouGlisse` (enfant de `MapContainer`) verrouille dans un `useEffect`,
    // flushé après le commit — `findByTestId` résout dès que le DOM porte le
    // testid, un instant plus tôt. Sans `waitFor`, l'assertion course contre
    // cet effet (#808, même piège que #801).
    await waitFor(() => expect(dragging.disable).toHaveBeenCalled());
    expect(dragging.enable).not.toHaveBeenCalled();

    const voile = screen.getByRole("button", { name: "Toucher pour activer la carte" });
    await userEvent.click(voile);

    expect(screen.queryByRole("button", { name: "Toucher pour activer la carte" })).not.toBeInTheDocument();
    await waitFor(() => expect(dragging.enable).toHaveBeenCalled());
  });

  it("sur pointeur fin, ne pose aucun voile et laisse la carte se glisser", async () => {
    getEventsGeo.mockResolvedValue([epreuve()]);
    render(<MapView />);

    await screen.findByTestId("carte");
    expect(screen.queryByRole("button", { name: "Toucher pour activer la carte" })).not.toBeInTheDocument();
    await waitFor(() => expect(dragging.enable).toHaveBeenCalled());
    expect(dragging.disable).not.toHaveBeenCalled();
  });
});
