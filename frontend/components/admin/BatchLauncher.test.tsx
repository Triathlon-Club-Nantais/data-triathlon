import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { toast } from "sonner";
import { ApiError } from "@/lib/api/client";
import type { BatchRun, SessionUser } from "@/lib/types";

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

const { launchBatch, listBatchRuns, getSession, listProviders } = vi.hoisted(() => ({
  launchBatch: vi.fn(),
  listBatchRuns: vi.fn(),
  getSession: vi.fn(),
  listProviders: vi.fn(),
}));

vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return {
    ...original,
    apiClient: { launchBatch, listBatchRuns, getSession, listProviders },
  };
});

import { BatchLauncher } from "./BatchLauncher";
import { DangerConfirmProvider } from "./DangerConfirm";

const SESSION = (permissions: string[]): SessionUser =>
  ({
    id: 1,
    email: "admin@exemple.fr",
    display_name: "Admin",
    roles: [],
    permissions,
  }) as unknown as SessionUser;

const RUN = (surcharges: Partial<BatchRun> = {}): BatchRun => ({
  id: 1284,
  label: "batch · production · rescrape · b7c1f2e4",
  state: "completed",
  outcome: "success",
  started_at: "2026-08-08T18:00:23Z",
  duration_s: 240,
  triggered_by: "ui",
  report_available: true,
  external_url: "https://github.com/un-club/un-depot/actions/runs/1284",
  ...surcharges,
});

function afficher() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <DangerConfirmProvider>
        <BatchLauncher />
      </DangerConfirmProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  getSession.mockResolvedValue(SESSION(["batch:run", "batch:read"]));
  listBatchRuns.mockResolvedValue([]);
  listProviders.mockResolvedValue(["klikego", "chronoplace", "oktime"]);
  launchBatch.mockResolvedValue({ correlation_id: "b7c1f2e4", state: "pending" });
});

/** Sans filtre ni simulation, le lancement passe par la confirmation (#2049). */
async function lancerSansLimite(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: /lancer/i }));
  await user.click(
    within(await screen.findByRole("dialog")).getByRole("button", { name: /lancer/i }),
  );
}

