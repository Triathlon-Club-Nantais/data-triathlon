import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api/client";

const { getSession } = vi.hoisted(() => ({ getSession: vi.fn() }));
vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return { ...original, apiClient: { ...original.apiClient, getSession } };
});
vi.mock("@/components/layout/DisciplineToggle", () => ({ DisciplineToggle: () => null }));
vi.mock("@/components/dashboard/SeasonSelector", () => ({ SeasonSelector: () => null, SeasonTags: () => null }));

import { EnTeteMonEspace } from "./EnTeteMonEspace";

describe("EnTeteMonEspace: room kept for the filters (#2304)", () => {
  it("keeps it, hidden, while the session loads and drops it once the read failed", async () => {
    let rejeter: (reason: unknown) => void = () => {};
    getSession.mockReturnValue(new Promise((_, reject) => (rejeter = reject)));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <EnTeteMonEspace seasons={[]} selected={[]} />
      </QueryClientProvider>,
    );
    expect(screen.getByTestId("dashboard-toolbar")).not.toBeVisible();

    rejeter(new ApiError(503, "indisponible"));

    await waitFor(() => expect(screen.queryByTestId("dashboard-toolbar")).not.toBeInTheDocument());
    expect(screen.getByRole("heading", { level: 1, name: "Mon espace" })).toBeInTheDocument();
  });
});
