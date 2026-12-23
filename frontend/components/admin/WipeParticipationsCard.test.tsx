import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { ApiError } from "@/lib/api/client";
import type { SessionUser } from "@/lib/types";

const { getParticipationsWipeImpact, wipeAllParticipations, getSession, toastError, toastSuccess } =
  vi.hoisted(() => ({
    getParticipationsWipeImpact: vi.fn(),
    wipeAllParticipations: vi.fn(),
    getSession: vi.fn(),
    toastError: vi.fn(),
    toastSuccess: vi.fn(),
  }));

vi.mock("sonner", () => ({ toast: { error: toastError, success: toastSuccess } }));

vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return {
    ...original,
    apiClient: { getParticipationsWipeImpact, wipeAllParticipations, getSession },
  };
});

import { WipeParticipationsCard } from "./WipeParticipationsCard";

const RIEN_A_LA_MAIN = { manual_entries: 0, locked_results: 0, composed_relays: 0, pending_claims: 0 };

function session(permissions: string[]): SessionUser {
  return {
    id: 1,
    email: "admin@exemple.fr",
    display_name: "Admin",
    created_at: "2026-01-01T00:00:00Z",
    permissions,
    roles: [],
    groups: [],
    can_administer: true,
    is_member: false,
    athlete: null,
    athlete_claim: null,
    member_request: null,
    can_supervise: false,
  };
}

let client: QueryClient;

function afficher() {
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <WipeParticipationsCard />
    </QueryClientProvider>,
  );
}