describe("BatchLauncher", () => {
  it("confirme une reprise sans limite, et « Renoncer » n'envoie rien", async () => {
    const user = userEvent.setup();
    afficher();

    await user.click(await screen.findByRole("button", { name: /lancer/i }));
    const dialogue = await screen.findByRole("dialog");
    expect(dialogue).toHaveAccessibleDescription(/toutes les épreuves/i);
    await user.click(within(dialogue).getByRole("button", { name: "Renoncer" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(launchBatch).not.toHaveBeenCalled();
  });

  it.each([
    ["un fournisseur", async (user: ReturnType<typeof userEvent.setup>) => {
      await user.click(await screen.findByRole("combobox"));
      await user.click(await screen.findByRole("option", { name: "Klikego" }));
    }],
    ["une ancienneté", async (user: ReturnType<typeof userEvent.setup>) => {
      await user.type(screen.getByLabelText(/ancienneté/i), "30");
    }],
    ["un nombre maximum", async (user: ReturnType<typeof userEvent.setup>) => {
      await user.type(screen.getByLabelText(/nombre maximum/i), "50");
    }],
    ["la simulation", async (user: ReturnType<typeof userEvent.setup>) => {
      await user.click(screen.getByLabelText(/simulation/i));
    }],
  ])("lance directement avec %s", async (_, regler) => {
    const user = userEvent.setup();
    afficher();
    const bouton = await screen.findByRole("button", { name: /lancer/i });

    await regler(user);
    await user.click(bouton);

    await waitFor(() => expect(launchBatch).toHaveBeenCalled());
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("lance une reprise avec les filtres saisis", async () => {
    const user = userEvent.setup();
    afficher();

    // Le fournisseur se choisit dans la liste du registre backend, affichée
    // sous son nom commercial ; c'est le slug qui part au lancement.
    await user.click(await screen.findByRole("combobox"));
    await user.click(await screen.findByRole("option", { name: "Klikego" }));
    await user.type(screen.getByLabelText(/nombre maximum/i), "50");
    await user.click(screen.getByLabelText(/simulation/i));
    await user.click(screen.getByRole("button", { name: /lancer/i }));

    await waitFor(() =>
      expect(launchBatch).toHaveBeenCalledWith({
        mode: "rescrape",
        provider: "klikego",
        limit: 50,
        dry_run: true,
      }),
    );
  });

  it("n'envoie pas les filtres laissés vides", async () => {
    const user = userEvent.setup();
    afficher();

    await lancerSansLimite(user);

    await waitFor(() =>
      expect(launchBatch).toHaveBeenCalledWith({ mode: "rescrape", dry_run: false }),
    );
  });

  it("n'envoie jamais la base visée", async () => {
    // Elle vient du réglage de l'instance. Un champ ici permettrait à
    // l'administration de la preview d'écrire chez les adhérents.
    const user = userEvent.setup();
    afficher();

    await lancerSansLimite(user);

    await waitFor(() => expect(launchBatch).toHaveBeenCalled());
    expect(launchBatch.mock.calls[0][0]).not.toHaveProperty("target");
    expect(screen.queryByLabelText(/base|cible|production/i)).toBeNull();
  });

  it("désactive le lancement pendant qu'une exécution tourne", async () => {
    listBatchRuns.mockResolvedValue([RUN({ state: "running", outcome: null })]);
    afficher();

    await waitFor(() =>
      expect(screen.getByRole("button", { name: /lancer/i })).toHaveAttribute("aria-disabled", "true"),
    );
  });

  it("réaffiche le message du serveur tel qu'il est rendu", async () => {
    // Le backend nomme le fournisseur fautif et énumère les connus. Le
    // réécrire ici perdrait exactement ce qui rend l'erreur réparable.
    const message =
      "Fournisseur inconnu : « kliego ». Connus : klikego, chronoplace, oktime.";
    launchBatch.mockRejectedValue(new ApiError(422, message));
    const user = userEvent.setup();
    afficher();

    await lancerSansLimite(user);

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(message));
  });

  it("n'interroge pas la liste sans le pouvoir de la lire", async () => {
    // Un porteur de `batch:run` seul verrait sinon un bloc en 403 à la place
    // de l'état courant.
    getSession.mockResolvedValue(SESSION(["batch:run"]));
    afficher();

    await screen.findByRole("button", { name: /lancer/i });
    await waitFor(() => expect(getSession).toHaveBeenCalled());
    expect(listBatchRuns).not.toHaveBeenCalled();
  });

  it("dit qu'il lance à l'aveugle sans le pouvoir de lire l'état courant", async () => {
    // Sans la liste, `enCours` vaut toujours `false` : le garde-fou est absent,
    // et le taire laissait croire à un plateau libre (ADM-2).
    getSession.mockResolvedValue(SESSION(["batch:run"]));
    afficher();

    expect(
      await screen.findByText(/Impossible de savoir si un batch tourne déjà/),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /lancer/i })).not.toHaveAttribute("aria-disabled", "true");
  });

  it("ne dit rien de tel quand la liste est lisible", async () => {
    afficher();

    await screen.findByRole("button", { name: /lancer/i });
    await waitFor(() => expect(listBatchRuns).toHaveBeenCalled());
    expect(screen.queryByText(/Impossible de savoir/)).toBeNull();
  });

  it("keeps the focus on the button after a confirmed launch (#2074)", async () => {
    listBatchRuns.mockResolvedValueOnce([]).mockResolvedValue([RUN({ state: "running", outcome: null })]);
    const user = userEvent.setup();
    afficher();

    await lancerSansLimite(user);

    await screen.findByText(/un batch est déjà en cours/i);
    const button = screen.getByRole("button", { name: "Lancer la reprise" });
    expect(button).toHaveFocus();
    expect(button).toHaveAttribute("aria-disabled", "true");
    // Inactif, il ne relance pas.
    await user.keyboard("{Enter}");
    expect(launchBatch).toHaveBeenCalledTimes(1);
    expect(button).toHaveClass("max-sm:min-h-11");
  });

  it("lets the keyboard retry after a refused launch (#2074)", async () => {
    let refuse = () => {};
    launchBatch.mockReturnValueOnce(
      new Promise((_resolve, reject) => { refuse = () => reject(new ApiError(409, "Un batch est déjà en cours.")); }),
    );
    const user = userEvent.setup();
    afficher();

    await user.click(await screen.findByLabelText(/simulation/i));
    await user.click(screen.getByRole("button", { name: "Lancer la reprise" }));
    // En attente, le bouton reste focalisable : un `disabled` natif perdrait le focus.
    expect(await screen.findByRole("button", { name: "Lancement…" })).not.toHaveAttribute("disabled");
    refuse();
    await waitFor(() => expect(toast.error).toHaveBeenCalled());

    expect(screen.getByRole("button", { name: "Lancer la reprise" })).toHaveFocus();
    await user.keyboard("{Enter}");
    await waitFor(() => expect(launchBatch).toHaveBeenCalledTimes(2));
  });
});
