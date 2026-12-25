import { QueryClient, QueryClientProvider, onlineManager } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi, beforeEach, onTestFinished } from "vitest";
import type { Profile, ProfileMeasurement, TrainingParticipant, TrainingSessionDetail } from "@/lib/types";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

const api = vi.hoisted(() => ({
  getTrainingSession: vi.fn(),
  listProfiles: vi.fn(),
  getSession: vi.fn(),
  getProfile: vi.fn(),
  addProfileMeasurement: vi.fn(),
  listMeasurementEvents: vi.fn(),
}));

vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return { ...original, apiClient: api };
});

import { ApiError } from "@/lib/api/client";
import { rendreAvecRelanceSuspendue } from "@/test/requete-suspendue";
import { toast } from "sonner";
import { DangerConfirmProvider } from "@/components/admin/DangerConfirm";
import { GroupTimedTest } from "./GroupTimedTest";

const profile = (id: number, first: string, last: string): Profile => ({
  id,
  organisation_id: 1,
  first_name: first,
  last_name: last,
  birth_date: null,
  category: null,
  membership_ended_on: null,
  created_at: "2026-01-01T00:00:00Z",
});

const participant = (id: number, present: boolean | null = true): TrainingParticipant => ({
  profile_id: id,
  present,
  added_manually: true,
  category: null,
  created_at: "2026-09-15T10:00:00Z",
  emergency_contact: null,
});

const SESSION: TrainingSessionDetail = {
  id: 9,
  date: "2026-10-21",
  start_time: "18:00:00",
  location: "Piscine",
  session_type: "Natation",
  note: "",
  participant_count: 3,
  group_ids: [],
  recurrence_id: null,
  detached: false,
  coaches: [],
  participants: [participant(1), participant(2), participant(3, false)],
};

const measurement = (tenths: number, event = "50 m"): ProfileMeasurement => ({
  id: 1,
  measured_on: "2026-10-21",
  event,
  duration_tenths: tenths,
  training_session_id: 9,
  created_at: "2026-10-21T18:30:00Z",
});

function show(permissions = ["jeunes:read", "jeunes:write"]) {
  api.getSession.mockResolvedValue({ id: 1, permissions, roles: [] });
  // Le défaut de mutation de `Providers`, sans quoi le hors ligne se comporte autrement.
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { networkMode: "always" } },
  });
  const { unmount } = render(
    <QueryClientProvider client={client}>
      <DangerConfirmProvider>
        <GroupTimedTest sessionId={9} />
      </DangerConfirmProvider>
    </QueryClientProvider>,
  );
  return Object.assign(userEvent.setup(), { unmount });
}

type User = ReturnType<typeof userEvent.setup>;
const seconds = (name: string) => screen.getByRole("textbox", { name: `Secondes de ${name}` });
const minutes = (name: string) => screen.getByRole("textbox", { name: `Minutes de ${name}` });
const send = (user: User) => user.click(screen.getByRole("button", { name: "Enregistrer les tests" }));

async function fillEvent(user: User) {
  await user.type(await screen.findByLabelText("Épreuve"), "50 m");
}

const sentTo = () => api.addProfileMeasurement.mock.calls.map(([id]) => id);

