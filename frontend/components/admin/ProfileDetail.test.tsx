import { QueryClient, QueryClientProvider, focusManager } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi, beforeEach, afterEach, onTestFinished } from "vitest";
import type { ProfileDetail as ProfileDetailType, SessionUser } from "@/lib/types";

const { push } = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

const {
  getProfile,
  updateProfile,
  addProfileLogEntry,
  getSession,
  listTrainingGroups,
  addTrainingGroupMember,
  removeTrainingGroupMember,
  listMeasurementEvents,
  listTrainingSessions,
} = vi.hoisted(() => ({
  getProfile: vi.fn(),
  updateProfile: vi.fn(),
  addProfileLogEntry: vi.fn(),
  getSession: vi.fn(),
  listTrainingGroups: vi.fn(),
  addTrainingGroupMember: vi.fn(),
  removeTrainingGroupMember: vi.fn(),
  listMeasurementEvents: vi.fn().mockResolvedValue([]),
  listTrainingSessions: vi.fn().mockResolvedValue([]),
}));

vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return {
    ...original,
    apiClient: {
      getProfile,
      updateProfile,
      addProfileLogEntry,
      getSession,
      listTrainingGroups,
      addTrainingGroupMember,
      removeTrainingGroupMember,
      listMeasurementEvents,
      listTrainingSessions,
    },
  };
});

import { ApiError } from "@/lib/api/client";
import { DangerConfirmProvider } from "@/components/admin/DangerConfirm";
import { localToday } from "@/lib/utils/date";
import { ProfileDetail } from "./ProfileDetail";

const PROFIL: ProfileDetailType = {
  id: 1,
  organisation_id: 1,
  first_name: "Alix",
  last_name: "Martin",
  birth_date: "2015-04-12",
  created_at: "2026-01-01T00:00:00Z",
  emergency_contact: "Mère — 06 00 00 00 00",
  notes: "Allergie aux fruits à coque.",
  membership_ended_on: null,
  category: null,
  groups: [],
  attendance: null,
  measurements: [],
  sessions_with_note: [],
  log_entries: [
    {
      id: 2,
      entry_date: "2026-06-01",
      text: "Entrée récente",
      created_by_name: "Encadrant Un",
      created_at: "2026-06-01T10:00:00Z",
    },
    {
      id: 1,
      entry_date: "2026-01-01",
      text: "Entrée ancienne",
      created_by_name: "Encadrant Deux",
      created_at: "2026-01-01T10:00:00Z",
    },
  ],
};

const AVEC_ECRITURE: SessionUser = {
  id: 1,
  email: "moi@exemple.fr",
  display_name: "Moi",
  created_at: "2026-01-01T00:00:00Z",
  permissions: ["jeunes:read", "jeunes:write"],
  roles: [],
  groups: [],
  is_member: false,
  athlete: null,
  athlete_claim: null,
  member_request: null,
  can_administer: false,
  can_supervise: true,
};

const LECTURE_SEULE: SessionUser = { ...AVEC_ECRITURE, permissions: ["jeunes:read"] };

function afficher(id = 1) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <DangerConfirmProvider>
        <ProfileDetail profileId={id} />
      </DangerConfirmProvider>
    </QueryClientProvider>,
  );
}

