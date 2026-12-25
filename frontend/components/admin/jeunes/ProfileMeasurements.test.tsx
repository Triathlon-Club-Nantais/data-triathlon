import { QueryClient, QueryClientProvider, onlineManager } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi, beforeEach, onTestFinished } from "vitest";
import type { ProfileMeasurement, TrainingSession } from "@/lib/types";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

const { addProfileMeasurement, deleteProfileMeasurement, listMeasurementEvents, listTrainingSessions } =
  vi.hoisted(() => ({
    addProfileMeasurement: vi.fn(),
    deleteProfileMeasurement: vi.fn(),
    listMeasurementEvents: vi.fn(),
    listTrainingSessions: vi.fn(),
  }));

vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return {
    ...original,
    apiClient: {
      addProfileMeasurement,
      deleteProfileMeasurement,
      listMeasurementEvents,
      listTrainingSessions,
    },
  };
});

import { DangerConfirmProvider } from "@/components/admin/DangerConfirm";
import { ProfileMeasurements } from "./ProfileMeasurements";

function test(id: number, event: string, measuredOn: string, tenths: number): ProfileMeasurement {
  return {
    id,
    measured_on: measuredOn,
    event,
    duration_tenths: tenths,
    training_session_id: null,
    created_at: "2026-10-01T10:00:00Z",
  };
}

const SEANCE: TrainingSession = {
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
};

function afficher(measurements: ProfileMeasurement[], peutEcrire = true) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { networkMode: "always" } },
  });
  return render(
    <QueryClientProvider client={client}>
      <DangerConfirmProvider>
        <ProfileMeasurements profileId={4} measurements={measurements} peutEcrire={peutEcrire} />
      </DangerConfirmProvider>
    </QueryClientProvider>,
  );
}

