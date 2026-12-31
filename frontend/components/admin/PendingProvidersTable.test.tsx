import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { ApiError } from "@/lib/api/client";
import type { PendingProvider, SessionUser } from "@/lib/types";

const { listPendingProviders, markProviderHandled, getSession } = vi.hoisted(() => ({
  listPendingProviders: vi.fn(),
  markProviderHandled: vi.fn(),
  getSession: vi.fn(),
}));

vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return {
    ...original,
    apiClient: { listPendingProviders, markProviderHandled, getSession },
  };
});

vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { PendingProvidersTable } from "./PendingProvidersTable";
import { rendreAvecRelanceSuspendue } from "@/test/requete-suspendue";

/** Les deux pouvoirs des signalements sont distincts et attribuables séparément. */
const MODERATEUR: SessionUser = {
  id: 1,
  email: "moi@exemple.fr",
  display_name: "Moi",
  created_at: "2026-01-01T00:00:00Z",
  permissions: ["pending_providers:read", "pending_providers:handle"],
  roles: [],
  groups: [],
  can_administer: true,
  is_member: false,
  athlete: null,
  athlete_claim: null,
  member_request: null,
  can_supervise: false,
};

const LECTEUR: SessionUser = {
  ...MODERATEUR,
  permissions: ["pending_providers:read"],
};

const SIGNALEMENT: PendingProvider = {
  id: 1,
  url: "https://inconnu.example/resultats",
  provider_hint: "inconnu.example",
  reported_at: "2026-08-01T14:54:28Z",
};

function afficher() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <PendingProvidersTable />
    </QueryClientProvider>,
  );
}

describe("PendingProvidersTable", () => {
  it("ne prend pas une relance suspendue pour une liste vide (#1294)", async () => {
    listPendingProviders.mockRejectedValue(new Error("Service indisponible"));

    await rendreAvecRelanceSuspendue(
      <PendingProvidersTable />,
      ["pending-providers"],
    );

    expect(screen.queryByText(/aucun fournisseur signalé/i)).not.toBeInTheDocument();
  });

  beforeEach(() => {
    listPendingProviders.mockReset();
    markProviderHandled.mockReset();
    getSession.mockReset();
    getSession.mockResolvedValue(MODERATEUR);
  });

  it("affiche le numéro de chaque signalement (#1223)", async () => {
    listPendingProviders.mockResolvedValue([
      { ...SIGNALEMENT, id: 26 },
      { ...SIGNALEMENT, id: 27 },
    ]);

    afficher();

    expect(await screen.findByText("n° 26")).toBeInTheDocument();
    expect(screen.getByText("n° 27")).toBeInTheDocument();
  });

  it("turns into cards on its container width", async () => {
    listPendingProviders.mockResolvedValue([SIGNALEMENT]);

    afficher();

    const table = await screen.findByRole("table");
    expect(table).toHaveClass("@max-[44rem]:block");
    expect(table.closest('[class~="@container"]')).not.toBeNull();
    expect(screen.getByText("Signalé le", { selector: "span" })).toHaveClass("@min-[44rem]:hidden");
  });

  it("affiche les signalements", async () => {
    listPendingProviders.mockResolvedValue([SIGNALEMENT]);

    afficher();

    expect(await screen.findByText(SIGNALEMENT.url)).toBeInTheDocument();
  });

  it("dit « aucun signalement » sur une liste vide", async () => {
    listPendingProviders.mockResolvedValue([]);

    afficher();

    expect(await screen.findByText(/aucun fournisseur signalé/i)).toBeInTheDocument();
  });

  it("dit « accès refusé » sur un 403, et non « aucun signalement »", async () => {
    // Le défaut que ce test ferme : sur un refus, `data` est `undefined`, et le
    // composant concluait « rien à traiter ». Un écran qui ment est pire qu'un
    // écran en erreur — le modérateur mal composé n'a aucun moyen de le savoir.
    listPendingProviders.mockRejectedValue(new ApiError(403, "Refusé"));

    afficher();

    expect(await screen.findByText(/accès refusé/i)).toBeInTheDocument();
    expect(screen.queryByText(/aucun fournisseur signalé/i)).not.toBeInTheDocument();
  });

  it("distingue la session expirée du refus de droit", async () => {
    listPendingProviders.mockRejectedValue(new ApiError(401, "Non connecté"));

    afficher();

    expect(await screen.findByText(/session expirée/i)).toBeInTheDocument();
    expect(screen.queryByText(/accès refusé/i)).not.toBeInTheDocument();
  });

  it("offre « Marquer comme traité » à un porteur de pending_providers:handle", async () => {
    listPendingProviders.mockResolvedValue([SIGNALEMENT]);

    afficher();

    expect(await screen.findByRole("button", { name: /traité/i })).toBeInTheDocument();
  });

  it("names the handled report and moves the focus to the queue", async () => {
    listPendingProviders.mockResolvedValueOnce([SIGNALEMENT]).mockResolvedValue([]);
    markProviderHandled.mockResolvedValue(null);
    afficher();

    await userEvent.click(await screen.findByRole("button", { name: /traité/i }));
    await screen.findByText(/aucun fournisseur signalé/i);
    expect(toast.success).toHaveBeenLastCalledWith("Signalement n° 1 (inconnu.example) marqué comme traité.");
    expect(screen.getByRole("group", { name: "Fournisseurs signalés" })).toHaveFocus();
  });

  it("n'offre pas « Marquer comme traité » sans pending_providers:handle", async () => {
    // `pending_providers:read` a ouvert la liste ; le `DELETE` qui retire un
    // signalement exige `pending_providers:handle`, distinct et attribuable
    // séparément. Le bouton offert sans lui ne rend que des 403.
    getSession.mockResolvedValue(LECTEUR);
    listPendingProviders.mockResolvedValue([SIGNALEMENT]);

    afficher();
    await screen.findByText(SIGNALEMENT.url);

    expect(screen.queryByRole("button", { name: /traité/i })).not.toBeInTheDocument();
  });

  it("dit qu'il est en consultation plutôt que de rester muet", async () => {
    getSession.mockResolvedValue(LECTEUR);
    listPendingProviders.mockResolvedValue([SIGNALEMENT]);

    afficher();

    expect(await screen.findByText(/en consultation/i)).toBeInTheDocument();
  });

  it("reste lisible sur une panne réseau", async () => {
    listPendingProviders.mockRejectedValue(new Error("boom"));

    afficher();

    expect(await screen.findByText(/liste indisponible/i)).toBeInTheDocument();
    expect(screen.queryByText(/aucun fournisseur signalé/i)).not.toBeInTheDocument();
  });
});
