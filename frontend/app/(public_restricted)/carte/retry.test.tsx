import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

// À part de `page.test.tsx`, qui simule `MapView` : ici la requête partagée doit être la vraie.
const { getEventsGeo, listSeasons } = vi.hoisted(() => ({ getEventsGeo: vi.fn(), listSeasons: vi.fn() }));
vi.mock("@/lib/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api/client")>()),
  apiClient: { getEventsGeo, listSeasons },
}));
vi.mock("react-leaflet", () => ({
  MapContainer: ({ children }: { children?: React.ReactNode }) => <div data-testid="carte">{children}</div>,
  TileLayer: () => null,
  CircleMarker: () => null,
  Popup: () => null,
  useMap: () => ({ fitBounds: vi.fn(), dragging: { enable: vi.fn(), disable: vi.fn() }, getContainer: () => document.createElement("div"), getZoom: () => 7, on: vi.fn(), off: vi.fn() }),
}));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => "/carte",
}));

import CartePage from "./page";

it("retries the map by itself when it fails once after the seasons answered", async () => {
  let failMap = () => {};
  getEventsGeo
    .mockImplementationOnce(() => new Promise((_, reject) => { failMap = () => reject(new Error("502")); }))
    .mockResolvedValue([
      { course_id: 1, event_name: "Triathlon de Test", event_date: "2026-06-14", event_type: "triathlon", count: 3, tcn_count: 1, lat: 47.2, lon: -1.5 },
    ]);
  let answerSeasons = () => {};
  listSeasons.mockImplementation(() => new Promise((resolve) => { answerSeasons = () => resolve([]); }));
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: 3, retryDelay: 1 } } })}>
      <CartePage />
    </QueryClientProvider>,
  );
  await vi.waitFor(() => expect(getEventsGeo).toHaveBeenCalledTimes(1));
  answerSeasons();
  await screen.findByRole("button", { name: /choisir les saisons/ });
  failMap();
  expect(await screen.findByTestId("carte")).toBeInTheDocument();
  expect(getEventsGeo).toHaveBeenCalledTimes(2);
});