describe("ProfileMeasurements", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    listMeasurementEvents.mockResolvedValue(["50 m nage libre"]);
    listTrainingSessions.mockResolvedValue([]);
    addProfileMeasurement.mockResolvedValue({});
  });

  it("hors ligne, l'envoi échoue au lieu de rester en attente", async () => {
    addProfileMeasurement.mockRejectedValue(new Error("Erreur réseau"));
    const user = userEvent.setup();
    afficher([]);
    await user.type(screen.getByLabelText("Épreuve"), "Cooper");
    await user.type(screen.getByLabelText("Durée"), "42");
    onlineManager.setOnline(false);
    onTestFinished(() => onlineManager.setOnline(true));

    await user.click(screen.getByRole("button", { name: "Enregistrer le test" }));

    await waitFor(() => expect(addProfileMeasurement).toHaveBeenCalled());
  });

  it("groupe les tests par épreuve, durées formatées", () => {
    afficher([
      test(1, "50 m nage libre", "2026-09-10", 423),
      test(2, "50 m nage libre", "2026-10-10", 410),
      test(3, "Cooper", "2026-10-11", 4623),
    ]);

    expect(screen.getByRole("heading", { name: "50 m nage libre" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Cooper" })).toBeInTheDocument();
    expect(screen.getAllByRole("list")).toHaveLength(2);
    expect(screen.getByText(/42,3 s/)).toBeInTheDocument();
    expect(screen.getByText(/7:42,3/)).toBeInTheDocument();
  });

  it("garde l'ordre de l'API avec deux épreuves entrelacées", () => {
    afficher([
      test(1, "Cooper", "2026-09-10", 4623),
      test(2, "50 m nage libre", "2026-09-11", 423),
      test(3, "Cooper", "2026-10-11", 4500),
    ]);

    expect(screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual([
      "Cooper",
      "50 m nage libre",
    ]);
    expect(within(screen.getAllByRole("list")[0]).getAllByRole("listitem")).toHaveLength(2);
  });

  it("mentionne la séance seulement quand le test en a une", () => {
    afficher([
      { ...test(1, "Cooper", "2026-09-10", 4623), training_session_id: 5 },
      test(2, "Cooper", "2026-10-11", 4500),
    ]);

    const [avec, sans] = screen.getAllByRole("listitem");
    expect(avec).toHaveTextContent("en séance");
    expect(sans).not.toHaveTextContent("en séance");
  });

  it("supprime le test après confirmation, pas après renoncement", async () => {
    deleteProfileMeasurement.mockResolvedValue(undefined);
    const user = userEvent.setup();
    afficher([test(7, "Cooper", "2026-10-11", 4623)]);
    const supprimer = () => screen.getByRole("button", { name: /Supprimer le test Cooper/ });

    await user.click(supprimer());
    await user.click(await screen.findByRole("button", { name: "Renoncer" }));
    expect(deleteProfileMeasurement).not.toHaveBeenCalled();

    await user.click(supprimer());
    const dialogue = await screen.findByRole("dialog");
    await user.click(within(dialogue).getByRole("button", { name: "Supprimer" }));
    await waitFor(() => expect(deleteProfileMeasurement).toHaveBeenCalledWith(4, 7));
  });

  it("dit qu'il n'y a aucun test", () => {
    afficher([]);
    expect(screen.getByText("Aucun test chronométré pour l'instant.")).toBeInTheDocument();
  });

  it("enregistre une durée lue en dixièmes, épreuve sans ses blancs de bord", async () => {
    const user = userEvent.setup();
    afficher([]);

    await user.type(screen.getByLabelText("Épreuve"), "  Cooper ");
    await user.type(screen.getByLabelText("Durée"), "7:42,3");
    await user.click(screen.getByRole("button", { name: "Enregistrer le test" }));

    await waitFor(() =>
      expect(addProfileMeasurement).toHaveBeenCalledWith(4, {
        measured_on: expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/),
        event: "Cooper",
        duration_tenths: 4623,
        training_session_id: null,
      }),
    );
  });

  it("montre la durée comprise pendant la saisie, et rien tant qu'elle est illisible", async () => {
    const user = userEvent.setup();
    afficher([]);
    const champ = screen.getByLabelText("Durée");
    // Le clavier décimal d'un iPhone n'a pas les deux-points de « 7:42 ».
    expect(champ).not.toHaveAttribute("inputmode");

    await user.type(champ, "742");
    expect(screen.getByText("Compris : 12:22")).toBeInTheDocument();

    await user.clear(champ);
    await user.type(champ, "7:");
    expect(screen.queryByText(/Compris/)).not.toBeInTheDocument();
    await user.type(champ, "42");
    expect(screen.getByText("Compris : 7:42")).toBeInTheDocument();
  });

  it("garde l'épreuve et la séance après un enregistrement, et vide la durée", async () => {
    listTrainingSessions.mockResolvedValue([SEANCE]);
    const user = userEvent.setup();
    afficher([]);

    await user.selectOptions(await screen.findByLabelText("Séance"), "9");
    await user.type(screen.getByLabelText("Épreuve"), "Cooper");
    await user.type(screen.getByLabelText("Durée"), "7:42");
    await user.click(screen.getByRole("button", { name: "Enregistrer le test" }));

    await waitFor(() => expect(screen.getByLabelText("Durée")).toHaveValue(""));
    expect(screen.getByLabelText("Épreuve")).toHaveValue("Cooper");
    expect(screen.getByLabelText("Séance")).toHaveValue("9");
  });

  it("refuse une durée illisible sans appeler l'API", async () => {
    const user = userEvent.setup();
    afficher([]);

    await user.type(screen.getByLabelText("Épreuve"), "Cooper");
    await user.type(screen.getByLabelText("Durée"), "7:75");
    await user.click(screen.getByRole("button", { name: "Enregistrer le test" }));

    expect(screen.getByText("Durée illisible. Exemples : 42,3 ou 7:42.")).toBeInTheDocument();
    expect(screen.getByLabelText("Durée")).toHaveAttribute("aria-invalid", "true");
    expect(addProfileMeasurement).not.toHaveBeenCalled();
  });

  it("sans droit d'écriture, ni formulaire ni suppression", () => {
    afficher([test(1, "Cooper", "2026-10-11", 4623)], false);

    expect(screen.queryByLabelText("Durée")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Supprimer/ })).not.toBeInTheDocument();
  });

  it("n'offre pas de champ Séance sans séance ce jour", async () => {
    afficher([]);
    await waitFor(() => expect(listTrainingSessions).toHaveBeenCalled());
    expect(screen.queryByLabelText("Séance")).not.toBeInTheDocument();
  });

  it("rattache le test à la séance choisie", async () => {
    listTrainingSessions.mockResolvedValue([SEANCE]);
    const user = userEvent.setup();
    afficher([]);

    await user.selectOptions(await screen.findByLabelText("Séance"), "9");
    await user.type(screen.getByLabelText("Épreuve"), "Cooper");
    await user.type(screen.getByLabelText("Durée"), "42,3");
    await user.click(screen.getByRole("button", { name: "Enregistrer le test" }));

    await waitFor(() =>
      expect(addProfileMeasurement).toHaveBeenCalledWith(
        4,
        expect.objectContaining({ duration_tenths: 423, training_session_id: 9 }),
      ),
    );
  });

  it("sous trois tests d'une épreuve, une ligne discrète remplace la courbe", () => {
    afficher([test(1, "Cooper", "2026-09-10", 4623), test(2, "Cooper", "2026-10-11", 4500)]);

    expect(screen.getByText("Courbe à partir de trois tests.")).toBeInTheDocument();
    expect(screen.queryByText("Pas encore assez de tests")).not.toBeInTheDocument();
  });

  it("graduations de l'axe arrondies à la seconde", () => {
    const { container } = afficher([
      test(1, "Cooper", "2026-09-10", 4623),
      test(2, "Cooper", "2026-10-10", 4500),
      test(3, "Cooper", "2026-10-11", 4400),
    ]);

    const ticks = container.querySelectorAll("[data-tick]");
    expect(ticks.length).toBeGreaterThan(0);
    for (const tick of ticks) expect(tick.textContent).not.toContain(",");
  });

  it("refuse une épreuve faite de blancs sans appeler l'API", async () => {
    const user = userEvent.setup();
    afficher([]);

    await user.type(screen.getByLabelText("Épreuve"), "   ");
    await user.type(screen.getByLabelText("Durée"), "42,3");
    await user.click(screen.getByRole("button", { name: "Enregistrer le test" }));

    expect(screen.getByRole("alert")).toHaveTextContent("Indiquez l'épreuve.");
    const champ = screen.getByLabelText("Épreuve");
    expect(champ).toHaveAttribute("aria-invalid", "true");
    expect(champ.getAttribute("aria-describedby")).toBeTruthy();
    expect(addProfileMeasurement).not.toHaveBeenCalled();
  });

  it("aide de durée et cible tactile du bouton", () => {
    afficher([]);
    expect(screen.getByText("En secondes (42,3), min:s (7:42) ou h:min:s (1:02:05)")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Enregistrer le test" })).toHaveClass("tcn-cible-tactile");
  });
});
