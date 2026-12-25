import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, it, expect, vi } from "vitest";
import { currentSeason, seasonLabel } from "@/lib/utils/season";
import { queryKeys } from "@/lib/queries/keys";
import { scopeFromParam } from "@/lib/scope";

// `MapView` est un composant client lourd (Leaflet, fetch) sans rapport avec
// ce qui est testé ici — la scission de la frontière `Suspense`, pas le rendu
// de la carte elle-même. La timing réelle de `Suspense` (le titre qui peint
// avant la carte) ne s'observe pas en jsdom, où `next/dynamic` résout tout de
// façon synchrone quel que soit le découpage des frontières ; elle se
// vérifie par lecture du HTML servi (voir la revue manuelle de la PR).
vi.mock("@/components/map/MapView", () => ({
  MapView: ({ seasons }: { seasons: number[] }) => <div data-testid="map-view">{seasons.join(",")}</div>,
}));

const { search, listSeasons } = vi.hoisted(() => ({
  search: { value: "" },
  listSeasons: vi.fn(),
}));
vi.mock("@/lib/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api/client")>()),
  apiClient: { listSeasons },
}));

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(search.value),
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => "/carte",
}));

import CartePage from "./page";

function afficher(client = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  render(
    <QueryClientProvider client={client}>
      <CartePage />
    </QueryClientProvider>,
  );
}

describe("CartePage", () => {
  beforeEach(() => {
    search.value = "";
    listSeasons.mockResolvedValue([{ start_year: 2024, label: "Saison 2024 — 2025", event_count: 3 }]);
  });

  it("rend le titre et la bascule de portée sans attendre le chargement du chunk carte", () => {
    // `MapView` est chargé via `next/dynamic({ssr:false})`, un import
    // asynchrone même une fois mocké : `render()` ne le résout pas tout seul.
    // Le titre, lui, ne doit dépendre d'aucune résolution asynchrone.
    afficher();

    expect(screen.getByText("Carte des épreuves")).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Portée" })).toBeInTheDocument();
  });

  it("rend la carte une fois son chunk résolu", async () => {
    afficher();

    expect(await screen.findByTestId("map-view")).toBeInTheDocument();
  });

  it("defaults to the current season, with the season selector", async () => {
    afficher();

    expect(await screen.findByTestId("map-view")).toHaveTextContent(String(currentSeason()));
    expect(
      await screen.findByRole("button", { name: `${seasonLabel(currentSeason())} : choisir les saisons` }),
    ).toBeInTheDocument();
  });

  it("says so and offers a retry when the season list alone fails", async () => {
    listSeasons.mockRejectedValueOnce(new Error("down"));
    afficher();

    expect(await screen.findByText(/Les filtres de saison n'ont pas pu être chargés/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Réessayer" }));
    expect(await screen.findByRole("button", { name: /choisir les saisons/ })).toBeInTheDocument();
    expect(screen.queryByText(/n'ont pas pu être chargés/)).not.toBeInTheDocument();
  });

  it("leaves the message to the map when it failed too", async () => {
    listSeasons.mockRejectedValue(new Error("down"));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    await client.prefetchQuery({
      queryKey: queryKeys.eventsGeo(scopeFromParam(null), [currentSeason()]),
      queryFn: () => Promise.reject(new Error("down")),
    });
    afficher(client);

    await screen.findByTestId("map-view");
    await waitFor(() => expect(client.getQueryState(queryKeys.seasons(scopeFromParam(null)))?.status).toBe("error"));
    expect(screen.queryByText(/n'ont pas pu être chargés/)).not.toBeInTheDocument();
  });

  it("reads ?seasons= from the address", async () => {
    search.value = "seasons=2024,2023";
    afficher();

    expect(await screen.findByTestId("map-view")).toHaveTextContent("2024,2023");
  });
});