describe("WipeParticipationsCard (#384)", () => {
  beforeEach(() => {
    getParticipationsWipeImpact.mockReset();
    wipeAllParticipations.mockReset();
    getSession.mockReset();
    toastError.mockReset();
    toastSuccess.mockReset();
  });

  it("reste invisible sans le pouvoir", async () => {
    getSession.mockResolvedValue(session([]));

    afficher();

    await waitFor(() =>
      expect(client.getQueryState(["session"])?.status).toBe("success"),
    );
    expect(screen.queryByText(/purger les résultats/i)).not.toBeInTheDocument();
  });

  it("propose le geste au porteur du pouvoir", async () => {
    getSession.mockResolvedValue(session(["participations:wipe_all"]));

    afficher();

    expect(await screen.findByText(/purger les résultats/i)).toBeInTheDocument();
  });

  it("ne chiffre rien tant que la modale n'est pas ouverte", async () => {
    getSession.mockResolvedValue(session(["participations:wipe_all"]));
    getParticipationsWipeImpact.mockResolvedValue({ participations: 412, athletes: 37, ...RIEN_A_LA_MAIN });

    afficher();
    const ouvrir = await screen.findByRole("button", { name: /purger tous les résultats/i });

    expect(getParticipationsWipeImpact).not.toHaveBeenCalled();

    await userEvent.click(ouvrir);

    await waitFor(() => expect(getParticipationsWipeImpact).toHaveBeenCalled());
  });

  it.each([
    [1, 1, /1 résultat sera détruit/, /1 fiche athlète sera retirée/],
    [0, 0, /0 résultat sera détruit/, /0 fiche athlète sera retirée/],
    [2, 2, /2 résultats seront détruits/, /2 fiches athlète seront retirées/],
    [412, 37, /412 résultats seront détruits/, /37 fiches athlète seront retirées/],
  ])(
    "accorde le verbe avec le nombre annoncé (%i, %i)",
    async (participations, athletes, phraseResultats, phraseCoureurs) => {
      getSession.mockResolvedValue(session(["participations:wipe_all"]));
      getParticipationsWipeImpact.mockResolvedValue({ participations, athletes, ...RIEN_A_LA_MAIN });

      afficher();
      await userEvent.click(
        await screen.findByRole("button", { name: /purger tous les résultats/i }),
      );

      const annonce = await screen.findByRole("list");
      expect(annonce).toHaveTextContent(phraseResultats);
      expect(annonce).toHaveTextContent(phraseCoureurs);
    },
  );

  it("n'active pas la purge quand le chiffrage échoue", async () => {
    getSession.mockResolvedValue(session(["participations:wipe_all"]));
    getParticipationsWipeImpact.mockRejectedValue(new ApiError(500, "Panne"));

    afficher();
    await userEvent.click(await screen.findByRole("button", { name: /purger tous les résultats/i }));

    expect(await screen.findByText(/ampleur.*n'a pas pu être chiffrée/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /purger définitivement/i })).toBeDisabled();
  });

  it("le bouton de confirmation reste désactivé sans avoir tapé SUPPRIMER", async () => {
    getSession.mockResolvedValue(session(["participations:wipe_all"]));
    getParticipationsWipeImpact.mockResolvedValue({ participations: 412, athletes: 37, ...RIEN_A_LA_MAIN });

    afficher();
    await userEvent.click(await screen.findByRole("button", { name: /purger tous les résultats/i }));
    await screen.findByText(/412/);

    expect(screen.getByRole("button", { name: /purger définitivement/i })).toBeDisabled();
  });

  it("s'active une fois SUPPRIMER tapé, et purge à la confirmation en annonçant le décompte réel", async () => {
    getSession.mockResolvedValue(session(["participations:wipe_all"]));
    getParticipationsWipeImpact.mockResolvedValue({ participations: 412, athletes: 37, ...RIEN_A_LA_MAIN });
    wipeAllParticipations.mockResolvedValue({
      participations_deleted: 412,
      athletes_purged: 37,
      courses_reset: 12,
    });

    afficher();
    await userEvent.click(await screen.findByRole("button", { name: /purger tous les résultats/i }));
    await screen.findByText(/412/);
    await userEvent.type(screen.getByLabelText(/tapez/i), "SUPPRIMER");

    await userEvent.click(screen.getByRole("button", { name: /purger définitivement/i }));

    await waitFor(() => expect(wipeAllParticipations).toHaveBeenCalled());
    expect(toastSuccess).toHaveBeenCalledWith(
      "412 résultats supprimés, 37 fiches athlète purgées.",
    );
  });

  it.each([
    [0, "0 résultat supprimé, 0 fiche athlète purgée."],
    [1, "1 résultat supprimé, 1 fiche athlète purgée."],
    [2, "2 résultats supprimés, 2 fiches athlète purgées."],
  ])("accorde le bilan de la purge à %i (#1142)", async (n, bilan) => {
    getSession.mockResolvedValue(session(["participations:wipe_all"]));
    getParticipationsWipeImpact.mockResolvedValue({ participations: 412, athletes: 37, ...RIEN_A_LA_MAIN });
    wipeAllParticipations.mockResolvedValue({
      participations_deleted: n,
      athletes_purged: n,
      courses_reset: 12,
    });

    afficher();
    await userEvent.click(await screen.findByRole("button", { name: /purger tous les résultats/i }));
    await screen.findByText(/412/);
    await userEvent.type(screen.getByLabelText(/tapez/i), "SUPPRIMER");
    await userEvent.click(screen.getByRole("button", { name: /purger définitivement/i }));

    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith(bilan));
  });

  it("une saisie approximative ne suffit pas", async () => {
    getSession.mockResolvedValue(session(["participations:wipe_all"]));
    getParticipationsWipeImpact.mockResolvedValue({ participations: 412, athletes: 37, ...RIEN_A_LA_MAIN });

    afficher();
    await userEvent.click(await screen.findByRole("button", { name: /purger tous les résultats/i }));
    await screen.findByText(/412/);
    await userEvent.type(screen.getByLabelText(/tapez/i), "supprimer");

    expect(screen.getByRole("button", { name: /purger définitivement/i })).toBeDisabled();
  });

  it("dit en français qu'un refus de droits a bloqué la purge", async () => {
    getSession.mockResolvedValue(session(["participations:wipe_all"]));
    getParticipationsWipeImpact.mockResolvedValue({ participations: 3, athletes: 1, ...RIEN_A_LA_MAIN });
    wipeAllParticipations.mockRejectedValue(
      new ApiError(403, "Vous n'avez pas les droits nécessaires."),
    );

    afficher();
    await userEvent.click(await screen.findByRole("button", { name: /purger tous les résultats/i }));
    await screen.findByText(/^3$|3 résultat/);
    await userEvent.type(screen.getByLabelText(/tapez/i), "SUPPRIMER");
    await userEvent.click(screen.getByRole("button", { name: /purger définitivement/i }));

    await waitFor(() =>
      expect(toastError).toHaveBeenCalledWith("Vous n'avez pas les droits nécessaires."),
    );
  });

  it("oublie le mot tapé si on renonce puis rouvre", async () => {
    getSession.mockResolvedValue(session(["participations:wipe_all"]));
    getParticipationsWipeImpact.mockResolvedValue({ participations: 412, athletes: 37, ...RIEN_A_LA_MAIN });

    afficher();
    await userEvent.click(await screen.findByRole("button", { name: /Purger tous les résultats/ }));
    await userEvent.type(await screen.findByLabelText(/Tapez/), "SUPPRIMER");
    await userEvent.click(screen.getByRole("button", { name: "Renoncer" }));
    await userEvent.click(await screen.findByRole("button", { name: /Purger tous les résultats/ }));
    expect(
      (await screen.findByRole("button", { name: "Purger définitivement" })).hasAttribute("disabled"),
    ).toBe(true);
  });

  it("n'offre aucune annulation : le geste est irréversible", async () => {
    getSession.mockResolvedValue(session(["participations:wipe_all"]));
    getParticipationsWipeImpact.mockResolvedValue({ participations: 3, athletes: 1, ...RIEN_A_LA_MAIN });

    afficher();
    await userEvent.click(await screen.findByRole("button", { name: /purger tous les résultats/i }));

    expect(await screen.findByText(/irréversible/i)).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /annuler la purge|rétablir|restaurer/i }),
    ).not.toBeInTheDocument();
  });

  it("annonce ce qu'aucune source ne republiera, et tait ce qui vaut zéro (#1972)", async () => {
    getSession.mockResolvedValue(session(["participations:wipe_all"]));
    getParticipationsWipeImpact.mockResolvedValue({
      participations: 5,
      athletes: 1,
      manual_entries: 3,
      locked_results: 1,
      composed_relays: 0,
      pending_claims: 2,
    });

    afficher();
    await userEvent.click(await screen.findByRole("button", { name: /purger tous les résultats/i }));

    expect(await screen.findByText(/ne seront pas réimportés/i)).toBeInTheDocument();
    const lignes = screen.getAllByRole("listitem").map((ligne) => ligne.textContent);
    expect(lignes).toEqual(
      expect.arrayContaining([
        "3 saisies manuelles",
        "1 résultat rattaché à la main",
        "2 réclamations en attente",
      ]),
    );
    expect(lignes.join()).not.toMatch(/relais/);
  });
});
