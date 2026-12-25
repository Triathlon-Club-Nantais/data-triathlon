import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi, beforeEach, onTestFinished } from "vitest";
import type { Profile, TrainingSession, TrainingSessionDetail } from "@/lib/types";

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
import { toast } from "sonner";

const { push } = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const { getTrainingSession, updateTrainingSession, listProfiles, listTrainingGroups } = vi.hoisted(() => ({
  getTrainingSession: vi.fn(),
  updateTrainingSession: vi.fn(),
  listProfiles: vi.fn(),
  listTrainingGroups: vi.fn(),
}));

vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return {
    ...original,
    apiClient: { getTrainingSession, updateTrainingSession, listProfiles, listTrainingGroups },
  };
});

import { DangerConfirmProvider } from "@/components/admin/DangerConfirm";
import { EntrainementDetailDialog } from "./EntrainementDetailDialog";

const SEANCE: TrainingSession = {
  id: 1,
  date: "2026-10-14",
  start_time: "14:00:00",
  location: "Piscine",
  session_type: null,
  note: "",
  participant_count: 0,
  group_ids: [7],
  recurrence_id: null,
  detached: false,
  coaches: [],
};

const ALIX: Profile = {
  id: 42,
  organisation_id: 1,
  first_name: "Alix",
  last_name: "Martin",
  birth_date: null,
  category: null,
  membership_ended_on: null,
  created_at: "2026-01-01T00:00:00Z",
};

const VIDE: TrainingSessionDetail = { ...SEANCE, participants: [] };
const INSCRITE: TrainingSessionDetail = {
  ...SEANCE,
  group_ids: [7, 8],
  participant_count: 1,
  participants: [
    { profile_id: 42, present: null, added_manually: false, category: null, created_at: "2026-10-10T10:00:00Z", emergency_contact: null },
  ],
};

function afficher(onOpenChange = vi.fn()) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <DangerConfirmProvider>
        <EntrainementDetailDialog entrainement={SEANCE} peutEcrire open onOpenChange={onOpenChange} />
      </DangerConfirmProvider>
    </QueryClientProvider>,
  );
}

describe("EntrainementDetailDialog, groupes visés (#1291)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    listProfiles.mockResolvedValue([ALIX]);
    listTrainingGroups.mockResolvedValue([
      { id: 7, name: "Benjamins", member_count: 0 },
      { id: 8, name: "Minimes", member_count: 1 },
    ]);
    getTrainingSession.mockResolvedValue(VIDE);
  });

  it("coche les groupes déjà visés et en ajoute un second", async () => {
    updateTrainingSession.mockResolvedValue(INSCRITE);
    afficher();

    expect(await screen.findByRole("checkbox", { name: "Benjamins" })).toBeChecked();
    expect(screen.getByRole("dialog")).toHaveClass("max-h-[85dvh]", "overflow-y-auto");
    await userEvent.click(screen.getByRole("checkbox", { name: "Minimes" }));
    getTrainingSession.mockResolvedValue(INSCRITE);
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));

    await waitFor(() =>
      expect(updateTrainingSession).toHaveBeenCalledWith(1, expect.objectContaining({ group_ids: [7, 8] })),
    );
    expect(await screen.findByText("Alix Martin")).toBeInTheDocument();
  });

  it("n'envoie aucun groupe quand la liste des groupes n'a pas pu être chargée", async () => {
    listTrainingGroups.mockRejectedValue(new Error("panne"));
    updateTrainingSession.mockResolvedValue(VIDE);
    afficher();

    await userEvent.click(await screen.findByRole("button", { name: "Enregistrer" }));

    await waitFor(() => expect(updateTrainingSession).toHaveBeenCalled());
    expect(updateTrainingSession.mock.calls[0][1]).not.toHaveProperty("group_ids");
  });
});