describe("ProfileDetail", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getSession.mockResolvedValue(AVEC_ECRITURE);
    getProfile.mockResolvedValue(PROFIL);
    listTrainingGroups.mockResolvedValue([]);
  });

  afterEach(() => focusManager.setFocused(undefined));

  it("ne prend pas une relance suspendue pour une absence de données (#1290)", async () => {
    // Backend endormi : le premier essai échoue, et React Query suspend la
    // relance tant que l'onglet n'a pas le focus.
    focusManager.setFocused(false);
    getProfile.mockRejectedValue(new ApiError(503, "Service indisponible"));
    const client = new QueryClient({ defaultOptions: { queries: { retry: 1, retryDelay: 0 } } });
    render(
      <QueryClientProvider client={client}>
        <DangerConfirmProvider>
          <ProfileDetail profileId={1} />
        </DangerConfirmProvider>
      </QueryClientProvider>,
    );

    await waitFor(() =>
      expect(client.getQueryCache().find({ queryKey: ["admin-profile", 1] })?.state.fetchStatus).toBe("paused"),
    );
    expect(screen.queryByText("Profil introuvable")).not.toBeInTheDocument();
  });

  it("n'affiche les tests chronométrés qu'avec la lecture (#1365)", async () => {
    afficher();
    expect(await screen.findByText("Tests chronométrés")).toBeInTheDocument();
  });

  it("masque la carte des tests quand l'API les retient (#1365)", async () => {
    getProfile.mockResolvedValue({ ...PROFIL, measurements: null });
    afficher();
    await screen.findByText("Alix Martin");
    expect(screen.queryByText("Tests chronométrés")).not.toBeInTheDocument();
  });

  it("affiche les informations personnelles", async () => {
    afficher();

    expect(await screen.findByText("Alix Martin")).toBeInTheDocument();
    expect(screen.getByText(/Mère —/)).toBeInTheDocument();
    expect(screen.getByText(/Allergie aux fruits à coque/)).toBeInTheDocument();
  });

  it("rend le numéro du contact d'urgence cliquable pour appeler", async () => {
    getProfile.mockResolvedValue({ ...PROFIL, emergency_contact: "Parent X 06 00 00 00 00" });

    afficher();

    const lien = await screen.findByRole("link", { name: "06 00 00 00 00" });
    expect(lien).toHaveAttribute("href", "tel:0600000000");
    // Numéro d'un parent de mineur : hors de l'autocapture PostHog (RGPD).
    expect(lien).toHaveClass("ph-no-capture", "tcn-cible-tactile");
    expect(screen.getByText(/Parent X/)).toBeInTheDocument();
  });

  it("laisse en texte un contact d'urgence sans numéro reconnaissable", async () => {
    getProfile.mockResolvedValue({ ...PROFIL, emergency_contact: "Voir avec le club" });

    afficher();

    expect(await screen.findByText("Voir avec le club")).toBeInTheDocument();
    expect(document.querySelector('a[href^="tel:"]')).toBeNull();
  });

  it("marque d'un tiret un contact d'urgence vide", async () => {
    getProfile.mockResolvedValue({ ...PROFIL, emergency_contact: "" });

    afficher();

    expect(await screen.findByText("Contact d'urgence :")).toBeInTheDocument();
    expect(screen.getByText("Contact d'urgence :").parentElement).toHaveTextContent("Contact d'urgence : —");
  });

  it("dit qu'un profil absent est introuvable", async () => {
    getProfile.mockRejectedValue(new ApiError(404, "Ce profil n'existe pas."));

    afficher(999);

    expect(await screen.findByText("Profil introuvable")).toBeInTheDocument();
  });

  it("affiche le journal, le plus récent en premier", async () => {
    afficher();

    const entrees = await screen.findAllByText(/^Entrée /);
    expect(entrees.map((n) => n.textContent)).toEqual(["Entrée récente", "Entrée ancienne"]);
  });

  it("affiche un message quand le journal est vide", async () => {
    getProfile.mockResolvedValue({ ...PROFIL, log_entries: [] });

    afficher();

    expect(await screen.findByText(/aucune entrée/i)).toBeInTheDocument();
  });

  it("propose l'ajout d'une entrée à un porteur de jeunes:write", async () => {
    afficher();

    expect(await screen.findByRole("button", { name: "Ajouter au journal" })).toBeInTheDocument();
  });

  it("n'affiche aucun formulaire d'édition sans jeunes:write", async () => {
    getSession.mockResolvedValue(LECTURE_SEULE);

    afficher();

    await screen.findByText("Alix Martin");
    expect(screen.queryByRole("button", { name: /ajouter/i })).not.toBeInTheDocument();
  });

  it("corrige nom, prénom et date de naissance", async () => {
    updateProfile.mockResolvedValue(PROFIL);
    const utilisateur = userEvent.setup();

    afficher();
    await utilisateur.click(await screen.findByRole("button", { name: /modifier le profil/i }));
    const prenom = screen.getByLabelText(/prénom/i);
    const nom = screen.getByLabelText(/^nom/i);
    const naissance = screen.getByLabelText(/date de naissance/i);
    expect(prenom).toHaveValue("Alix");
    expect(naissance).toHaveValue("2015-04-12");
    await utilisateur.clear(prenom);
    await utilisateur.type(prenom, "Alice");
    await utilisateur.clear(nom);
    await utilisateur.type(nom, "Martins");
    await utilisateur.clear(naissance);
    await utilisateur.type(naissance, "2015-05-13");
    await utilisateur.click(screen.getByRole("button", { name: /^enregistrer$/i }));

    await waitFor(() =>
      expect(updateProfile).toHaveBeenCalledWith(
        1,
        expect.objectContaining({
          first_name: "Alice",
          last_name: "Martins",
          birth_date: "2015-05-13",
        }),
      ),
    );
  });

  it("annonce la date de suppression d'un profil dont l'adhésion a pris fin (#1158)", async () => {
    getProfile.mockResolvedValue({ ...PROFIL, membership_ended_on: "2026-06-30" });
    afficher();
    expect((await screen.findByText(/fin d'adhésion/i)).parentElement).toHaveTextContent("30/06/2026");
    expect(screen.getByText(/supprimé automatiquement à partir du 01\/09\/2027/i)).toBeInTheDocument();
  });

  it("renseigne puis efface la fin d'adhésion (#1158)", async () => {
    updateProfile.mockResolvedValue(PROFIL);
    const utilisateur = userEvent.setup();

    afficher();
    await utilisateur.click(await screen.findByRole("button", { name: /modifier le profil/i }));
    await utilisateur.type(screen.getByLabelText(/fin d'adhésion/i), "2026-06-30");
    await utilisateur.click(screen.getByRole("button", { name: /^enregistrer$/i }));
    await waitFor(() =>
      expect(updateProfile).toHaveBeenCalledWith(1, expect.objectContaining({ membership_ended_on: "2026-06-30" })),
    );

    getProfile.mockResolvedValue({ ...PROFIL, membership_ended_on: "2026-06-30" });
    await utilisateur.click(await screen.findByRole("button", { name: /modifier le profil/i }));
    await utilisateur.clear(screen.getByLabelText(/fin d'adhésion/i));
    await utilisateur.click(screen.getByRole("button", { name: /^enregistrer$/i }));
    await waitFor(() =>
      expect(updateProfile).toHaveBeenLastCalledWith(1, expect.objectContaining({ membership_ended_on: null })),
    );
  });

  it("annonce la date de suppression pendant la saisie de la fin d'adhésion (#1158)", async () => {
    const utilisateur = userEvent.setup();
    afficher();
    await utilisateur.click(await screen.findByRole("button", { name: /modifier le profil/i }));
    await utilisateur.type(screen.getByLabelText(/fin d'adhésion/i), "2099-06-30");
    expect(screen.getByText(/supprimé automatiquement à partir du 01\/09\/2100/i)).toBeInTheDocument();
  });

  it("demande confirmation quand la fin d'adhésion rend le profil supprimable tout de suite (#1158)", async () => {
    getSession.mockResolvedValue({ ...AVEC_ECRITURE, permissions: [...AVEC_ECRITURE.permissions, "jeunes:delete"] });
    const utilisateur = userEvent.setup();
    afficher();
    await utilisateur.click(await screen.findByRole("button", { name: /modifier le profil/i }));
    await utilisateur.type(screen.getByLabelText(/fin d'adhésion/i), "2016-06-30");
    await utilisateur.click(screen.getByRole("button", { name: /^enregistrer$/i }));

    const dialogue = await screen.findByRole("dialog");
    expect(dialogue).toHaveTextContent(/prochaine purge/i);
    await utilisateur.click(screen.getByRole("button", { name: "Renoncer" }));
    expect(updateProfile).not.toHaveBeenCalled();
  });

  it("leaves the refusal to the server without the delete right", async () => {
    updateProfile.mockRejectedValue(new Error("Refusé."));
    const utilisateur = userEvent.setup();
    afficher();
    await utilisateur.click(await screen.findByRole("button", { name: /modifier le profil/i }));
    await utilisateur.type(screen.getByLabelText(/fin d'adhésion/i), "2016-06-30");
    await utilisateur.click(screen.getByRole("button", { name: /^enregistrer$/i }));

    await waitFor(() => expect(updateProfile).toHaveBeenCalled());
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("renseigne la date de naissance d'un profil qui n'en avait pas", async () => {
    getProfile.mockResolvedValue({ ...PROFIL, birth_date: null });
    updateProfile.mockResolvedValue(PROFIL);
    const utilisateur = userEvent.setup();

    afficher();
    expect(await screen.findByText(/âge inconnu/i)).toBeInTheDocument();
    await utilisateur.click(screen.getByRole("button", { name: /modifier le profil/i }));
    await utilisateur.type(screen.getByLabelText(/date de naissance/i), "2015-04-12");
    await utilisateur.click(screen.getByRole("button", { name: /^enregistrer$/i }));

    await waitFor(() =>
      expect(updateProfile).toHaveBeenCalledWith(
        1,
        expect.objectContaining({ birth_date: "2015-04-12" }),
      ),
    );
  });

  it("ajoute une entrée de journal", async () => {
    addProfileLogEntry.mockResolvedValue(PROFIL);
    const utilisateur = userEvent.setup();

    afficher();
    await screen.findByRole("button", { name: "Ajouter au journal" });
    await utilisateur.type(screen.getByLabelText(/nouvelle entrée/i), "Bonne séance");
    await utilisateur.click(screen.getByRole("button", { name: "Ajouter au journal" }));

    await waitFor(() =>
      expect(addProfileLogEntry).toHaveBeenCalledWith(
        1,
        "Bonne séance",
        expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/),
        expect.stringMatching(/^[0-9a-f]{32}$/),
      ),
    );
  });

  describe("groupes (#1291)", () => {
    const AVEC_GROUPE = { ...PROFIL, category: "Pupille", groups: [{ id: 7, name: "Benjamins mercredi" }] };

    it("liste les groupes du profil et sa catégorie", async () => {
      getProfile.mockResolvedValue(AVEC_GROUPE);

      afficher();

      expect(await screen.findByText("Benjamins mercredi")).toBeInTheDocument();
      expect(screen.getByText(/Pupille/)).toBeInTheDocument();
    });

    it("ajoute le profil à un groupe depuis la fiche", async () => {
      listTrainingGroups.mockResolvedValue([
        { id: 7, name: "Benjamins mercredi", member_count: 1 },
        { id: 8, name: "Minimes", member_count: 0 },
      ]);
      getProfile.mockResolvedValue(AVEC_GROUPE);
      addTrainingGroupMember.mockResolvedValue({ id: 8, name: "Minimes", members: [] });

      afficher();
      const choix = await screen.findByLabelText("Ajouter à un groupe");
      await waitFor(() => expect(screen.getByRole("option", { name: "Minimes" })).toBeInTheDocument());
      expect(screen.queryByRole("option", { name: "Benjamins mercredi" })).not.toBeInTheDocument();
      await userEvent.selectOptions(choix, "8");
      expect(addTrainingGroupMember).not.toHaveBeenCalled();
      await userEvent.click(screen.getByRole("button", { name: "Ajouter au groupe" }));

      await waitFor(() => expect(addTrainingGroupMember).toHaveBeenCalledWith(8, 1));
    });

    it("retire le profil d'un groupe", async () => {
      getProfile.mockResolvedValue(AVEC_GROUPE);
      removeTrainingGroupMember.mockResolvedValue({ id: 7, name: "Benjamins mercredi", members: [] });

      afficher();
      await userEvent.click(await screen.findByRole("button", { name: "Retirer du groupe Benjamins mercredi" }));

      await waitFor(() => expect(removeTrainingGroupMember).toHaveBeenCalledWith(7, 1));
    });

    it("ne propose aucun geste de groupe sans jeunes:write", async () => {
      getSession.mockResolvedValue(LECTURE_SEULE);
      getProfile.mockResolvedValue(AVEC_GROUPE);

      afficher();

      expect(await screen.findByText("Benjamins mercredi")).toBeInTheDocument();
      expect(screen.queryByLabelText("Ajouter à un groupe")).not.toBeInTheDocument();
      expect(screen.queryByRole("button", { name: /retirer du groupe/i })).not.toBeInTheDocument();
    });
  });

  describe("unsaved edits (#2050)", () => {
    const followMenuLink = async () => {
      const link = document.body.appendChild(document.createElement("a"));
      link.href = "/encadrement/benevolat";
      link.textContent = "Lien du menu";
      link.addEventListener("click", (e) => e.preventDefault());
      onTestFinished(() => link.remove());
      await userEvent.click(link);
    };

    it("asks before a menu link drops the edited emergency contact", async () => {
      getProfile.mockResolvedValue(PROFIL);
      afficher();
      await userEvent.click(await screen.findByRole("button", { name: "Modifier le profil" }));
      // Listener added after the link's own would run too late: it must capture.
      const link = document.body.appendChild(document.createElement("a"));
      link.href = "/encadrement/benevolat";
      link.textContent = "Lien du menu";
      onTestFinished(() => link.remove());
      await userEvent.type(screen.getByLabelText("Contact d'urgence"), "1");

      await userEvent.click(link);
      await userEvent.click(await screen.findByRole("button", { name: "Continuer la modification" }));
      expect(push).not.toHaveBeenCalled();
      expect(screen.getByLabelText("Contact d'urgence")).toHaveValue(`${PROFIL.emergency_contact}1`);

      await userEvent.click(link);
      await userEvent.click(await screen.findByRole("button", { name: "Quitter sans enregistrer" }));
      await waitFor(() => expect(push).toHaveBeenCalledWith("/encadrement/benevolat"));
    });

    it("asks nothing when the edit form is open but unchanged", async () => {
      getProfile.mockResolvedValue(PROFIL);
      afficher();
      await userEvent.click(await screen.findByRole("button", { name: "Modifier le profil" }));

      await followMenuLink();

      expect(screen.queryByText("Quitter sans enregistrer ?")).not.toBeInTheDocument();
    });

    it.each([
      ["Nouvelle entrée", "Séance calme"],
      ["Durée", "1:12"],
    ])("asks before dropping what was typed in « %s »", async (field, typed) => {
      getProfile.mockResolvedValue(PROFIL);
      afficher();
      await userEvent.type(await screen.findByLabelText(new RegExp(`^${field}`)), typed);

      await followMenuLink();

      expect(await screen.findByText("Quitter sans enregistrer ?")).toBeInTheDocument();
    });
  });

  it("retries an unanswered entry under the same key, and a later one under a new key (#2115)", async () => {
    addProfileLogEntry.mockRejectedValueOnce(new ApiError(0, "Erreur réseau")).mockResolvedValue(PROFIL);
    getProfile.mockResolvedValue(PROFIL);
    afficher();
    const field = await screen.findByLabelText("Nouvelle entrée");
    const send = () => userEvent.click(screen.getByRole("button", { name: "Ajouter au journal" }));
    await userEvent.type(field, "Bonne séance");
    await send();
    await screen.findByRole("alert");
    // The journal does not show it yet: the first write may still be running.
    await send();
    await waitFor(() => expect(field).toHaveValue(""));
    await userEvent.type(field, "Bonne séance");
    await send();
    await waitFor(() => expect(addProfileLogEntry).toHaveBeenCalledTimes(3));

    const [first, retried, later] = addProfileLogEntry.mock.calls.map((call) => call[3]);
    expect(retried).toBe(first);
    expect(later).not.toBe(first);
  });

  it("does not write twice an entry whose first answer was lost (#2087)", async () => {
    addProfileLogEntry.mockRejectedValueOnce(new ApiError(0, "Erreur réseau"));
    afficher();
    await userEvent.type(await screen.findByLabelText("Nouvelle entrée"), "Bonne séance");
    const send = () => userEvent.click(screen.getByRole("button", { name: "Ajouter au journal" }));
    await send();
    expect(await screen.findByRole("alert")).toHaveTextContent(/peut-être déjà au journal/);
    getProfile.mockResolvedValue({
      ...PROFIL,
      log_entries: [{ ...PROFIL.log_entries![0], id: 3, text: "Bonne séance", entry_date: localToday() }],
    });

    await send();

    await waitFor(() => expect(screen.getByLabelText("Nouvelle entrée")).toHaveValue(""));
    expect(addProfileLogEntry).toHaveBeenCalledTimes(1);
  });
});

describe("ProfileDetail, suppression (#1966)", () => {
  it.each([
    [["jeunes:read", "jeunes:write", "jeunes:delete"], [true, true]],
    [["jeunes:read", "jeunes:write"], [false, true]],
    [["jeunes:read"], [false, false]],
  ])("offers the two deletions according to %j", async (permissions, attendu) => {
    vi.clearAllMocks();
    listTrainingGroups.mockResolvedValue([]);
    getProfile.mockResolvedValue(PROFIL);
    getSession.mockResolvedValue({ ...AVEC_ECRITURE, permissions });
    afficher();

    await screen.findByText("Entrée récente");
    await waitFor(() => expect(getSession).toHaveBeenCalled());
    const boutons = () => [
      screen.queryByRole("button", { name: "Supprimer le profil" }),
      screen.queryByRole("button", { name: "Supprimer l'entrée du 01/06/2026" }),
    ];
    await waitFor(() => expect(boutons().map(Boolean)).toEqual(attendu));
  });
});
