import { QueryClient, QueryClientProvider, focusManager, onlineManager } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi, beforeEach, afterEach, onTestFinished } from "vitest";
import type { TrainingSessionDetail, Profile, SessionUser } from "@/lib/types";

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

const {
  getTrainingSession,
  listProfiles,
  addTrainingParticipant,
  setTrainingParticipantPresence,
  addProfileLogEntry,
  getSession,
  updateTrainingSession,
} = vi.hoisted(() => ({
  getTrainingSession: vi.fn(),
  listProfiles: vi.fn(),
  addTrainingParticipant: vi.fn(),
  setTrainingParticipantPresence: vi.fn(),
  addProfileLogEntry: vi.fn(),
  getSession: vi.fn(),
  updateTrainingSession: vi.fn(),
}));

vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return {
    ...original,
    apiClient: {
      getTrainingSession,
      listProfiles,
      addTrainingParticipant,
      setTrainingParticipantPresence,
      addProfileLogEntry,
      getSession,
      updateTrainingSession,
    },
  };
});

import { toast } from "sonner";
import { ApiError } from "@/lib/api/client";
import { AppelPresence } from "./AppelPresence";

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

const ZOE: Profile = {
  id: 43,
  organisation_id: 1,
  first_name: "Zoé",
  last_name: "Roux",
  birth_date: null,
  category: null,
  membership_ended_on: null,
  created_at: "2026-01-01T00:00:00Z",
};

const DETAIL_UN_PARTICIPANT: TrainingSessionDetail = {
  id: 1,
  date: "2026-09-20",
  start_time: null,
  location: null,
  session_type: null,
  note: "",
  participant_count: 1,
  group_ids: [],
  recurrence_id: null,
  detached: false,
  coaches: [],
  participants: [{ profile_id: 42, present: null, added_manually: true, category: null, created_at: "2026-09-15T10:00:00Z", emergency_contact: null }],
};

const DETAIL_VIDE: TrainingSessionDetail = { ...DETAIL_UN_PARTICIPANT, participant_count: 0, participants: [] };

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

function afficher(client = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  return render(
    <QueryClientProvider client={client}>
      <AppelPresence sessionId={1} />
    </QueryClientProvider>,
  );
}