describe("EntrainementDetailDialog, saisie en cours", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    listProfiles.mockResolvedValue([]);
    listTrainingGroups.mockResolvedValue([]);
    getTrainingSession.mockResolvedValue(VIDE);
  });

  const confirmation = () => screen.findByRole("dialog", { name: "Quitter sans enregistrer ?" });

  it("place « Ouvrir l'appel » avant le formulaire", async () => {
    afficher();

    const lien = await screen.findByRole("link", { name: "Ouvrir l'appel" });
    expect(lien).toHaveClass("tcn-cible-tactile");
    expect(
      lien.compareDocumentPosition(screen.getByLabelText("Lieu")) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  it("se ferme sans question quand rien n'a changé", async () => {
    const onOpenChange = vi.fn();
    afficher(onOpenChange);
    await screen.findByLabelText("Lieu");

    await userEvent.keyboard("{Escape}");

    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("demande confirmation avant de perdre une modification", async () => {
    const onOpenChange = vi.fn();
    afficher(onOpenChange);
    await userEvent.type(await screen.findByLabelText("Lieu"), " nord");

    await userEvent.keyboard("{Escape}");
    await userEvent.click(within(await confirmation()).getByRole("button", { name: "Continuer la modification" }));
    expect(onOpenChange).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Lieu")).toHaveValue("Piscine nord");

    await userEvent.keyboard("{Escape}");
    await userEvent.click(
      within(await confirmation()).getByRole("button", { name: "Quitter sans enregistrer" }),
    );
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
  });

  it("demande la même confirmation avant d'ouvrir l'appel", async () => {
    afficher();
    await userEvent.type(await screen.findByLabelText("Lieu"), " nord");

    await userEvent.click(screen.getByRole("link", { name: "Ouvrir l'appel" }));
    const dialogue = await confirmation();
    expect(push).not.toHaveBeenCalled();
    await userEvent.click(within(dialogue).getByRole("button", { name: "Quitter sans enregistrer" }));

    await waitFor(() => expect(push).toHaveBeenCalledWith("/encadrement/jeunes/appel/1"));
  });

  it("ne demande plus rien une fois la modification enregistrée, mais redemande si elle échoue", async () => {
    updateTrainingSession.mockRejectedValueOnce(new Error("Refusé")).mockResolvedValue(VIDE);
    const onOpenChange = vi.fn();
    afficher(onOpenChange);
    await userEvent.type(await screen.findByLabelText("Lieu"), " nord");

    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Refusé"));
    await userEvent.keyboard("{Escape}");
    await userEvent.click(within(await confirmation()).getByRole("button", { name: "Continuer la modification" }));

    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Séance modifiée."));
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
  });

  it("demande encore tant que l'enregistrement n'a pas abouti", async () => {
    updateTrainingSession.mockReturnValue(new Promise(() => {}));
    const onOpenChange = vi.fn();
    afficher(onOpenChange);
    await userEvent.type(await screen.findByLabelText("Lieu"), " nord");
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
    await waitFor(() => expect(updateTrainingSession).toHaveBeenCalled());

    await userEvent.keyboard("{Escape}");

    expect(await confirmation()).toBeInTheDocument();
    expect(onOpenChange).not.toHaveBeenCalled();
  });

  it("asks before the browser Back button discards a change, and keeps what was typed (#2050)", async () => {
    history.pushState(null, "", "/avant");
    history.pushState(null, "", "/calendrier");
    const router = vi.fn();
    window.addEventListener("popstate", router);
    onTestFinished(() => window.removeEventListener("popstate", router));
    afficher();
    await userEvent.type(await screen.findByLabelText("Lieu"), " nord");

    act(() => history.back());
    const dialog = await confirmation();
    await waitFor(() => expect(location.pathname).toBe("/calendrier"));
    await userEvent.click(within(dialog).getByRole("button", { name: "Continuer la modification" }));
    expect(screen.getByLabelText("Lieu")).toHaveValue("Piscine nord");
    expect(router).not.toHaveBeenCalled();

    act(() => history.back());
    await userEvent.click(within(await confirmation()).getByRole("button", { name: "Quitter sans enregistrer" }));
    await waitFor(() => expect(router).toHaveBeenCalledTimes(1));
    expect(location.pathname).toBe("/avant");
  });

  it("asks nothing for a jump to an anchor of the page (#2050)", async () => {
    afficher();
    await userEvent.type(await screen.findByLabelText("Lieu"), " nord");

    act(() => void window.dispatchEvent(new PopStateEvent("popstate")));

    expect(screen.queryByText("Quitter sans enregistrer ?")).not.toBeInTheDocument();
  });

  it("warns on tab close only with an unsaved change (#2050)", async () => {
    const closing = () => !window.dispatchEvent(new Event("beforeunload", { cancelable: true }));
    afficher();
    const place = await screen.findByLabelText("Lieu");
    expect(closing()).toBe(false);
    await userEvent.type(place, " nord");
    expect(closing()).toBe(true);
  });
});
