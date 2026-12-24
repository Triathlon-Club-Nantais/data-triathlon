import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useMemo, useSyncExternalStore } from "react";

// Stands in for the Next router: a native `replaceState` whose state is not its own (`__NA`)
// is a navigation, and `useSearchParams` follows it.
const url = vi.hoisted(() => ({ search: "", listeners: new Set<() => void>() }));
const replace = vi.hoisted(() => vi.fn());

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace }),
  useSearchParams: () => {
    const search = useSyncExternalStore(
      (listener) => {
        url.listeners.add(listener);
        return () => url.listeners.delete(listener);
      },
      () => url.search,
    );
    return useMemo(() => new URLSearchParams(search), [search]);
  },
}));

vi.mock("@/lib/queries/events", () => ({
  useInfiniteEvents: () => ({
    data: {
      pages: [
        {
          items: [1, 2].map((id) => ({
            id, event_name: `Coupe - ${id}`, event_type: "triathlon-m", event_date: "2026-05-16",
            distance_km: null, is_relay: false, total: 10, tcn_count: 1,
          })),
          total_events: 2,
          total_participations: 20,
        },
      ],
    },
    isPending: false,
  }),
}));

import { EventList } from "./EventList";
import { ResultsFilters } from "./ResultsFilters";

const nativeReplaceState = window.history.replaceState.bind(window.history);

beforeEach(() => {
  nativeReplaceState({ __NA: true }, "", "/resultats");
  url.search = "";
  window.history.replaceState = (data, unused, next) => {
    nativeReplaceState(data, unused, next);
    if (data?.__NA) return;
    act(() => {
      url.search = window.location.search;
      url.listeners.forEach((listener) => listener());
    });
  };
});
afterEach(() => {
  window.history.replaceState = nativeReplaceState;
  nativeReplaceState(null, "", "/");
});

describe("unfolding a competition while typing a search", () => {
  it("keeps the typed filters and the pending search", async () => {
    render(
      <>
        <ResultsFilters />
        <EventList filters={{}} />
      </>,
    );
    const field = screen.getByPlaceholderText("Rechercher un athlète");
    await userEvent.type(field, "mar");
    await userEvent.click(within(screen.getByTestId("epreuves-grille")).getByRole("button", { name: "Coupe" }));

    expect(window.location.search).toBe("?ouverts=1");
    expect(field).toHaveValue("mar");
    await vi.waitFor(() => expect(replace).toHaveBeenLastCalledWith("/resultats?name=mar"));
  });
});
