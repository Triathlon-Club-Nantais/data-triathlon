import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { ApiError } from "@/lib/api/client";
import type { AdminActionLogPage } from "@/lib/types";

const { getActionLog } = vi.hoisted(() => ({ getActionLog: vi.fn() }));

vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return { ...original, apiClient: { getActionLog } };
});

let searchParams = new URLSearchParams();
vi.mock("next/navigation", () => ({
  usePathname: () => "/admin/journal",
  useSearchParams: () => searchParams,
}));
const push = vi.spyOn(window.history, "pushState").mockImplementation(() => {});

import { AdminActionLogTable } from "./AdminActionLogTable";
import { rendreAvecRelanceSuspendue } from "@/test/requete-suspendue";

function page(overrides: Partial<AdminActionLogPage> = {}): AdminActionLogPage {
  return {
    entries: [
      {
        id: 1,
        created_at: "2026-08-20T10:15:00Z",
        user_name: "Jean Dupont",
        action: "course.delete",
        entity_type: "course",
        entity_id: 42,
        payload: { name: "Triathlon de Nantes", participations_deleted: 179 },
      },
    ],
    total: 1,
    ...overrides,
  };
}

function afficher(numero?: string) {
  searchParams = new URLSearchParams(numero ? { page: numero } : {});
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return { client, ...render(
    <QueryClientProvider client={client}>
      <AdminActionLogTable />
    </QueryClientProvider>,
  ) };
}

describe("AdminActionLogTable", () => {
  it("ne prend pas une relance suspendue pour une liste vide (#1294)", async () => {
    getActionLog.mockRejectedValue(new Error("Service indisponible"));

    await rendreAvecRelanceSuspendue(
      <AdminActionLogTable />,
      ["admin-action-log"],
    );

    expect(screen.queryByText(/aucune entrée dans le journal/i)).not.toBeInTheDocument();
  });

  beforeEach(() => {
    getActionLog.mockReset();
    push.mockClear();
  });

  it("shows a dash when a single-instance setting has no detail", async () => {
    getActionLog.mockResolvedValue(page({
      entries: [{ ...page().entries[0], action: "site_access.update", entity_type: "site_access_config", entity_id: 1, payload: null }],
    }));

    afficher();

    expect(await screen.findByRole("cell", { name: "—" })).toBeInTheDocument();
  });

  it("affiche une entrée traduite", async () => {
    getActionLog.mockResolvedValue(page());

    afficher();

    expect(await screen.findByText("Suppression d'une épreuve")).toBeInTheDocument();
    expect(screen.getByText("Jean Dupont")).toBeInTheDocument();
    expect(screen.getByText(/Triathlon de Nantes/)).toBeInTheDocument();
  });

  it("shows « Système » as the author of an account deletion (#1326)", async () => {
    getActionLog.mockResolvedValue(page({
      entries: [{
        id: 2,
        created_at: "2026-10-12T10:15:00Z",
        user_name: "Bénévoles (accès partagé)",
        action: "account.delete",
        entity_type: "user",
        entity_id: 7,
        payload: { origin: "request", entra_oids: [] },
      }],
    }));

    afficher();

    expect(await screen.findByText("Suppression d'un compte")).toBeInTheDocument();
    expect(screen.getByText("Système")).toBeInTheDocument();
    expect(screen.queryByText("Bénévoles (accès partagé)")).not.toBeInTheDocument();
  });

  it("affiche un état vide", async () => {
    getActionLog.mockResolvedValue(page({ entries: [], total: 0 }));

    afficher();

    expect(await screen.findByText(/aucune entrée/i)).toBeInTheDocument();
  });

  it("dit en français qu'un refus a empêché la lecture", async () => {
    getActionLog.mockRejectedValue(new ApiError(403, "Vous n'avez pas les droits nécessaires."));

    afficher();

    expect(await screen.findByText(/accès refusé/i)).toBeInTheDocument();
  });

  it("désactive « Précédent » sur la première page et écrit la suivante dans l'URL", async () => {
    getActionLog.mockResolvedValue(page({ total: 45 }));

    afficher();
    await screen.findByText("Suppression d'une épreuve");

    expect(screen.getByRole("button", { name: /précédent/i })).toBeDisabled();

    await userEvent.click(screen.getByRole("button", { name: /suivant/i }));

    expect(push).toHaveBeenCalledWith(null, "", "/admin/journal?page=2");
  });

  it("reads the page it is given, so that Back returns to it", async () => {
    getActionLog.mockResolvedValue(page({ total: 45 }));

    afficher("2");
    await screen.findByText(/Page 2 sur/);
    expect(getActionLog).toHaveBeenCalledWith(2, expect.any(Number));

    await userEvent.click(screen.getByRole("button", { name: /précédent/i }));
    expect(push).toHaveBeenCalledWith(null, "", "/admin/journal");
  });

  it("falls back to page 1 on an unreadable page number", async () => {
    getActionLog.mockResolvedValue(page());

    afficher("abc");
    await waitFor(() => expect(getActionLog).toHaveBeenCalledWith(1, expect.any(Number)));
  });

  it("does not call the log empty when only the page is", async () => {
    getActionLog.mockResolvedValue(page({ entries: [], total: 45 }));

    afficher("99");
    await userEvent.click(await screen.findByRole("button", { name: "Revenir à la première page" }));

    expect(push).toHaveBeenCalledWith(null, "", "/admin/journal");
    expect(screen.queryByText(/aucune entrée/i)).not.toBeInTheDocument();
  });
});