describe("AppelPresence", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getSession.mockResolvedValue(AVEC_ECRITURE);
    listProfiles.mockResolvedValue([ALIX, ZOE]);
  });

  afterEach(() => focusManager.setFocused(undefined));

  it("ne prend pas une relance suspendue pour une absence de données (#1290)", async () => {
    // Backend endormi : le premier essai échoue, et React Query suspend la
    // relance tant que l'onglet n'a pas le focus.
    focusManager.setFocused(false);
    getTrainingSession.mockRejectedValue(new ApiError(503, "Service indisponible"));
    const client = new QueryClient({ defaultOptions: { queries: { retry: 1, retryDelay: 0 } } });
    render(
      <QueryClientProvider client={client}>
        <AppelPresence sessionId={1} />
      </QueryClientProvider>,
    );

    await waitFor(() =>
      expect(client.getQueryCache().find({ queryKey: ["admin-training-session", 1] })?.state.fetchStatus).toBe("paused"),
    );
    expect(screen.queryByText("Séance introuvable")).not.toBeInTheDocument();
  });

  it("affiche la catégorie FFTri de chaque inscrit (#1291)", async () => {
    getTrainingSession.mockResolvedValue({
      ...DETAIL_UN_PARTICIPANT,
      participants: [{ ...DETAIL_UN_PARTICIPANT.participants[0], category: "Benjamin" }],
    });

    afficher();

    expect(await screen.findByText("Benjamin")).toBeInTheDocument();
  });

  it("affiche sur la carte le contact d'urgence, numéro composable (#1405)", async () => {
    getTrainingSession.mockResolvedValue({
      ...DETAIL_UN_PARTICIPANT,
      participants: [{ ...DETAIL_UN_PARTICIPANT.participants[0], emergency_contact: "Mère 06 12 34 56 78" }],
    });

    afficher();

    const lien = await screen.findByRole("link", { name: "06 12 34 56 78" });
    expect(lien).toHaveAttribute("href", "tel:0612345678");
    // Numéro d'un parent de mineur : hors de l'autocapture PostHog (RGPD).
    expect(lien).toHaveClass("ph-no-capture");
    expect(screen.getByText(/Mère/)).toBeInTheDocument();
  });

  it.each(["", null])("n'affiche rien pour un contact d'urgence absent (%j)", async (contact) => {
    getTrainingSession.mockResolvedValue({
      ...DETAIL_UN_PARTICIPANT,
      participants: [{ ...DETAIL_UN_PARTICIPANT.participants[0], emergency_contact: contact }],
    });

    afficher();

    expect(await screen.findByText("Alix Martin")).toBeInTheDocument();
    expect(screen.queryByText("—")).not.toBeInTheDocument();
    expect(screen.queryByText(/Contact d'urgence/)).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /^0/ })).not.toBeInTheDocument();
  });

  it("mène à la saisie d'un test chronométré avec jeunes:write (#2051)", async () => {
    getTrainingSession.mockResolvedValue(DETAIL_UN_PARTICIPANT);

    afficher();

    const link = await screen.findByRole("link", { name: "Saisir un test chronométré" });
    expect(link).toHaveAttribute("href", "/encadrement/jeunes/appel/1/test");
  });

  it("n'offre pas la saisie d'un test sans jeunes:write (#2051)", async () => {
    getSession.mockResolvedValue({ ...AVEC_ECRITURE, permissions: ["jeunes:read"] });
    getTrainingSession.mockResolvedValue(DETAIL_UN_PARTICIPANT);

    afficher();

    expect(await screen.findByText("Alix Martin")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Saisir un test chronométré" })).not.toBeInTheDocument();
  });

  it("dit qu'une séance absente est introuvable", async () => {
    getTrainingSession.mockRejectedValue(new ApiError(404, "Cet entraînement n'existe pas."));

    afficher();

    expect(await screen.findByText("Séance introuvable")).toBeInTheDocument();
  });

  it("nomme la séance par sa date, son heure et son lieu", async () => {
    getTrainingSession.mockResolvedValue({
      ...DETAIL_UN_PARTICIPANT,
      start_time: "18:00:00",
      location: "Base nautique",
    });

    afficher();

    expect(
      await screen.findByRole("heading", { level: 1, name: "Appel du 20/09/2026" }),
    ).toBeInTheDocument();
    expect(screen.getByText("18:00, Base nautique")).toBeInTheDocument();
  });

  it.each([
    ["7", "Retour au profil", "/encadrement/jeunes/7"],
    [undefined, "Retour au calendrier", "/encadrement/jeunes/calendrier"],
  ])("with retourProfil=%s, goes back through « %s »", (retourProfil, name, href) => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <AppelPresence sessionId={1} retourProfil={retourProfil} />
      </QueryClientProvider>,
    );

    expect(screen.getByRole("link", { name })).toHaveAttribute("href", href);
  });

  it("garde un titre d'appel tant que la séance n'est pas chargée", () => {
    getTrainingSession.mockReturnValue(new Promise(() => {}));

    afficher();

    expect(screen.getByRole("heading", { level: 1, name: "Appel" })).toBeInTheDocument();
  });

  it("liste les jeunes inscrits avec leur nom", async () => {
    getTrainingSession.mockResolvedValue(DETAIL_UN_PARTICIPANT);

    afficher();

    expect(await screen.findByText("Alix Martin")).toBeInTheDocument();
  });

  it("pointe un jeune présent au clic", async () => {
    getTrainingSession.mockResolvedValue(DETAIL_UN_PARTICIPANT);
    setTrainingParticipantPresence.mockResolvedValue(DETAIL_UN_PARTICIPANT);

    afficher();
    await screen.findByText("Alix Martin");
    await userEvent.click(screen.getByRole("button", { name: /présent/i }));

    expect(setTrainingParticipantPresence).toHaveBeenCalledWith(1, 42, true);
  });

  it("annonce l'état pointé de chaque paire Présent / Absent (#1013)", async () => {
    getTrainingSession.mockResolvedValue({
      ...DETAIL_UN_PARTICIPANT,
      participants: [{ ...DETAIL_UN_PARTICIPANT.participants[0], present: true }],
    });

    afficher();
    await screen.findByText("Alix Martin");

    const paire = screen.getByRole("group", { name: "Présence de Alix Martin" });
    expect(within(paire).getByRole("button", { name: "Présent" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(within(paire).getByRole("button", { name: "Absent" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
  });

  it("pointe un jeune absent au clic", async () => {
    getTrainingSession.mockResolvedValue(DETAIL_UN_PARTICIPANT);
    setTrainingParticipantPresence.mockResolvedValue(DETAIL_UN_PARTICIPANT);

    afficher();
    await screen.findByText("Alix Martin");
    await userEvent.click(screen.getByRole("button", { name: /absent/i }));

    expect(setTrainingParticipantPresence).toHaveBeenCalledWith(1, 42, false);
  });

  it("ajoute un jeune non inscrit et le pointe présent en un geste", async () => {
    getTrainingSession.mockResolvedValue(DETAIL_VIDE);
    addTrainingParticipant.mockResolvedValue(DETAIL_UN_PARTICIPANT);

    afficher();
    await screen.findByLabelText(/ajouter un jeune/i);
    await userEvent.selectOptions(screen.getByLabelText(/ajouter un jeune/i), "42");
    expect(addTrainingParticipant).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Ajouter" }));

    expect(addTrainingParticipant).toHaveBeenCalledWith(1, 42, true);
  });

  it("n'affiche aucun contrôle d'écriture sans jeunes:write", async () => {
    getSession.mockResolvedValue(LECTURE_SEULE);
    getTrainingSession.mockResolvedValue(DETAIL_UN_PARTICIPANT);

    afficher();

    await screen.findByText("Alix Martin");
    expect(screen.queryByRole("button", { name: /présent/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /absent/i })).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/ajouter un jeune/i)).not.toBeInTheDocument();
  });

  it("affiche un état vide explicite sans aucun jeune inscrit", async () => {
    getTrainingSession.mockResolvedValue(DETAIL_VIDE);

    afficher();

    expect(await screen.findByText(/aucun jeune inscrit/i)).toBeInTheDocument();
  });

  it("porte un lien vers le profil de chaque jeune inscrit (FR-010)", async () => {
    getTrainingSession.mockResolvedValue(DETAIL_UN_PARTICIPANT);

    afficher();
    await screen.findByText("Alix Martin");

    expect(screen.getByRole("link", { name: /voir le profil/i })).toHaveAttribute(
      "href",
      "/encadrement/jeunes/42?appel=1",
    );
  });

  it("compte les présents et les absents, sur les deux appels", async () => {
    getTrainingSession.mockResolvedValue({
      ...DETAIL_UN_PARTICIPANT,
      participant_count: 3,
      group_ids: [],
      recurrence_id: null,
      detached: false,
      coaches: [],
      participants: [
        { profile_id: 42, present: true, added_manually: true, category: null, created_at: "2026-09-15T10:00:00Z", emergency_contact: null },
        { profile_id: 43, present: false, added_manually: true, category: null, created_at: "2026-09-15T10:00:00Z", emergency_contact: null },
        { profile_id: 44, present: null, added_manually: true, category: null, created_at: "2026-09-15T10:00:00Z", emergency_contact: null },
      ],
    });

    afficher();

    expect(await screen.findByText("1 présent sur 3, 1 absent, 1 à pointer")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: /appel de fin/i }));
    expect(screen.getByText("1 présent sur 3, 1 absent, 1 à pointer")).toBeInTheDocument();
  });

  it("accorde le compteur au pluriel et tait les jeunes à pointer quand il n'y en a plus", async () => {
    getTrainingSession.mockResolvedValue({
      ...DETAIL_UN_PARTICIPANT,
      participant_count: 2,
      group_ids: [],
      recurrence_id: null,
      detached: false,
      coaches: [],
      participants: [
        { profile_id: 42, present: true, added_manually: true, category: null, created_at: "2026-09-15T10:00:00Z", emergency_contact: null },
        { profile_id: 43, present: true, added_manually: true, category: null, created_at: "2026-09-15T10:00:00Z", emergency_contact: null },
      ],
    });

    afficher();

    expect(await screen.findByText("2 présents sur 2, 0 absent")).toBeInTheDocument();
  });

  describe("tri et recherche (#1610)", () => {
    const profil = (id: number, first_name: string, last_name: string): Profile => ({ ...ALIX, id, first_name, last_name });
    const inscrit = (profile_id: number, present: boolean | null = null) => ({
      profile_id,
      present,
      added_manually: true,
      category: null,
      created_at: "2026-09-15T10:00:00Z",
      emergency_contact: null,
    });

    beforeEach(() => {
      listProfiles.mockResolvedValue([ALIX, ZOE, profil(44, "Paul", "Dupont"), profil(45, "Léa", "écuyer")]);
      getTrainingSession.mockResolvedValue({
        ...DETAIL_UN_PARTICIPANT,
        participant_count: 4,
        participants: [inscrit(43, true), inscrit(42), inscrit(45), inscrit(44, false)],
      });
    });

    const ordre = () =>
      screen.getAllByRole("group", { name: /^Présence de / }).map((groupe) => groupe.getAttribute("aria-label"));

    it("trie les inscrits par nom puis prénom, sans accent ni casse, quel que soit l'ordre d'inscription", async () => {
      afficher();

      await screen.findByText("Zoé Roux");
      expect(ordre()).toEqual([
        "Présence de Paul Dupont",
        "Présence de Léa écuyer",
        "Présence de Alix Martin",
        "Présence de Zoé Roux",
      ]);
    });

    it("filtre sur le prénom sans accent, le compteur restant calculé sur tous les inscrits", async () => {
      afficher();

      await userEvent.type(await screen.findByLabelText("Rechercher un jeune"), "zoe");

      expect(ordre()).toEqual(["Présence de Zoé Roux"]);
      expect(screen.getByText("1 présent sur 4, 1 absent, 2 à pointer")).toBeInTheDocument();
    });

    it("dit qu'aucun inscrit ne correspond, sans le confondre avec une séance vide", async () => {
      afficher();

      await userEvent.type(await screen.findByLabelText("Rechercher un jeune"), "xyz");

      expect(screen.getByText("Aucun jeune ne correspond à « xyz ».")).toBeInTheDocument();
      expect(screen.queryByText("Aucun jeune inscrit")).not.toBeInTheDocument();

      await userEvent.click(screen.getByRole("button", { name: "Effacer la recherche" }));
      expect(ordre()).toHaveLength(4);
    });
  });

  it("keeps the unsaved session note across the tabs, and still resets the final roll call (#1900)", async () => {
    getTrainingSession.mockResolvedValue({
      ...DETAIL_UN_PARTICIPANT,
      participants: [{ profile_id: 42, present: true, added_manually: true, category: null, created_at: "2026-09-15T10:00:00Z", emergency_contact: null }],
    });
    const openTab = (name: RegExp) => userEvent.click(screen.getByRole("tab", { name }));

    afficher();
    await userEvent.type(await screen.findByLabelText("Note de séance"), "Eau froide");
    await openTab(/appel de fin/i);
    expect(screen.getByLabelText("Note de séance")).not.toBeVisible();
    await userEvent.click(await screen.findByRole("checkbox", { name: /alix martin/i }));
    expect(screen.queryByText(/1 jeune restant/i)).not.toBeInTheDocument();

    await openTab(/appel de début/i);
    expect(screen.getByLabelText("Note de séance")).toHaveValue("Eau froide");

    await openTab(/appel de fin/i);
    expect(await screen.findByText(/1 jeune restant/i)).toBeInTheDocument();
  });

  describe("check-ins while others are saving (#1923)", () => {
    const entry = (profile_id: number, present: boolean | null = null) => ({
      ...DETAIL_UN_PARTICIPANT.participants[0],
      profile_id,
      present,
    });
    const twoYouths = (alix: boolean | null, zoe: boolean | null) => ({
      ...DETAIL_UN_PARTICIPANT,
      participant_count: 2,
      participants: [entry(42, alix), entry(43, zoe)],
    });
    const button = (youth: string, name: string) =>
      within(screen.getByRole("group", { name: `Présence de ${youth}` })).getByRole("button", { name });
    const deferred = () => {
      let resolve!: () => void;
      let reject!: (e: Error) => void;
      const promise = new Promise<TrainingSessionDetail>((ok, ko) => {
        resolve = () => ok(DETAIL_UN_PARTICIPANT);
        reject = ko;
      });
      return { promise, resolve, reject };
    };

    it("shows two quick check-ins at once and keeps the good one when the other fails", async () => {
      const alix = deferred();
      const zoe = deferred();
      getTrainingSession.mockResolvedValueOnce(twoYouths(null, null)).mockResolvedValue(twoYouths(null, true));
      setTrainingParticipantPresence.mockImplementation((_s: number, id: number) => (id === 42 ? alix : zoe).promise);
      afficher();
      await screen.findByText("Alix Martin");

      await userEvent.click(button("Alix Martin", "Présent"));
      await userEvent.click(button("Zoé Roux", "Présent"));

      expect(setTrainingParticipantPresence).toHaveBeenCalledTimes(2);
      expect(button("Alix Martin", "Présent")).toHaveAttribute("aria-pressed", "true");
      expect(button("Zoé Roux", "Présent")).toHaveAttribute("aria-pressed", "true");
      expect(screen.getAllByText(/Enregistrement…/)).toHaveLength(2);
      expect(screen.getByText("2 présents sur 2, 0 absent")).toBeInTheDocument();

      await act(async () => zoe.resolve());
      await act(async () => alix.reject(new ApiError(0, "Erreur réseau")));

      await waitFor(() => expect(button("Alix Martin", "Présent")).toHaveAttribute("aria-pressed", "false"));
      expect(button("Zoé Roux", "Présent")).toHaveAttribute("aria-pressed", "true");
      // La relecture ne contient pas l'envoi d'Alix : le doute reste (#2063).
      await waitFor(() => expect(screen.getByText("1 présent sur 2, 0 absent, 1 non confirmé")).toBeInTheDocument());
      expect(screen.queryByText(/Enregistrement…/)).not.toBeInTheDocument();
      expect(toast.error).toHaveBeenCalledWith("Pointage de Alix Martin (présent) non confirmé. Erreur réseau");
    });

    it("warns on tab close while a check-in is in flight, even off screen (#2062)", async () => {
      const closing = () => !window.dispatchEvent(new Event("beforeunload", { cancelable: true }));
      const alix = deferred();
      getTrainingSession.mockResolvedValue(twoYouths(null, null));
      setTrainingParticipantPresence.mockReturnValue(alix.promise);
      const view = afficher();
      await screen.findByText("Alix Martin");
      expect(closing()).toBe(false);

      await userEvent.click(button("Alix Martin", "Présent"));
      view.unmount();
      expect(closing()).toBe(true);

      await act(async () => alix.resolve());
      await waitFor(() => expect(closing()).toBe(false));
    });

    it("sends a correction after the check-in it corrects, never alongside", async () => {
      const first = deferred();
      const second = deferred();
      getTrainingSession.mockResolvedValue(twoYouths(null, null));
      setTrainingParticipantPresence.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
      afficher();
      await screen.findByText("Alix Martin");

      await userEvent.click(button("Alix Martin", "Présent"));
      await userEvent.click(button("Alix Martin", "Absent"));
      expect(button("Alix Martin", "Absent")).toHaveAttribute("aria-pressed", "true");
      expect(setTrainingParticipantPresence).toHaveBeenCalledTimes(1);

      await act(async () => first.resolve());
      await waitFor(() => expect(setTrainingParticipantPresence).toHaveBeenLastCalledWith(1, 42, false));
      expect(button("Alix Martin", "Absent")).toHaveAttribute("aria-pressed", "true");
      await act(async () => second.resolve());
    });

    it("keeps a saved check-in on screen when the reread fails", async () => {
      getTrainingSession.mockResolvedValueOnce(twoYouths(null, null)).mockRejectedValue(new ApiError(503, "Indisponible"));
      setTrainingParticipantPresence.mockResolvedValue(DETAIL_UN_PARTICIPANT);
      afficher();
      await screen.findByText("Alix Martin");

      await userEvent.click(button("Alix Martin", "Présent"));

      expect(await screen.findByText("La liste n'a pas pu être actualisée.")).toBeInTheDocument();
      expect(screen.queryByText(/Enregistrement…/)).not.toBeInTheDocument();
      expect(button("Alix Martin", "Présent")).toHaveAttribute("aria-pressed", "true");
    });

    it("rolls back at once when offline, with the app-wide mutation setting", async () => {
      getTrainingSession.mockResolvedValue(twoYouths(null, false));
      setTrainingParticipantPresence.mockRejectedValue(new ApiError(0, "Erreur réseau"));
      const client = new QueryClient({
        defaultOptions: { queries: { retry: false }, mutations: { networkMode: "always" } },
      });
      render(
        <QueryClientProvider client={client}>
          <AppelPresence sessionId={1} />
        </QueryClientProvider>,
      );
      await screen.findByText("Alix Martin");
      onlineManager.setOnline(false);
      try {
        await userEvent.click(button("Zoé Roux", "Présent"));
        await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Pointage de Zoé Roux (présent) non confirmé. Erreur réseau"));
        // Hors ligne, rien à relire : aucun état n'est affirmé.
        await waitFor(() => expect(screen.getByText(/· Non confirmé/)).toBeInTheDocument());
        expect(button("Zoé Roux", "Absent")).toHaveAttribute("aria-pressed", "false");
      } finally {
        act(() => onlineManager.setOnline(true));
      }
      // Les relectures du retour en ligne ne contiennent pas l'envoi : le doute reste (#2063).
      await waitFor(() => expect(getTrainingSession).toHaveBeenCalledTimes(3));
      await act(async () => {});
      expect(screen.getByText(/· Non confirmé/)).toBeInTheDocument();
      expect(button("Zoé Roux", "Absent")).toHaveAttribute("aria-pressed", "false");
    });

    const paint = async () => {
      await screen.findByText("Alix Martin");
    };
    const openTab = (name: RegExp) => userEvent.click(screen.getByRole("tab", { name }));

    it("rereads the session after a failure and shows what the server has", async () => {
      getTrainingSession.mockResolvedValueOnce(twoYouths(null, null)).mockResolvedValue(twoYouths(true, null));
      setTrainingParticipantPresence.mockRejectedValue(new ApiError(0, "Erreur réseau"));
      afficher();
      await paint();

      await userEvent.click(button("Alix Martin", "Présent"));

      await waitFor(() => expect(getTrainingSession).toHaveBeenCalledTimes(2));
      await waitFor(() => expect(screen.getByText("1 présent sur 2, 0 absent, 1 à pointer")).toBeInTheDocument());
      expect(button("Alix Martin", "Présent")).toHaveAttribute("aria-pressed", "true");
    });

    it("says \"non enregistré\" only when the server refused", async () => {
      getTrainingSession.mockResolvedValue(twoYouths(null, null));
      setTrainingParticipantPresence.mockRejectedValue(new ApiError(404, "Jeune non inscrit."));
      afficher();
      await paint();

      await userEvent.click(button("Alix Martin", "Absent"));

      await waitFor(() =>
        expect(toast.error).toHaveBeenCalledWith("Pointage de Alix Martin (absent) non enregistré. Jeune non inscrit."),
      );
      await waitFor(() => expect(getTrainingSession).toHaveBeenCalledTimes(2));
      expect(screen.queryByText(/non confirmé/i)).not.toBeInTheDocument();
    });

    it("asserts no state while the reread fails too, nor that every youth is found", async () => {
      getTrainingSession
        .mockResolvedValueOnce(twoYouths(true, true))
        .mockRejectedValue(new ApiError(0, "Erreur réseau"));
      setTrainingParticipantPresence.mockRejectedValue(new ApiError(0, "Erreur réseau"));
      afficher();
      await paint();

      await userEvent.click(button("Alix Martin", "Absent"));

      await waitFor(() => expect(toast.error).toHaveBeenCalled());
      expect(await screen.findByText("La liste n'a pas pu être actualisée.")).toBeInTheDocument();
      expect(button("Alix Martin", "Présent")).toHaveAttribute("aria-pressed", "false");
      expect(button("Alix Martin", "Absent")).toHaveAttribute("aria-pressed", "false");
      expect(screen.getByText(/· Non confirmé/)).toBeInTheDocument();
      expect(screen.getByText("1 présent sur 2, 0 absent, 1 non confirmé")).toBeInTheDocument();
      await openTab(/appel de fin/i);
      await userEvent.click(screen.getByRole("checkbox", { name: "Zoé Roux" }));
      expect(screen.queryByText(/ont été retrouvés/)).not.toBeInTheDocument();
      expect(screen.getByText(/Pointage non confirmé : Alix Martin\./)).toBeInTheDocument();

      getTrainingSession.mockResolvedValue(twoYouths(false, true));
      await userEvent.click(screen.getByRole("button", { name: "Réessayer" }));
      expect(await screen.findByText(/ont été retrouvés/)).toBeInTheDocument();
      expect(screen.queryByText("La liste n'a pas pu être actualisée.")).not.toBeInTheDocument();
    });

    it("does not say every youth is found while a check-in is in flight", async () => {
      const alix = deferred();
      getTrainingSession.mockResolvedValue(twoYouths(null, true));
      setTrainingParticipantPresence.mockReturnValue(alix.promise);
      afficher();
      await paint();

      await userEvent.click(button("Alix Martin", "Présent"));
      await openTab(/appel de fin/i);
      for (const box of screen.getAllByRole("checkbox")) await userEvent.click(box);

      expect(screen.queryByText(/ont été retrouvés/)).not.toBeInTheDocument();
      expect(screen.getByText("Pointage non confirmé : Alix Martin.")).toBeInTheDocument();
      await act(async () => alix.resolve());
    });

    it("sends the latest choice when the check-in it corrects fails", async () => {
      const first = deferred();
      getTrainingSession.mockResolvedValue(twoYouths(null, null));
      setTrainingParticipantPresence.mockReturnValueOnce(first.promise).mockResolvedValue(DETAIL_UN_PARTICIPANT);
      afficher();
      await paint();

      await userEvent.click(button("Alix Martin", "Présent"));
      await userEvent.click(button("Alix Martin", "Absent"));
      await act(async () => first.reject(new ApiError(0, "Erreur réseau")));

      await waitFor(() => expect(setTrainingParticipantPresence).toHaveBeenLastCalledWith(1, 42, false));
      expect(setTrainingParticipantPresence).toHaveBeenCalledTimes(2);
      expect(toast.error).not.toHaveBeenCalled();
    });

    it("gives up after the latest choice fails as well, and names it", async () => {
      const first = deferred();
      getTrainingSession.mockResolvedValue(twoYouths(null, null));
      setTrainingParticipantPresence
        .mockReturnValueOnce(first.promise)
        .mockRejectedValue(new ApiError(0, "Erreur réseau"));
      afficher();
      await paint();

      await userEvent.click(button("Alix Martin", "Présent"));
      await userEvent.click(button("Alix Martin", "Absent"));
      await act(async () => first.reject(new ApiError(0, "Erreur réseau")));

      await waitFor(() =>
        expect(toast.error).toHaveBeenCalledWith("Pointage de Alix Martin (absent) non confirmé. Erreur réseau"),
      );
      expect(toast.error).toHaveBeenCalledTimes(1);
      expect(setTrainingParticipantPresence).toHaveBeenCalledTimes(2);
    });
  });

  describe("nothing is asserted before a read launched after the last write", () => {
    const youth = (profile_id: number, present: boolean | null) => ({
      ...DETAIL_UN_PARTICIPANT.participants[0],
      profile_id,
      present,
    });
    const session = (...participants: ReturnType<typeof youth>[]) => ({ ...DETAIL_UN_PARTICIPANT, participants });
    const alone = session(youth(42, true));
    const both = session(youth(42, true), youth(43, true));
    const offline = () => new ApiError(0, "Erreur réseau");
    const button = (name: string) =>
      within(screen.getByRole("group", { name: "Présence de Alix Martin" })).getByRole("button", { name });
    const addZoe = async () => {
      await userEvent.selectOptions(screen.getByRole("combobox"), "43");
      await userEvent.click(screen.getByRole("button", { name: "Ajouter" }));
    };
    const finalCall = async () => {
      await userEvent.click(screen.getByRole("tab", { name: /appel de fin/i }));
      for (const box of screen.queryAllByRole("checkbox")) await userEvent.click(box);
      return screen.getByRole("tabpanel");
    };
    const neverAllFound = async () => expect(await finalCall()).not.toHaveTextContent("ont été retrouvés");
    const shown = async () => screen.findByText("Alix Martin");

    it("keeps the doubt of an uncertain send when its correction is refused", async () => {
      let reject!: (e: Error) => void;
      getTrainingSession.mockResolvedValueOnce(alone).mockRejectedValue(new ApiError(429, "Trop"));
      setTrainingParticipantPresence
        .mockReturnValueOnce(new Promise((_ok, ko) => (reject = ko)))
        .mockRejectedValue(new ApiError(429, "Trop"));
      afficher();
      await shown();
      await userEvent.click(button("Absent"));
      await userEvent.click(button("Présent"));
      await act(async () => reject(new ApiError(503, "Indisponible")));

      expect(await screen.findByText(/· Non confirmé/)).toBeInTheDocument();
      expect(button("Présent")).toHaveAttribute("aria-pressed", "false");
      await neverAllFound();
    });

    it("keeps a doubt when a later tap is refused", async () => {
      getTrainingSession.mockResolvedValueOnce(alone).mockRejectedValue(new ApiError(401, "Session expirée"));
      setTrainingParticipantPresence
        .mockRejectedValueOnce(offline())
        .mockRejectedValue(new ApiError(401, "Session expirée"));
      afficher();
      await shown();
      await userEvent.click(button("Absent"));
      await screen.findByText(/· Non confirmé/);
      await userEvent.click(button("Absent"));

      await waitFor(() => expect(toast.error).toHaveBeenCalledTimes(2));
      expect(screen.getByText(/· Non confirmé/)).toBeInTheDocument();
      expect(button("Absent")).toHaveAttribute("aria-pressed", "false");
      await neverAllFound();
    });

    it("does not say all found when the read after an addition fails", async () => {
      getTrainingSession.mockResolvedValueOnce(alone).mockRejectedValue(offline());
      addTrainingParticipant.mockResolvedValue(both);
      afficher();
      await shown();
      await addZoe();

      expect(await screen.findByText("La liste n'a pas pu être actualisée.")).toBeInTheDocument();
      const panel = await finalCall();
      expect(panel).not.toHaveTextContent("ont été retrouvés");
      expect(panel).toHaveTextContent("Pointage non confirmé : Zoé Roux.");
    });

    it("names a youth whose addition got no answer, absent from the list", async () => {
      getTrainingSession.mockResolvedValueOnce(alone).mockRejectedValue(offline());
      addTrainingParticipant.mockRejectedValue(offline());
      afficher();
      await shown();
      await addZoe();

      await waitFor(() =>
        expect(toast.error).toHaveBeenCalledWith("Ajout de Zoé Roux non confirmé. Erreur réseau"),
      );
      expect(toast.success).not.toHaveBeenCalled();
      expect(screen.getByText("1 présent sur 1, 0 absent, 1 non confirmé")).toBeInTheDocument();
      const panel = await finalCall();
      expect(panel).not.toHaveTextContent("ont été retrouvés");
      expect(panel).toHaveTextContent("Pointage non confirmé : Zoé Roux.");
    });

    it("rereads after an addition with a lost answer, and shows the youth the server has", async () => {
      getTrainingSession.mockResolvedValueOnce(alone).mockResolvedValue(both);
      addTrainingParticipant.mockRejectedValue(offline());
      afficher();
      await shown();
      await addZoe();

      expect(await screen.findByRole("group", { name: "Présence de Zoé Roux" })).toBeInTheDocument();
      expect(screen.queryByText(/non confirmé$/)).not.toBeInTheDocument();
    });

    it("remembers an addition in flight across a profile visit", async () => {
      let resolve!: (s: TrainingSessionDetail) => void;
      getTrainingSession.mockResolvedValueOnce(alone).mockResolvedValue(both);
      addTrainingParticipant.mockReturnValue(new Promise((ok) => (resolve = ok)));
      const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 30_000 } } });
      const first = afficher(client);
      await shown();
      await addZoe();
      first.unmount();

      afficher(client);
      await shown();
      const panel = await finalCall();
      expect(panel).not.toHaveTextContent("ont été retrouvés");
      expect(panel).toHaveTextContent("Pointage non confirmé : Zoé Roux.");
      await act(async () => resolve(both));
      expect(await screen.findByRole("checkbox", { name: "Zoé Roux" })).toBeInTheDocument();
    });

    it("reads again when an addition and a check-in both end after the screen was left", async () => {
      let added!: (s: TrainingSessionDetail) => void;
      let checked!: (s: TrainingSessionDetail) => void;
      getTrainingSession.mockResolvedValueOnce(session(youth(42, null))).mockResolvedValue(both);
      addTrainingParticipant.mockReturnValue(new Promise((ok) => (added = ok)));
      setTrainingParticipantPresence.mockReturnValue(new Promise((ok) => (checked = ok)));
      const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 30_000 } } });
      const first = afficher(client);
      await shown();
      await addZoe();
      await userEvent.click(button("Présent"));
      first.unmount();
      await act(async () => added(both));
      await act(async () => checked(both));

      afficher(client);
      expect(await screen.findByRole("group", { name: "Présence de Zoé Roux" })).toBeInTheDocument();
    });

    it("holds « all found » until the list is read after a successful check-in", async () => {
      getTrainingSession.mockResolvedValueOnce(both).mockRejectedValue(offline());
      setTrainingParticipantPresence.mockResolvedValue(both);
      afficher();
      await shown();
      await userEvent.click(button("Présent"));
      await screen.findByText("La liste n'a pas pu être actualisée.");

      const panel = await finalCall();
      expect(panel).not.toHaveTextContent("ont été retrouvés");
      expect(panel).toHaveTextContent("La liste n'a pas pu être relue : rien n'est confirmé.");
    });

    it("does not call a session empty while its first addition has no answer", async () => {
      getTrainingSession.mockResolvedValueOnce(session()).mockRejectedValue(offline());
      addTrainingParticipant.mockRejectedValue(offline());
      afficher();
      await screen.findByText("Aucun jeune inscrit");
      await addZoe();

      expect(await screen.findByText("Pointage non confirmé : Zoé Roux.")).toBeInTheDocument();
      expect(screen.queryByText("Aucun jeune inscrit")).not.toBeInTheDocument();
    });

    it("ignores a read launched before the last write ended", async () => {
      let late!: (s: TrainingSessionDetail) => void;
      getTrainingSession
        .mockResolvedValueOnce(session(youth(42, null), youth(43, true)))
        .mockReturnValueOnce(new Promise((ok) => (late = ok)))
        .mockRejectedValue(offline());
      setTrainingParticipantPresence.mockRejectedValue(offline());
      afficher();
      await shown();
      await userEvent.click(button("Présent"));
      await waitFor(() => expect(getTrainingSession).toHaveBeenCalledTimes(2));
      await userEvent.click(button("Présent"));
      await waitFor(() => expect(toast.error).toHaveBeenCalledTimes(2));
      await act(async () => late(session(youth(42, false), youth(43, true))));

      expect(screen.getByText(/· Non confirmé/)).toBeInTheDocument();
      await neverAllFound();
    });

    it.each([
      ["keeps the doubt on a read older than the write", null, true],
      ["lifts it once a read contains the write", true, false],
    ])("%s (#2063)", async (_, read, doubtful) => {
      getTrainingSession.mockResolvedValueOnce(session(youth(42, null))).mockResolvedValue(session(youth(42, read)));
      setTrainingParticipantPresence.mockRejectedValue(new ApiError(504, "Délai dépassé"));
      afficher();
      await shown();
      await userEvent.click(button("Présent"));
      await waitFor(() => expect(getTrainingSession).toHaveBeenCalledTimes(2));
      await act(async () => {});

      expect(screen.queryByText(/· Non confirmé/) !== null).toBe(doubtful);
    });

    it("keeps the doubt of two different lost sends, whatever the read says (#2063)", async () => {
      getTrainingSession.mockResolvedValue(session(youth(42, false)));
      setTrainingParticipantPresence.mockRejectedValue(offline());
      afficher();
      await shown();
      await userEvent.click(button("Présent"));
      await screen.findByText(/· Non confirmé/);
      await userEvent.click(button("Absent"));
      await waitFor(() => expect(getTrainingSession).toHaveBeenCalledTimes(3));
      await act(async () => {});

      expect(screen.getByText(/· Non confirmé/)).toBeInTheDocument();
    });

    const coach = () => new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 30_000 } } });
    const sessionKey = ["admin-training-session", 1];
    const openTab = (name: RegExp) => userEvent.click(screen.getByRole("tab", { name }));
    const cached = () => {
      const client = coach();
      client.setQueryData(sessionKey, alone, { updatedAt: Date.now() - 120_000 });
      client.setQueryData(["session"], AVEC_ECRITURE);
      client.setQueryData(["admin-profiles"], [ALIX, ZOE]);
      return client;
    };

    it("does not say all found on a cached list that cannot be read again", async () => {
      getTrainingSession.mockRejectedValue(offline());
      afficher(cached());

      await screen.findByText("La liste n'a pas pu être actualisée.");
      await neverAllFound();
    });

    it("does not say all found on a cached list while offline, and says why", async () => {
      onlineManager.setOnline(false);
      onTestFinished(() => onlineManager.setOnline(true));
      afficher(cached());
      await shown();

      const panel = await finalCall();
      expect(panel).not.toHaveTextContent("ont été retrouvés");
      expect(panel).toHaveTextContent("Pas de réseau : la liste n'a pas pu être relue");
    });

    it("withdraws « all found » when a later read of the session fails", async () => {
      getTrainingSession.mockResolvedValue(alone);
      const client = coach();
      afficher(client);
      await shown();
      const panel = await finalCall();
      await waitFor(() => expect(panel).toHaveTextContent("ont été retrouvés"));

      getTrainingSession.mockRejectedValue(offline());
      await act(() => client.refetchQueries({ queryKey: sessionKey }));

      await waitFor(() => expect(panel).not.toHaveTextContent("ont été retrouvés"));
    });

    it("reads the list at each visit of the end roll call, which starts over", async () => {
      getTrainingSession.mockResolvedValue(alone);
      afficher();
      await shown();
      await finalCall();
      await openTab(/appel de début/i);

      getTrainingSession.mockResolvedValue(both);
      await openTab(/appel de fin/i);

      expect(await screen.findByRole("checkbox", { name: "Zoé Roux" })).not.toBeChecked();
      expect(screen.getByRole("checkbox", { name: "Alix Martin" })).not.toBeChecked();
      expect(screen.getByRole("tabpanel")).toHaveTextContent("2 jeunes restants");
    });

    it.each([
      ["succeeds", false, (read: PromiseWithResolvers<TrainingSessionDetail>) => read.resolve(alone)],
      ["fails", false, (read: PromiseWithResolvers<TrainingSessionDetail>) => read.reject(offline())],
      ["is suspended offline", true, () => {}],
    ])("keeps the ticks of the visit when its read %s", async (_outcome, coupe, finir) => {
      const read = Promise.withResolvers<TrainingSessionDetail>();
      getTrainingSession.mockResolvedValueOnce(alone).mockReturnValue(read.promise);
      onTestFinished(() => onlineManager.setOnline(true));
      afficher();
      await shown();
      if (coupe) onlineManager.setOnline(false);
      await openTab(/appel de fin/i);
      await userEvent.click(screen.getByRole("checkbox", { name: "Alix Martin" }));

      await act(async () => finir(read));
      await waitFor(() =>
        expect(screen.getByRole("tabpanel")).toHaveTextContent(
          coupe ? "Pas de réseau" : /ont été retrouvés|n'a pas pu être relue/,
        ),
      );

      expect(screen.getByRole("checkbox", { name: "Alix Martin" })).toBeChecked();
    });

    it("says the read failed, and leaves the roll call usable", async () => {
      getTrainingSession.mockResolvedValueOnce(alone).mockRejectedValue(offline());
      afficher();
      await shown();

      const panel = await finalCall();

      await waitFor(() => expect(panel).toHaveTextContent("La liste n'a pas pu être relue"));
      expect(screen.getByRole("checkbox", { name: "Alix Martin" })).toBeChecked();
      expect(panel).not.toHaveTextContent("ont été retrouvés");
    });

    it("lets the new account's read finish when the previous account's read lands late", async () => {
      const reads: PromiseWithResolvers<TrainingSessionDetail>[] = [];
      getTrainingSession.mockResolvedValueOnce(alone).mockImplementation(() => {
        reads.push(Promise.withResolvers<TrainingSessionDetail>());
        return reads.at(-1)!.promise;
      });
      const client = coach();
      afficher(client);
      await shown();
      await openTab(/appel de fin/i);
      await waitFor(() => expect(reads).toHaveLength(1));

      // Ce que fait `AppelMemorySync` au changement de compte.
      act(() => {
        client.removeQueries({ queryKey: ["appel-local"] });
        void client.resetQueries({ queryKey: ["admin-training-session"] });
      });
      await waitFor(() => expect(reads).toHaveLength(2));
      await act(async () => reads[0].resolve(alone));
      await act(async () => reads[1].resolve(both));

      expect(await screen.findByText("2 présents sur 2, 0 absent")).toBeInTheDocument();
    });

    it("keeps a session note saved while the read after a check-in is in flight", async () => {
      const reads: ((s: TrainingSessionDetail) => void)[] = [];
      const noted = (note: string) => ({ ...session(youth(42, true)), note });
      getTrainingSession.mockResolvedValueOnce({ ...session(youth(42, null)), note: "avant" });
      setTrainingParticipantPresence.mockResolvedValue(alone);
      updateTrainingSession.mockResolvedValue(noted("après"));
      const client = coach();
      afficher(client);
      await shown();
      getTrainingSession.mockImplementation(() => new Promise((ok) => reads.push(ok)));
      await userEvent.click(button("Présent"));
      await waitFor(() => expect(reads).toHaveLength(2));

      await userEvent.clear(screen.getByLabelText("Note de séance"));
      await userEvent.type(screen.getByLabelText("Note de séance"), "après");
      await userEvent.click(screen.getByRole("button", { name: "Enregistrer la note" }));
      await waitFor(() => expect(reads.length).toBeGreaterThan(2));
      await act(async () => reads.slice(0, 2).forEach((read) => read(noted("avant"))));
      await act(async () => reads.slice(2).forEach((read) => read(noted("après"))));

      await waitFor(() => expect(client.getQueryData<TrainingSessionDetail>(sessionKey)?.note).toBe("après"));
      await act(async () => {});
      expect(client.getQueryData<TrainingSessionDetail>(sessionKey)?.note).toBe("après");
    });

    it("keeps the reread alert while the next read is under way", async () => {
      getTrainingSession.mockResolvedValueOnce(session(youth(42, null))).mockRejectedValueOnce(offline());
      getTrainingSession.mockReturnValue(new Promise(() => {}));
      setTrainingParticipantPresence.mockRejectedValue(offline());
      afficher();
      await shown();
      await userEvent.click(button("Présent"));
      await screen.findByText("La liste n'a pas pu être actualisée.");

      await userEvent.click(button("Absent"));
      await waitFor(() => expect(getTrainingSession).toHaveBeenCalledTimes(3));

      expect(screen.getByText("La liste n'a pas pu être actualisée.")).toBeInTheDocument();
    });
  });

  it("says why the buttons are missing when the session cannot be read, and retries (#2061)", async () => {
    getSession.mockRejectedValueOnce(new ApiError(503, "Indisponible"));
    getTrainingSession.mockResolvedValue({
      ...DETAIL_UN_PARTICIPANT,
      participants: [{ ...DETAIL_UN_PARTICIPANT.participants[0], emergency_contact: "Mère 06 00 00 00 00" }],
    });
    afficher();

    expect(await screen.findByText(/Le pointage est indisponible/)).toBeInTheDocument();
    expect(screen.getByText("Alix Martin")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "06 00 00 00 00" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Réessayer de lire vos droits" }));

    expect(await screen.findByRole("button", { name: "Présent" })).toBeInTheDocument();
    expect(screen.queryByText(/Le pointage est indisponible/)).not.toBeInTheDocument();
  });

  it("does not mention an unavailable roll call to a reader without jeunes:write (#2061)", async () => {
    getSession.mockResolvedValue(LECTURE_SEULE);
    getTrainingSession.mockResolvedValue(DETAIL_UN_PARTICIPANT);
    afficher();

    await screen.findByText("Alix Martin");

    expect(screen.queryByText(/Le pointage est indisponible/)).not.toBeInTheDocument();
  });

  it("keeps the final roll call ticks while an unreadable session is read again (#954)", async () => {
    getSession.mockRejectedValueOnce(new ApiError(503, "Indisponible")).mockReturnValue(new Promise(() => {}));
    getTrainingSession.mockResolvedValue({
      ...DETAIL_UN_PARTICIPANT,
      participants: [{ ...DETAIL_UN_PARTICIPANT.participants[0], present: true }],
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    afficher(client);
    await userEvent.click(await screen.findByRole("tab", { name: /appel de fin/i }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Alix Martin" }));

    act(() => void client.refetchQueries({ queryKey: ["session"] }));
    await waitFor(() => expect(getSession).toHaveBeenCalledTimes(2));

    expect(screen.getByRole("checkbox", { name: "Alix Martin" })).toBeChecked();
  });

  it("keeps the unsaved session note when the screen is left and reopened (#2050)", async () => {
    getTrainingSession.mockResolvedValue(DETAIL_UN_PARTICIPANT);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const first = afficher(client);
    await userEvent.type(await screen.findByLabelText("Note de séance"), "Bassin partagé");
    first.unmount();

    const second = afficher(client);
    expect(await screen.findByLabelText("Note de séance")).toHaveValue("Bassin partagé");
    second.unmount();

    // Ce que fait `AppelMemorySync` à la fin de session ou au changement de compte.
    client.removeQueries({ queryKey: ["appel-local"] });
    afficher(client);
    expect(await screen.findByLabelText("Note de séance")).toHaveValue("");
    expect(updateTrainingSession).not.toHaveBeenCalled();
  });

  it("keeps the note drafts and the pending choice when the screen is left and reopened", async () => {
    let resolve!: () => void;
    getTrainingSession.mockResolvedValue(DETAIL_UN_PARTICIPANT);
    setTrainingParticipantPresence.mockReturnValueOnce(
      new Promise<void>((ok) => (resolve = ok)),
    ).mockResolvedValue(DETAIL_UN_PARTICIPANT);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const first = afficher(client);
    await userEvent.click(await screen.findByRole("button", { name: "Ajouter une note" }));
    await userEvent.type(screen.getByLabelText("Note"), "Bon crawl");
    await userEvent.keyboard("{Escape}");
    await userEvent.click(await screen.findByRole("button", { name: "Présent" }));
    first.unmount();

    afficher(client);
    expect(await screen.findByRole("button", { name: "Reprendre la note" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Présent" })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(screen.getByRole("button", { name: "Absent" }));
    expect(setTrainingParticipantPresence).toHaveBeenCalledTimes(1);

    await act(async () => resolve());
    await waitFor(() => expect(setTrainingParticipantPresence).toHaveBeenLastCalledWith(1, 42, false));
  });

  it("cannot save a note twice while the first send is still in flight", async () => {
    let resolve!: () => void;
    getTrainingSession.mockResolvedValue(DETAIL_UN_PARTICIPANT);
    addProfileLogEntry.mockReturnValue(new Promise<void>((ok) => (resolve = ok)));
    afficher();
    await userEvent.click(await screen.findByRole("button", { name: "Ajouter une note" }));
    await userEvent.type(screen.getByLabelText("Note"), "Bon crawl");
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
    await userEvent.keyboard("{Escape}");

    await userEvent.click(await screen.findByRole("button", { name: "Reprendre la note" }));
    expect(screen.getByRole("button", { name: "Enregistrer" })).toBeDisabled();
    expect(screen.getByLabelText("Note")).toHaveAttribute("readonly");

    await act(async () => resolve());
    expect(addProfileLogEntry).toHaveBeenCalledTimes(1);
  });

  it("links to the saved session note from under the counter", async () => {
    getTrainingSession.mockResolvedValue({ ...DETAIL_UN_PARTICIPANT, note: "Eau froide" });
    afficher();

    const link = await screen.findByRole("link", { name: "Voir la note de séance" });
    expect(document.querySelector(link.getAttribute("href")!)).toContainElement(screen.getByLabelText("Note de séance"));
    await userEvent.click(screen.getByRole("tab", { name: /appel de fin/i }));
    expect(screen.queryByRole("link", { name: "Voir la note de séance" })).not.toBeInTheDocument();
  });

  it("keeps the skeleton until the session is known, rather than a list without its buttons", async () => {
    let resolveSession: (s: SessionUser) => void = () => {};
    getSession.mockReturnValue(new Promise<SessionUser>((resolve) => (resolveSession = resolve)));
    getTrainingSession.mockResolvedValue(DETAIL_UN_PARTICIPANT);
    afficher();
    await screen.findByRole("heading", { level: 1, name: "Appel du 20/09/2026" });
    expect(screen.queryByText("Alix Martin")).not.toBeInTheDocument();

    await act(async () => resolveSession(AVEC_ECRITURE));
    expect(await screen.findByRole("button", { name: "Présent" })).toBeInTheDocument();
  });

  it("puts the youths before the session note and the late addition", async () => {
    getTrainingSession.mockResolvedValue(DETAIL_UN_PARTICIPANT);
    afficher();
    const present = await screen.findByRole("button", { name: "Présent" });
    for (const label of ["Ajouter un jeune", "Note de séance"]) {
      expect(present.compareDocumentPosition(screen.getByLabelText(label))).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    }
  });

  it("keeps the unsaved note of each youth when its dialog closes", async () => {
    getTrainingSession.mockResolvedValue({
      ...DETAIL_UN_PARTICIPANT,
      participants: [DETAIL_UN_PARTICIPANT.participants[0], { ...DETAIL_UN_PARTICIPANT.participants[0], profile_id: 43 }],
    });
    addProfileLogEntry.mockResolvedValue({});
    afficher();
    await userEvent.click((await screen.findAllByRole("button", { name: "Ajouter une note" }))[0]);
    await userEvent.type(screen.getByLabelText("Note"), "Bon crawl");
    await userEvent.keyboard("{Escape}");

    await userEvent.click(await screen.findByRole("button", { name: "Ajouter une note" }));
    expect(screen.getByRole("dialog")).toHaveTextContent("Zoé Roux");
    expect(screen.getByLabelText("Note")).toHaveValue("");
    await userEvent.keyboard("{Escape}");

    await userEvent.click(await screen.findByRole("button", { name: "Reprendre la note" }));
    expect(screen.getByLabelText("Note")).toHaveValue("Bon crawl");
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
    expect(addProfileLogEntry).toHaveBeenCalledWith(42, "Bon crawl", expect.any(String), expect.any(String));
    expect(await screen.findAllByRole("button", { name: "Ajouter une note" })).toHaveLength(2);
  });

  it("bascule vers l'appel de fin sans écrire aucune donnée", async () => {
    const detail: TrainingSessionDetail = {
      ...DETAIL_UN_PARTICIPANT,
      participants: [{ profile_id: 42, present: true, added_manually: true, category: null, created_at: "2026-09-15T10:00:00Z", emergency_contact: null }],
    };
    getTrainingSession.mockResolvedValue(detail);

    afficher();
    await screen.findByText("Alix Martin");
    await userEvent.click(screen.getByRole("tab", { name: /appel de fin/i }));

    expect(await screen.findByText(/1 jeune restant/i)).toBeInTheDocument();
    expect(setTrainingParticipantPresence).not.toHaveBeenCalled();
  });
});
