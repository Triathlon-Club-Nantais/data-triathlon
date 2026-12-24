import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { describe, it, expect, vi } from "vitest";

const { getSession } = vi.hoisted(() => ({ getSession: vi.fn() }));
vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return {
    ...original,
    apiClient: {
      getSession,
      listBatchRuns: vi.fn().mockResolvedValue([]),
      listProviders: vi.fn().mockResolvedValue([]),
    },
  };
});

import { DangerConfirmProvider } from "@/components/admin/DangerConfirm";
import AdminBatchesPage from "./page";

function afficher(permissions: string[]) {
  getSession.mockResolvedValue({ id: 1, email: "a@exemple.fr", display_name: "A", roles: [], permissions });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <DangerConfirmProvider>
        <AdminBatchesPage />
      </DangerConfirmProvider>
    </QueryClientProvider>,
  );
}

describe("page /admin/batches (#2026)", () => {
  it("shows the history without any launch form when only `batch:read` is held", async () => {
    afficher(["batch:read"]);

    expect(await screen.findByText("Aucun lancement")).toBeInTheDocument();
    expect(screen.getByText(/en consultation/)).toHaveTextContent("« Lancer un batch »");
    expect(screen.queryByRole("heading", { name: "Reprise de la base" })).not.toBeInTheDocument();
    expect(screen.queryByText(/Le traitement continue/)).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Import d'un fichier" })).not.toBeInTheDocument();
  });

  it("only says access is refused when neither permission is held", async () => {
    afficher(["feedback:read"]);

    expect(await screen.findByText(/lancer ou consulter les batches/)).toBeInTheDocument();
    expect(screen.queryByText(/en consultation/)).not.toBeInTheDocument();
  });

  it("offers both launch forms with `batch:run`", async () => {
    afficher(["batch:run", "batch:read"]);

    expect(await screen.findByRole("heading", { name: "Reprise de la base" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Import d'un fichier" })).toBeInTheDocument();
    expect(screen.getByText(/Le traitement continue/)).toBeInTheDocument();
    expect(await screen.findByText("Aucun lancement")).toBeInTheDocument();
    expect(screen.queryByText(/en consultation/)).not.toBeInTheDocument();
  });
});