describe("GroupTimedTest", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    api.getTrainingSession.mockResolvedValue(SESSION);
    api.listProfiles.mockResolvedValue([
      profile(1, "Alix", "Martin"),
      profile(2, "Zoé", "Roux"),
      profile(3, "Sam", "Bernard"),
    ]);
    api.listMeasurementEvents.mockResolvedValue(["50 m"]);
    api.addProfileMeasurement.mockResolvedValue({});
  });

  it("liste les inscrits par nom, absents marqués, claviers de durée", async () => {
    show();
    await screen.findByRole("textbox", { name: "Secondes de Alix Martin" });

    expect(screen.getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      expect.stringContaining("Sam Bernard"),
      expect.stringContaining("Alix Martin"),
      expect.stringContaining("Zoé Roux"),
    ]);
    expect(screen.getAllByRole("listitem")[0]).toHaveTextContent("Absent");
    expect(minutes("Alix Martin")).toHaveAttribute("inputmode", "numeric");
    expect(seconds("Alix Martin")).toHaveAttribute("inputmode", "decimal");
  });

  it("affiche la durée comprise avant l'envoi", async () => {
    const user = show();
    await screen.findByRole("textbox", { name: "Secondes de Alix Martin" });

    await user.type(minutes("Alix Martin"), "7");
    await user.type(seconds("Alix Martin"), "5,3");

    expect(screen.getByText("Compris : 7:05,3")).toBeInTheDocument();
    expect(api.addProfileMeasurement).not.toHaveBeenCalled();
  });

  it("envoie les seules lignes remplies, datées de la séance", async () => {
    const user = show();
    await fillEvent(user);
    await user.type(seconds("Alix Martin"), "42,3");

    await send(user);

    await waitFor(() => expect(seconds("Alix Martin")).toHaveValue(""));
    expect(api.addProfileMeasurement.mock.calls).toEqual([
      [1, { measured_on: "2026-10-21", event: "50 m", duration_tenths: 423, training_session_id: 9 }],
    ]);
    expect(screen.getByText("Enregistré : 50 m, 42,3 s")).toBeInTheDocument();
  });

  it("signale une durée illisible sur sa ligne et n'envoie rien", async () => {
    const user = show();
    await fillEvent(user);
    await user.type(seconds("Alix Martin"), "42");
    await user.type(minutes("Zoé Roux"), "7");

    await send(user);

    expect(minutes("Zoé Roux")).toHaveAttribute("aria-invalid", "true");
    expect(seconds("Alix Martin")).not.toHaveAttribute("aria-invalid", "true");
    expect(screen.getByRole("alert")).toHaveTextContent("Durée illisible");
    expect(api.addProfileMeasurement).not.toHaveBeenCalled();
  });

  it("exige l'épreuve", async () => {
    const user = show();
    await screen.findByRole("textbox", { name: "Secondes de Alix Martin" });
    await user.type(seconds("Alix Martin"), "42");

    await send(user);

    expect(screen.getByRole("alert")).toHaveTextContent("Indiquez l'épreuve.");
    expect(api.addProfileMeasurement).not.toHaveBeenCalled();
  });

  it("nomme les durées non enregistrées, les garde, et ne renvoie pas les réussites", async () => {
    api.addProfileMeasurement.mockImplementation(async (id: number) => {
      if (id === 2) throw new ApiError(422, "Refus du serveur.");
      return {};
    });
    const user = show();
    await fillEvent(user);
    await user.type(seconds("Alix Martin"), "42");
    await user.type(seconds("Zoé Roux"), "45");

    await send(user);

    expect(await screen.findByText(/Non enregistré ou non confirmé : Zoé Roux \(45 s, 50 m\)/)).toBeInTheDocument();
    expect(screen.getByText("Non enregistré. Refus du serveur.")).toBeInTheDocument();
    expect(seconds("Zoé Roux")).toHaveValue("45");

    api.addProfileMeasurement.mockResolvedValue({});
    await send(user);

    await waitFor(() => expect(seconds("Zoé Roux")).toHaveValue(""));
    expect(sentTo()).toEqual([1, 2, 2]);
    // Un refus prouve que rien n'est écrit : pas de relecture.
    expect(api.getProfile).not.toHaveBeenCalled();
    expect(screen.queryByText(/La saisie est conservée/)).not.toBeInTheDocument();
  });

  async function sendWithLostReply() {
    api.addProfileMeasurement.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    const user = show();
    await fillEvent(user);
    await user.type(seconds("Alix Martin"), "42");
    await send(user);
    await screen.findByText(/Non confirmé\./);
    return user;
  }

  it("réponse perdue mais écrite : relit et ne renvoie pas", async () => {
    const user = await sendWithLostReply();
    api.getProfile.mockResolvedValue({ measurements: [measurement(420)] });

    await send(user);

    await waitFor(() => expect(seconds("Alix Martin")).toHaveValue(""));
    expect(sentTo()).toEqual([1]);
    expect(screen.getByText("Enregistré : 50 m, 42 s")).toBeInTheDocument();
  });

  it("réponse perdue et rien d'écrit : relit puis renvoie", async () => {
    const user = await sendWithLostReply();
    api.getProfile.mockResolvedValue({ measurements: [] });

    await send(user);

    await waitFor(() => expect(seconds("Alix Martin")).toHaveValue(""));
    expect(sentTo()).toEqual([1, 1]);
  });

  it("relecture impossible : ne renvoie rien et garde le doute", async () => {
    const user = await sendWithLostReply();
    api.getProfile.mockRejectedValueOnce(new TypeError("Failed to fetch"));

    await send(user);
    await waitFor(() => expect(api.getProfile).toHaveBeenCalledTimes(1));
    api.getProfile.mockResolvedValue({ measurements: [measurement(420)] });
    await send(user);

    await waitFor(() => expect(seconds("Alix Martin")).toHaveValue(""));
    expect(sentTo()).toEqual([1]);
  });

  it("saisie corrigée après une réponse perdue : dit ce qui est déjà écrit sans envoyer", async () => {
    const user = await sendWithLostReply();
    api.getProfile.mockResolvedValue({ measurements: [measurement(420)] });
    await user.clear(seconds("Alix Martin"));
    await user.type(seconds("Alix Martin"), "43");

    await send(user);

    expect(await screen.findByText(/Un test précédent était déjà passé/)).toBeInTheDocument();
    expect(seconds("Alix Martin")).toHaveValue("43");
    expect(sentTo()).toEqual([1]);
  });

  it("hors ligne : échoue aussitôt au lieu d'attendre", async () => {
    api.addProfileMeasurement.mockRejectedValue(new TypeError("Failed to fetch"));
    const user = show();
    await fillEvent(user);
    await user.type(seconds("Alix Martin"), "42");
    onlineManager.setOnline(false);
    onTestFinished(() => onlineManager.setOnline(true));

    await send(user);

    expect(await screen.findByText(/Non enregistré ou non confirmé : Alix Martin \(42 s, 50 m\)/)).toBeInTheDocument();
  });

  it("retient la page tant qu'une durée n'est pas enregistrée", async () => {
    const user = show();
    await fillEvent(user);
    const leave = () => {
      const event = new Event("beforeunload", { cancelable: true });
      window.dispatchEvent(event);
      return event.defaultPrevented;
    };
    expect(leave()).toBe(false);
    await user.type(seconds("Alix Martin"), "42");
    expect(leave()).toBe(true);
    await send(user);
    await waitFor(() => expect(leave()).toBe(false));
  });

  it("n'offre aucune saisie sans jeunes:write", async () => {
    show(["jeunes:read"]);

    expect(await screen.findByText(/demande le pouvoir/)).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });

  it("écran quitté pendant l'envoi : rien de plus ne part, l'échec en vol est dit", async () => {
    let fail: (error: Error) => void = () => {};
    api.addProfileMeasurement.mockImplementationOnce(() => new Promise((_, reject) => (fail = reject)));
    const user = show();
    await fillEvent(user);
    await user.type(seconds("Alix Martin"), "42");
    await user.type(seconds("Zoé Roux"), "45");
    await send(user);

    expect(screen.getByLabelText("Épreuve")).toHaveAttribute("readonly");
    user.unmount();
    fail(new ApiError(422, "Refus."));

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Alix Martin : non enregistré. Refus."));
    expect(sentTo()).toEqual([1]);
  });

  it("après un refus, relit la séance : le nouvel essai prend sa date", async () => {
    api.addProfileMeasurement.mockRejectedValueOnce(new ApiError(422, "Pas à cette date."));
    const user = show();
    await fillEvent(user);
    await user.type(seconds("Alix Martin"), "42");
    api.getTrainingSession.mockResolvedValue({ ...SESSION, date: "2026-10-22" });
    await send(user);
    await screen.findByText("Séance du 22/10/2026");

    await send(user);

    await waitFor(() => expect(seconds("Alix Martin")).toHaveValue(""));
    expect(api.addProfileMeasurement.mock.calls[1][1].measured_on).toBe("2026-10-22");
  });

  it("deux envois en doute : reconnaît d'abord celui qui est saisi", async () => {
    api.addProfileMeasurement.mockRejectedValue(new TypeError("Failed to fetch"));
    api.getProfile.mockResolvedValue({ measurements: [] });
    const user = show();
    await fillEvent(user);
    await user.type(seconds("Alix Martin"), "42");
    await send(user);
    await user.clear(seconds("Alix Martin"));
    await user.type(seconds("Alix Martin"), "43");
    await send(user);
    await waitFor(() => expect(sentTo()).toEqual([1, 1]));
    api.getProfile.mockResolvedValue({ measurements: [measurement(420), measurement(430)] });

    await send(user);

    await waitFor(() => expect(seconds("Alix Martin")).toHaveValue(""));
    expect(screen.getByText("Enregistré : 50 m, 43 s")).toBeInTheDocument();
    expect(sentTo()).toEqual([1, 1]);
  });

  it("porte le focus sur le premier champ en faute", async () => {
    const user = show();
    await screen.findByRole("textbox", { name: "Secondes de Alix Martin" });
    await user.type(minutes("Zoé Roux"), "7");

    await send(user);
    expect(screen.getByLabelText("Épreuve")).toHaveFocus();

    await fillEvent(user);
    await send(user);
    expect(minutes("Zoé Roux")).toHaveFocus();
    expect(minutes("Zoé Roux")).toHaveAccessibleDescription(/Durée illisible/);
  });

  it("propose de réessayer quand la séance ne se charge pas", async () => {
    api.getTrainingSession.mockRejectedValueOnce(new ApiError(503, "Indisponible"));
    const user = show();

    await user.click(await screen.findByRole("button", { name: "Réessayer" }));

    expect(await screen.findByRole("textbox", { name: "Secondes de Alix Martin" })).toBeInTheDocument();
  });

  it("ne prend pas une relance suspendue pour une séance absente (#1290)", async () => {
    api.getTrainingSession.mockRejectedValue(new ApiError(503, "Indisponible"));
    api.getSession.mockResolvedValue({ id: 1, permissions: ["jeunes:write"], roles: [] });

    await rendreAvecRelanceSuspendue(
      <DangerConfirmProvider>
        <GroupTimedTest sessionId={9} />
      </DangerConfirmProvider>,
      ["admin-training-session", 9],
    );

    expect(screen.queryByText("Séance introuvable")).not.toBeInTheDocument();
  });

  it("doute levé : un second passage au même temps part bien", async () => {
    api.addProfileMeasurement.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    api.addProfileMeasurement.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    api.getProfile.mockResolvedValueOnce({ measurements: [] });
    const user = show();
    await fillEvent(user);
    await user.type(seconds("Alix Martin"), "42");
    await send(user);
    await send(user);
    await waitFor(() => expect(sentTo()).toEqual([1, 1]));
    api.getProfile.mockResolvedValue({ measurements: [measurement(420)] });
    await send(user);
    await waitFor(() => expect(seconds("Alix Martin")).toHaveValue(""));

    await user.type(seconds("Alix Martin"), "42");
    await send(user);

    await waitFor(() => expect(sentTo()).toEqual([1, 1, 1]));
  });

  it("séance supprimée pendant la saisie : les durées restent lisibles", async () => {
    api.addProfileMeasurement.mockRejectedValue(new ApiError(422, "Refus."));
    const user = show();
    await fillEvent(user);
    await user.type(seconds("Alix Martin"), "42");
    api.getTrainingSession.mockRejectedValue(new ApiError(404, "Absente."));

    await send(user);

    expect(await screen.findByText(/Cette séance n'existe plus/)).toBeInTheDocument();
    expect(seconds("Alix Martin")).toHaveValue("42");
    expect(screen.getByText(/La saisie est conservée/)).toHaveTextContent("Alix Martin (42 s, 50 m)");
  });
});
