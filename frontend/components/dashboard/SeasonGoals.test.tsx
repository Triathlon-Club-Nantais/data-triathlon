import { onlineManager, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from "vitest";
import type { Race } from "@/lib/calendar/races";
import type { SeasonGoal, SessionUser } from "@/lib/types";

const { getSession, getSeasonGoals, createSeasonGoal, updateSeasonGoal, deleteSeasonGoal, listCourses } = vi.hoisted(() => ({
  getSession: vi.fn(),
  getSeasonGoals: vi.fn(),
  createSeasonGoal: vi.fn(),
  updateSeasonGoal: vi.fn(),
  deleteSeasonGoal: vi.fn(),
  listCourses: vi.fn(),
}));
vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return {
    ...original,
    apiClient: { ...original.apiClient, getSession, getSeasonGoals, createSeasonGoal, updateSeasonGoal, deleteSeasonGoal, listCourses },
  };
});

let searchParams = new URLSearchParams();
vi.mock("next/navigation", () => ({ usePathname: () => "/mon-espace", useSearchParams: () => searchParams }));

import { eventTypeLabel } from "@/lib/constants";
import { queryKeys } from "@/lib/queries/keys";
import { formatDate } from "@/lib/utils/date";
import { currentSeason, seasonLabel } from "@/lib/utils/season";
import { SeasonGoals } from "./SeasonGoals";
import { libelle, progression } from "@/lib/utils/season-goal";

const LEA = { id: 42, prenom: "Léa", nom: "Martin" };
const TEMPS: SeasonGoal = {
  id: 1, season: 2025, kind: "time", event_type: "triathlon-m", target: 9000,
  best_time: "2:35:10", count: null, reached: false,
  course_id: null, race_name: null, race_date: null, major: false, public: false, outcome: "missed",
};
const NOMBRE: SeasonGoal = {
  id: 2, season: 2025, kind: "count", event_type: null, target: 6, best_time: null, count: 6, reached: true,
  course_id: null, race_name: null, race_date: null, major: false, public: false, outcome: "reached",
};

function session(athlete: SessionUser["athlete"]): SessionUser {
  return { id: 1, email: "lea@exemple.fr", permissions: [], roles: [], groups: [], athlete, athlete_claim: null } as unknown as SessionUser;
}

const fetchCalendrier = vi.fn();

// Pinned: on 1 September, Paris changes season two hours before `currentSeason`.
const AUJOURDHUI = "2026-12-25";

function race(over: Partial<Race> = {}): Race {
  return {
    id: "tri/nantes#s", date: AUJOURDHUI, name: "Triathlon de l’Erdre", department: "44", kind: "Triathlon",
    formats: "S Open", town: "Nantes", access: "", journey: "", lastMile: "", status: "non_verifie", openAt: null,
    openWindow: null, fullFormats: [], lastCheckedAt: null, registrationUrl: null, pageUrl: "https://example.org", coords: null,
    ...over,
  };
}

function calendrier(...races: Race[]) {
  fetchCalendrier.mockImplementation(async () => Response.json(races));
}

const nouveauClient = () => new QueryClient({ defaultOptions: { queries: { retry: false } } });

function afficher(seasons: number[] = [currentSeason()], client = nouveauClient()) {
  return render(
    <QueryClientProvider client={client}>
      <SeasonGoals seasons={seasons} />
    </QueryClientProvider>,
  );
}

afterEach(() => vi.useRealTimers());
beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: new Date(`${AUJOURDHUI}T10:00:00Z`) });
  vi.clearAllMocks();
  document.cookie = "tcn_logged_in=1; path=/";
  getSession.mockResolvedValue(session(LEA));
  getSeasonGoals.mockResolvedValue([TEMPS, NOMBRE]);
  calendrier();
  vi.stubGlobal("fetch", fetchCalendrier);
  searchParams = new URLSearchParams();
  // Next reflects replaceState in useSearchParams; the mock does the same.
  vi.spyOn(window.history, "replaceState").mockImplementation((_s, _t, url) => {
    searchParams = new URLSearchParams(String(url).split("?")[1]);
  });
});

describe("SeasonGoals (#1373)", () => {
  it("lists each goal with its progress", async () => {
    afficher();

    const temps = (await screen.findByText("Triathlon M en moins de 2:30:00")).closest("li") as HTMLElement;
    expect(temps).toHaveTextContent("Meilleur temps : 2:35:10");
    expect(temps).not.toHaveTextContent("Atteint");
    const nombre = screen.getByText("6 épreuves").closest("li") as HTMLElement;
    expect(nombre).toHaveTextContent("6 sur 6");
    expect(nombre).toHaveTextContent("Atteint");
  });

  it("retries a failed goals read", async () => {
    getSeasonGoals.mockRejectedValueOnce(new Error("Erreur réseau"));
    afficher();

    const retry = await screen.findByRole("button", { name: "Réessayer" });
    expect(screen.getByRole("alert")).toHaveTextContent("Erreur réseau");
    await userEvent.click(retry);

    expect(await screen.findByText("6 épreuves")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByRole("heading", { name: /^Objectifs/ })).toHaveFocus();
  });

  it("shows a retry made offline as in progress", async () => {
    getSeasonGoals.mockRejectedValueOnce(new Error("Erreur réseau"));
    afficher();

    const retry = await screen.findByRole("button", { name: "Réessayer" });
    onTestFinished(() => onlineManager.setOnline(true));
    onlineManager.setOnline(false);
    await userEvent.click(retry);
    await waitFor(() => expect(retry).toHaveTextContent("Nouvelle tentative…"));

    onlineManager.setOnline(true);
    expect(await screen.findByText("6 épreuves")).toBeInTheDocument();
  });

  it("leaves the focus to the form a calendar race opens after a retry", async () => {
    searchParams = new URLSearchParams("onglet=objectifs&epreuve=inconnue");
    getSeasonGoals.mockRejectedValueOnce(new Error("Erreur réseau"));
    afficher();

    await userEvent.click(await screen.findByRole("button", { name: "Réessayer" }));

    await waitFor(() => expect(screen.getByRole("radio", { name: "Une épreuve cible" })).toHaveFocus());
  });

  it("keeps the goals and the form being filled when a later read fails", async () => {
    const client = nouveauClient();
    afficher(undefined, client);
    await userEvent.click(await screen.findByRole("button", { name: "Ajouter un objectif" }));
    await userEvent.click(screen.getByRole("radio", { name: "Nombre d'épreuves" }));
    await userEvent.type(screen.getByLabelText("Nombre d'épreuves visé"), "7");

    getSeasonGoals.mockRejectedValueOnce(new Error("Erreur réseau"));
    await act(() => client.invalidateQueries({ queryKey: queryKeys.seasonGoals() }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Erreur réseau");
    expect(screen.getByText("6 épreuves")).toBeInTheDocument();
    expect(screen.getByLabelText("Nombre d'épreuves visé")).toHaveValue("7");

    await userEvent.click(screen.getByRole("button", { name: "Réessayer" }));
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    expect(screen.getByLabelText("Nombre d'épreuves visé")).toHaveValue("7");
  });

  it("adds a time goal from the form", async () => {
    createSeasonGoal.mockResolvedValue(TEMPS);
    afficher();

    await userEvent.click(await screen.findByRole("button", { name: "Ajouter un objectif" }));
    await userEvent.selectOptions(screen.getByLabelText("Discipline"), "triathlon-m");
    await userEvent.type(screen.getByLabelText("Temps cible"), "2:30:00");
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));

    await waitFor(() =>
      expect(createSeasonGoal).toHaveBeenCalledWith({ kind: "time", event_type: "triathlon-m", target: 9000, major: false, public: false }),
    );
  });

  it("adds a count goal on every discipline", async () => {
    createSeasonGoal.mockResolvedValue(NOMBRE);
    afficher();

    await userEvent.click(await screen.findByRole("button", { name: "Ajouter un objectif" }));
    await userEvent.click(screen.getByRole("radio", { name: "Nombre d'épreuves" }));
    await userEvent.type(screen.getByLabelText("Nombre d'épreuves visé"), "6");
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));

    await waitFor(() => expect(createSeasonGoal).toHaveBeenCalledWith({ kind: "count", event_type: null, target: 6, major: false, public: false }));
  });

  it("refuses a malformed time without calling the server", async () => {
    afficher();

    await userEvent.click(await screen.findByRole("button", { name: "Ajouter un objectif" }));
    await userEvent.selectOptions(screen.getByLabelText("Discipline"), "triathlon-m");
    await userEvent.type(screen.getByLabelText("Temps cible"), "2h30");
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));

    expect(await screen.findByText(/Format attendu H:MM:SS/)).toBeInTheDocument();
    expect(createSeasonGoal).not.toHaveBeenCalled();
  });

  it("focuses the form on opening, then the card title once saved or cancelled", async () => {
    createSeasonGoal.mockResolvedValue(NOMBRE);
    afficher();
    const titre = await screen.findByRole("heading", { name: /^Objectifs/ });
    const annonce = screen.getByRole("status");
    expect(annonce).toHaveTextContent("");

    await userEvent.click(await screen.findByRole("button", { name: "Ajouter un objectif" }));
    expect(screen.getByRole("radio", { name: "Un temps à battre" })).toHaveFocus();
    await userEvent.click(screen.getByRole("button", { name: "Annuler" }));
    expect(titre).toHaveFocus();
    expect(annonce).toHaveTextContent("");

    const ligne = screen.getByText("6 épreuves").closest("li") as HTMLElement;
    updateSeasonGoal.mockResolvedValue(NOMBRE);
    await userEvent.click(within(ligne).getByRole("button", { name: /Modifier/ }));
    expect(screen.getByRole("radio", { name: "Nombre d'épreuves" })).toHaveFocus();
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
    await waitFor(() => expect(annonce).toHaveTextContent("Objectif enregistré."));
    expect(titre).toHaveFocus();
  });

  it("deletes a goal after confirmation", async () => {
    deleteSeasonGoal.mockResolvedValue(null);
    afficher();

    const ligne = (await screen.findByText("6 épreuves")).closest("li") as HTMLElement;
    await userEvent.click(within(ligne).getByRole("button", { name: "Supprimer l'objectif « 6 épreuves »" }));
    await userEvent.click(await screen.findByRole("button", { name: "Supprimer l'objectif" }));

    await waitFor(() => expect(deleteSeasonGoal).toHaveBeenCalledWith(2));
  });

  it("announces a deletion and leaves the focus on the card title, not back on the dialog's trigger", async () => {
    deleteSeasonGoal.mockResolvedValue(null);
    getSeasonGoals.mockResolvedValueOnce([TEMPS, NOMBRE]).mockResolvedValue([TEMPS]);
    afficher();
    const titre = await screen.findByRole("heading", { name: /^Objectifs/ });
    const annonce = screen.getByRole("status");

    await userEvent.click(await screen.findByRole("button", { name: "Supprimer l'objectif « 6 épreuves »" }));
    await userEvent.click(await screen.findByRole("button", { name: "Supprimer l'objectif" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(titre).toHaveFocus());
    expect(annonce).toHaveTextContent("Objectif supprimé.");
    // Le dialogue ne reprend pas le focus après coup.
    await new Promise((r) => setTimeout(r, 100));
    expect(titre).toHaveFocus();
  });

  it.each([
    ["closes the form of the goal it deletes", NOMBRE, false],
    ["leaves another goal's form open", TEMPS, true],
  ])("%s", async (_case, edited, stays) => {
    deleteSeasonGoal.mockResolvedValue(null);
    getSeasonGoals.mockResolvedValueOnce([TEMPS, NOMBRE]).mockResolvedValue([TEMPS]);
    afficher();

    await userEvent.click(await screen.findByRole("button", { name: `Modifier l'objectif « ${libelle(edited)} »` }));
    await userEvent.click(screen.getByRole("button", { name: "Supprimer l'objectif « 6 épreuves »" }));
    await userEvent.click(await screen.findByRole("button", { name: "Supprimer l'objectif" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.queryAllByRole("button", { name: "Enregistrer" })).toHaveLength(stays ? 1 : 0);
  });

  it("gives the focus back to the trigger when a deletion is abandoned", async () => {
    afficher();

    const bouton = await screen.findByRole("button", { name: "Supprimer l'objectif « 6 épreuves »" });
    await userEvent.click(bouton);
    await userEvent.click(await screen.findByRole("button", { name: "Renoncer" }));

    await waitFor(() => expect(bouton).toHaveFocus());
  });

  it("names the season in the card title and no longer repeats the recap link", async () => {
    afficher();

    expect(await screen.findByRole("heading", { level: 2, name: `Objectifs, ${seasonLabel(currentSeason())}` })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Récap de la saison passée" })).toBeNull();
    expect(getSeasonGoals).toHaveBeenCalledWith(currentSeason());
  });

  it("shows a past season's goals read only", async () => {
    const passee = currentSeason() - 1;
    afficher([passee]);

    expect(await screen.findByRole("heading", { level: 2, name: `Objectifs, ${seasonLabel(passee)}` })).toBeInTheDocument();
    expect(await screen.findByText("6 épreuves")).toBeInTheDocument();
    expect(getSeasonGoals).toHaveBeenCalledWith(passee);
    expect(screen.queryByRole("button", { name: "Ajouter un objectif" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Modifier|Supprimer/ })).toBeNull();
  });

  it("falls back to the current season and says so when several seasons are selected", async () => {
    afficher([currentSeason(), currentSeason() - 1]);

    expect(await screen.findByRole("heading", { level: 2, name: `Objectifs, ${seasonLabel(currentSeason())}` })).toBeInTheDocument();
    expect(screen.getByText(/Plusieurs saisons sont sélectionnées/)).toBeInTheDocument();
    expect(getSeasonGoals).toHaveBeenCalledWith(currentSeason());
    expect(await screen.findByRole("button", { name: "Ajouter un objectif" })).toBeInTheDocument();
  });

  it("does not announce several seasons for an empty selection", async () => {
    afficher([]);

    expect(await screen.findByRole("heading", { level: 2, name: `Objectifs, ${seasonLabel(currentSeason())}` })).toBeInTheDocument();
    expect(screen.queryByText(/Plusieurs saisons/)).toBeNull();
    expect(getSeasonGoals).toHaveBeenCalledWith(currentSeason());
  });

  it("shows nothing without a claimed athlete", async () => {
    getSession.mockResolvedValue(session(null));
    afficher();

    await waitFor(() => expect(getSession).toHaveBeenCalled());
    expect(screen.queryByRole("heading", { level: 2 })).not.toBeInTheDocument();
    expect(getSeasonGoals).not.toHaveBeenCalled();
  });
});

const COURSE = { id: 7, name: "Triathlon de Nantes", event_date: `${currentSeason() + 1}-06-14`, event_type: "triathlon-m" };

function jourDecale(jours: number): string {
  const d = new Date();
  d.setDate(d.getDate() + jours);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

describe("SeasonGoals, épreuve cible (#1694)", () => {
  it("creates a goal on an imported race found by search", async () => {
    listCourses.mockResolvedValue([COURSE]);
    createSeasonGoal.mockResolvedValue(TEMPS);
    afficher();

    await userEvent.click(await screen.findByRole("button", { name: "Ajouter un objectif" }));
    await userEvent.click(screen.getByRole("radio", { name: "Une épreuve cible" }));
    await userEvent.type(screen.getByLabelText("Rechercher une épreuve"), "Nantes");
    await userEvent.click(await screen.findByRole("button", { name: /Triathlon de Nantes/ }));
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));

    expect(listCourses).toHaveBeenCalledWith({
      name: "Nantes",
      date_from: `${currentSeason()}-09-01`,
      date_to: `${currentSeason() + 1}-08-31`,
      page_size: 8,
    });
    await waitFor(() =>
      expect(createSeasonGoal).toHaveBeenCalledWith({ kind: "race", event_type: "triathlon-m", target: null, major: false, public: false, shared_with_club: false, course_id: 7 }),
    );
  });

  it("creates a goal on a free entry race with the major flag", async () => {
    createSeasonGoal.mockResolvedValue(TEMPS);
    afficher();

    await userEvent.click(await screen.findByRole("button", { name: "Ajouter un objectif" }));
    await userEvent.click(screen.getByRole("radio", { name: "Une épreuve cible" }));
    await userEvent.click(screen.getByRole("button", { name: "Saisir l'épreuve à la main" }));
    await userEvent.type(screen.getByLabelText("Nom de l'épreuve"), "Run du coin");
    await userEvent.type(screen.getByLabelText("Date de l'épreuve"), `${currentSeason() + 1}-05-02`);
    await userEvent.click(screen.getByRole("checkbox", { name: "Objectif majeur de la saison" }));
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));

    await waitFor(() =>
      expect(createSeasonGoal).toHaveBeenCalledWith({
        kind: "race", event_type: null, target: null, major: true, public: false, shared_with_club: false,
        race_name: "Run du coin", race_date: `${currentSeason() + 1}-05-02`,
      }),
    );
  });

  it("flags the missing name, links the error and focuses the field", async () => {
    afficher();

    await userEvent.click(await screen.findByRole("button", { name: "Ajouter un objectif" }));
    await userEvent.click(screen.getByRole("radio", { name: "Une épreuve cible" }));
    await userEvent.click(screen.getByRole("button", { name: "Saisir l'épreuve à la main" }));
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));

    const nom = screen.getByLabelText("Nom de l'épreuve");
    const alerte = await screen.findByRole("alert");
    expect(nom).toHaveFocus();
    expect(nom).toHaveAttribute("aria-invalid", "true");
    expect(nom).toHaveAttribute("aria-describedby", alerte.id);
    expect(screen.getByLabelText("Temps visé (facultatif)")).not.toHaveAttribute("aria-invalid");
  });

  it("announces the search state and the number of results", async () => {
    listCourses.mockResolvedValue([COURSE]);
    afficher();

    await userEvent.click(await screen.findByRole("button", { name: "Ajouter un objectif" }));
    await userEvent.click(screen.getByRole("radio", { name: "Une épreuve cible" }));
    expect(screen.getByText("Saisissez une partie du nom")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Rechercher une épreuve"), "Nantes");
    expect(await screen.findByText("1 épreuve trouvée")).toBeInTheDocument();
  });

  it("refuses a target time without a discipline", async () => {
    afficher();

    await userEvent.click(await screen.findByRole("button", { name: "Ajouter un objectif" }));
    await userEvent.click(screen.getByRole("radio", { name: "Une épreuve cible" }));
    await userEvent.click(screen.getByRole("button", { name: "Saisir l'épreuve à la main" }));
    await userEvent.type(screen.getByLabelText("Nom de l'épreuve"), "Run du coin");
    await userEvent.type(screen.getByLabelText("Date de l'épreuve"), `${currentSeason() + 1}-05-02`);
    await userEvent.type(screen.getByLabelText("Temps visé (facultatif)"), "2:30:00");
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));

    expect(await screen.findByText("Choisissez la discipline et le format du temps à battre.")).toBeInTheDocument();
    expect(createSeasonGoal).not.toHaveBeenCalled();
  });

  it("labels a race goal and its four outcomes", () => {
    const course: SeasonGoal = {
      ...TEMPS, kind: "race", target: null, course_id: 7, race_name: "Triathlon de Nantes",
      race_date: "2026-06-14", outcome: "awaiting_results",
    };
    expect(libelle(course)).toBe("Triathlon de Nantes, 14/06/2026");
    expect(progression(course)).toBe("En attente des résultats");
    expect(progression({ ...course, outcome: "reached", best_time: "2:25:00" })).toBe("Temps : 2:25:00");
    expect(progression({ ...course, outcome: "reached", best_time: null })).toBe("Résultat vérifié");
    expect(progression({ ...course, outcome: "missed", best_time: null })).toBe("Aucun résultat vérifié");
    expect(progression({ ...course, outcome: "upcoming", race_date: jourDecale(12) })).toBe("Dans 12 jours");
    expect(progression({ ...course, outcome: "upcoming", race_date: jourDecale(0) })).toBe("Aujourd'hui");
  });

  it("flags the major goal", async () => {
    getSeasonGoals.mockResolvedValue([{ ...NOMBRE, major: true }, TEMPS]);
    afficher();

    const ligne = (await screen.findByText("6 épreuves")).closest("li") as HTMLElement;
    expect(within(ligne).getByText("Majeur")).toBeInTheDocument();
    expect(within((await screen.findByText("Triathlon M en moins de 2:30:00")).closest("li") as HTMLElement).queryByText("Majeur")).toBeNull();
  });

  it("sends public: true when the box is checked", async () => {
    createSeasonGoal.mockResolvedValue(NOMBRE);
    afficher();

    await userEvent.click(await screen.findByRole("button", { name: "Ajouter un objectif" }));
    await userEvent.click(screen.getByLabelText("Nombre d'épreuves"));
    await userEvent.type(screen.getByLabelText("Nombre d'épreuves visé"), "6");
    await userEvent.click(screen.getByLabelText("Afficher sur ma fiche publique"));
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));

    await waitFor(() => expect(createSeasonGoal).toHaveBeenCalledWith(expect.objectContaining({ kind: "count", public: true })));
  });

  it("keeps a public goal public when another field is edited", async () => {
    getSeasonGoals.mockResolvedValue([{ ...NOMBRE, public: true }]);
    updateSeasonGoal.mockResolvedValue(NOMBRE);
    afficher();

    const ligne = (await screen.findByText("6 épreuves")).closest("li") as HTMLElement;
    expect(within(ligne).getByText("Public")).toBeInTheDocument();
    await userEvent.click(within(ligne).getByRole("button", { name: /Modifier/ }));
    const cible = screen.getByLabelText("Nombre d'épreuves visé");
    await userEvent.clear(cible);
    await userEvent.type(cible, "8");
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));

    await waitFor(() =>
      expect(updateSeasonGoal).toHaveBeenCalledWith(2, { kind: "count", event_type: null, target: 8, major: false, public: true }),
    );
  });

  it("shows a neutral pill on a missed goal", async () => {
    getSeasonGoals.mockResolvedValue([{ ...TEMPS, outcome: "missed" }, NOMBRE]);
    afficher();

    const ligne = (await screen.findByText("Triathlon M en moins de 2:30:00")).closest("li") as HTMLElement;
    expect(within(ligne).getByText("Non atteint")).toBeInTheDocument();
    expect(within(screen.getByText("6 épreuves").closest("li") as HTMLElement).queryByText("Non atteint")).toBeNull();
  });

  it("shows the search error", async () => {
    listCourses.mockRejectedValue(new Error("Recherche indisponible"));
    afficher();

    await userEvent.click(await screen.findByRole("button", { name: "Ajouter un objectif" }));
    await userEvent.click(screen.getByRole("radio", { name: "Une épreuve cible" }));
    await userEvent.type(screen.getByLabelText("Rechercher une épreuve"), "Nantes");

    expect(await screen.findByRole("alert")).toHaveTextContent("Recherche indisponible");
  });

  it("announces an empty search and does not search a blank query", async () => {
    listCourses.mockResolvedValue([]);
    afficher();

    await userEvent.click(await screen.findByRole("button", { name: "Ajouter un objectif" }));
    await userEvent.click(screen.getByRole("radio", { name: "Une épreuve cible" }));
    await userEvent.type(screen.getByLabelText("Rechercher une épreuve"), "   ");
    await new Promise((r) => setTimeout(r, 400));
    expect(listCourses).not.toHaveBeenCalled();

    await userEvent.type(screen.getByLabelText("Rechercher une épreuve"), "zzz");
    expect(await screen.findByText("Aucune épreuve de la saison ne correspond.")).toBeInTheDocument();
  });

  it("drops the other mode's fields when switching between a known and a free race", async () => {
    listCourses.mockResolvedValue([COURSE]);
    createSeasonGoal.mockResolvedValue(TEMPS);
    afficher();

    await userEvent.click(await screen.findByRole("button", { name: "Ajouter un objectif" }));
    await userEvent.click(screen.getByRole("radio", { name: "Une épreuve cible" }));
    await userEvent.type(screen.getByLabelText("Rechercher une épreuve"), "Nantes");
    await userEvent.click(await screen.findByRole("button", { name: /Triathlon de Nantes/ }));
    expect(screen.getByRole("button", { name: "Changer d'épreuve" })).toHaveFocus();

    await userEvent.click(screen.getByRole("button", { name: "Changer d'épreuve" }));
    expect(screen.getByLabelText("Rechercher une épreuve")).toHaveFocus();
    await userEvent.click(screen.getByRole("button", { name: "Saisir l'épreuve à la main" }));
    expect(screen.getByLabelText("Nom de l'épreuve")).toHaveFocus();
    await userEvent.type(screen.getByLabelText("Nom de l'épreuve"), "Run du coin");
    await userEvent.type(screen.getByLabelText("Date de l'épreuve"), `${currentSeason() + 1}-05-02`);
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));

    await waitFor(() => expect(createSeasonGoal).toHaveBeenCalled());
    expect(createSeasonGoal.mock.calls[0][0]).not.toHaveProperty("course_id");
  });

  it("sends no free entry fields once a known race is chosen after typing one", async () => {
    listCourses.mockResolvedValue([COURSE]);
    createSeasonGoal.mockResolvedValue(TEMPS);
    afficher();

    await userEvent.click(await screen.findByRole("button", { name: "Ajouter un objectif" }));
    await userEvent.click(screen.getByRole("radio", { name: "Une épreuve cible" }));
    await userEvent.click(screen.getByRole("button", { name: "Saisir l'épreuve à la main" }));
    await userEvent.type(screen.getByLabelText("Nom de l'épreuve"), "Run du coin");
    await userEvent.click(screen.getByRole("button", { name: "Revenir à la recherche" }));
    expect(screen.getByLabelText("Rechercher une épreuve")).toHaveFocus();
    await userEvent.type(screen.getByLabelText("Rechercher une épreuve"), "Nantes");
    await userEvent.click(await screen.findByRole("button", { name: /Triathlon de Nantes/ }));
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));

    await waitFor(() => expect(createSeasonGoal).toHaveBeenCalled());
    const body = createSeasonGoal.mock.calls[0][0];
    expect(body).toMatchObject({ course_id: 7 });
    expect(body).not.toHaveProperty("race_name");
    expect(body).not.toHaveProperty("race_date");
  });

  it("hides relay and unreliable courses and labels the format of each result", async () => {
    listCourses.mockResolvedValue([
      COURSE,
      { ...COURSE, id: 8, name: "Triathlon de Nantes relais", is_relay: true },
      { ...COURSE, id: 9, name: "Triathlon de Nantes douteux", is_reliable: false },
      { ...COURSE, id: 10, name: "Triathlon de Nantes S", event_type: "triathlon-s", is_reliable: true },
    ]);
    afficher();

    await userEvent.click(await screen.findByRole("button", { name: "Ajouter un objectif" }));
    await userEvent.click(screen.getByRole("radio", { name: "Une épreuve cible" }));
    await userEvent.type(screen.getByLabelText("Rechercher une épreuve"), "Nantes");

    await screen.findByRole("button", { name: new RegExp(`Triathlon de Nantes.*${eventTypeLabel("triathlon-m")}`) });
    expect(screen.getByRole("button", { name: new RegExp(`Triathlon de Nantes S.*${eventTypeLabel("triathlon-s")}`) })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /relais/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /douteux/ })).not.toBeInTheDocument();
  });

  it("locks the discipline select once a known course is chosen", async () => {
    listCourses.mockResolvedValue([COURSE]);
    afficher();

    await userEvent.click(await screen.findByRole("button", { name: "Ajouter un objectif" }));
    await userEvent.click(screen.getByRole("radio", { name: "Une épreuve cible" }));
    expect(screen.getByLabelText("Discipline")).toBeEnabled();
    await userEvent.type(screen.getByLabelText("Rechercher une épreuve"), "Nantes");
    await userEvent.click(await screen.findByRole("button", { name: /Triathlon de Nantes/ }));
    expect(screen.getByLabelText("Discipline")).toBeDisabled();
  });
});

async function chercher(saisie: string) {
  await userEvent.click(await screen.findByRole("button", { name: "Ajouter un objectif" }));
  await userEvent.click(screen.getByRole("radio", { name: "Une épreuve cible" }));
  if (saisie) await userEvent.type(screen.getByLabelText("Rechercher une épreuve"), saisie);
}

const enregistrer = () => userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
const PANNE = "Le calendrier est indisponible : seules les épreuves importées sont proposées.";

describe("SeasonGoals, épreuve du calendrier (#2036)", () => {
  const OBJECTIF: SeasonGoal = {
    ...TEMPS, season: currentSeason(), kind: "race", event_type: "triathlon-s", target: 4500, outcome: "upcoming",
    calendar_race_id: "tri/nantes#s", race_name: "Triathlon de l’Erdre", race_date: AUJOURDHUI,
  };

  beforeEach(() => {
    listCourses.mockResolvedValue([]);
    createSeasonGoal.mockResolvedValue(TEMPS);
    updateSeasonGoal.mockResolvedValue(TEMPS);
  });

  it("loads the calendar only once a target race is being picked", async () => {
    afficher();

    await userEvent.click(await screen.findByRole("button", { name: "Ajouter un objectif" }));
    expect(screen.getByRole("radio", { name: "Un temps à battre" })).toBeChecked();
    expect(fetchCalendrier).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole("radio", { name: "Une épreuve cible" }));
    await waitFor(() => expect(fetchCalendrier).toHaveBeenCalledWith("/calendar/races"));
  });

  it("keeps a date updated from the calendar while the form was open (#2173)", async () => {
    calendrier(race({ date: "2027-01-10" }));
    getSeasonGoals.mockResolvedValue([OBJECTIF]);
    afficher();

    await userEvent.click(await screen.findByRole("button", { name: /^Modifier/ }));
    getSeasonGoals.mockResolvedValueOnce([OBJECTIF]).mockResolvedValue([{ ...OBJECTIF, race_date: "2027-01-10" }]);
    await userEvent.click(await screen.findByRole("button", { name: /^Mettre à jour la date/ }));
    await waitFor(() => expect(screen.queryByRole("button", { name: /^Mettre à jour la date/ })).toBeNull());
    await enregistrer();

    expect(updateSeasonGoal).toHaveBeenCalledTimes(2);
    expect(updateSeasonGoal.mock.calls[1][1]).toMatchObject({ race_date: "2027-01-10" });
  });

  it("creates a goal on a calendar race, id untouched", async () => {
    calendrier(race());
    afficher();

    await chercher("erdre");
    await userEvent.click(await screen.findByRole("button", { name: /Erdre/ }));
    expect(screen.getByText(`Triathlon de l’Erdre, ${formatDate(AUJOURDHUI)}`)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Changer d'épreuve" })).toHaveFocus();
    await enregistrer();

    await waitFor(() =>
      expect(createSeasonGoal).toHaveBeenCalledWith({
        kind: "race", event_type: "triathlon-s", target: null, major: false, public: false, shared_with_club: false,
        race_name: "Triathlon de l’Erdre", race_date: AUJOURDHUI, calendar_race_id: "tri/nantes#s",
      }),
    );
  });

  it("lists upcoming and imported races together, each with its date", async () => {
    calendrier(race({ name: "Triathlon de Nantes Erdre" }));
    listCourses.mockResolvedValue([COURSE]);
    afficher();

    await chercher("Nantes");

    expect(await screen.findByRole("button", { name: `Triathlon de Nantes Erdre, ${formatDate(AUJOURDHUI)} (à venir, S Open)` })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: `Triathlon de Nantes, ${formatDate(COURSE.event_date)} (importée, Triathlon M)` })).toBeInTheDocument();
    expect(screen.getByText("2 épreuves trouvées")).toBeInTheDocument();
  });

  it("prefills the discipline only when the race names one, and leaves it editable", async () => {
    calendrier(race(), race({ id: "b", name: "Triathlon de la Loire", formats: "S, M" }));
    afficher();

    await chercher("erdre");
    await userEvent.click(await screen.findByRole("button", { name: /Erdre/ }));
    expect(screen.getByLabelText("Discipline")).toHaveValue("triathlon-s");
    expect(screen.getByLabelText("Discipline")).toBeEnabled();

    await userEvent.click(screen.getByRole("button", { name: "Changer d'épreuve" }));
    await userEvent.clear(screen.getByLabelText("Rechercher une épreuve"));
    await userEvent.type(screen.getByLabelText("Rechercher une épreuve"), "loire");
    await userEvent.click(await screen.findByRole("button", { name: /Loire/ }));
    expect(screen.getByLabelText("Discipline")).toHaveValue("");
    expect(screen.getByLabelText("Discipline")).toBeEnabled();
  });

  it("keeps the calendar race when only the target time is edited", async () => {
    getSeasonGoals.mockResolvedValue([OBJECTIF]);
    afficher();

    await userEvent.click(await screen.findByRole("button", { name: /Modifier/ }));
    expect(screen.queryByLabelText("Nom de l'épreuve")).toBeNull();
    const cible = screen.getByLabelText("Temps visé (facultatif)");
    expect(cible).toHaveValue("1:15:00");
    await userEvent.clear(cible);
    await userEvent.type(cible, "1:10:00");
    await enregistrer();

    await waitFor(() =>
      expect(updateSeasonGoal).toHaveBeenCalledWith(1, {
        kind: "race", event_type: "triathlon-s", target: 4200, major: false, public: false, shared_with_club: false,
        race_name: "Triathlon de l’Erdre", race_date: AUJOURDHUI, calendar_race_id: "tri/nantes#s",
      }),
    );
  });

  it.each(["importée", "libre"])("drops the calendar id once the race becomes %s", async (mode) => {
    getSeasonGoals.mockResolvedValue([OBJECTIF]);
    listCourses.mockResolvedValue([COURSE]);
    afficher();

    await userEvent.click(await screen.findByRole("button", { name: /Modifier/ }));
    await userEvent.click(screen.getByRole("button", { name: "Changer d'épreuve" }));
    if (mode === "importée") {
      await userEvent.type(screen.getByLabelText("Rechercher une épreuve"), "Nantes");
      await userEvent.click(await screen.findByRole("button", { name: /importée/ }));
    } else {
      expect(screen.getByLabelText("Discipline")).toHaveValue("");
      await userEvent.click(screen.getByRole("button", { name: "Saisir l'épreuve à la main" }));
      await userEvent.selectOptions(screen.getByLabelText("Discipline"), "triathlon-m");
    }
    await enregistrer();

    await waitFor(() => expect(updateSeasonGoal).toHaveBeenCalled());
    expect(updateSeasonGoal.mock.calls[0][1]).not.toHaveProperty("calendar_race_id");
  });

  it("says the calendar is down and keeps imported search and free entry", async () => {
    fetchCalendrier.mockResolvedValue(new Response(null, { status: 503 }));
    listCourses.mockResolvedValue([COURSE]);
    afficher();

    await chercher("Nantes");

    expect(await screen.findByText(PANNE)).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: /Triathlon de Nantes/ })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Saisir l'épreuve à la main" }));
    expect(screen.getByLabelText("Nom de l'épreuve")).toBeInTheDocument();
  });

  it("does not hold the imported results back while the calendar loads", async () => {
    fetchCalendrier.mockReturnValue(new Promise(() => {}));
    listCourses.mockResolvedValue([COURSE]);
    afficher();

    await chercher("Nantes");

    expect(await screen.findByRole("button", { name: /Triathlon de Nantes/ })).toBeInTheDocument();
    expect(screen.getByText("1 épreuve trouvée")).toBeInTheDocument();
  });

  it("keeps the calendar race offered when the imported search fails", async () => {
    calendrier(race());
    listCourses.mockRejectedValue(new Error("Recherche indisponible"));
    afficher();

    await chercher("erdre");

    expect(await screen.findByRole("button", { name: /Erdre/ })).toBeInTheDocument();
    expect(await screen.findByRole("alert")).toHaveTextContent("Recherche indisponible");
    expect(screen.queryByText("Aucune épreuve de la saison ne correspond.")).toBeNull();
  });

  it("says when neither source matches", async () => {
    calendrier(race());
    afficher();

    await chercher("zzz");

    expect(await screen.findByText("Aucune épreuve de la saison ne correspond.")).toBeInTheDocument();
  });

  it("shows eight calendar races and asks for a narrower name", async () => {
    calendrier(...Array.from({ length: 9 }, (_, i) => race({ id: `r${i}`, name: `Triathlon ${i}` })));
    afficher();

    await chercher("Triathlon");

    expect(await screen.findByText("8 épreuves trouvées. Précisez le nom pour voir les autres.")).toHaveAttribute("aria-live", "polite");
    expect(screen.getAllByRole("button", { name: /à venir/ })).toHaveLength(8);
  });

  it("links an empty current season to the calendar, not a past one", async () => {
    getSeasonGoals.mockResolvedValue([]);
    const { unmount } = afficher();
    expect(await screen.findByRole("link", { name: "Voir les épreuves à venir" })).toHaveAttribute("href", "/calendrier");
    unmount();

    afficher([currentSeason() - 1]);
    await screen.findByText(/Aucun objectif sur cette saison/);
    expect(screen.queryByRole("link", { name: "Voir les épreuves à venir" })).toBeNull();
  });
});

describe("SeasonGoals opened from a calendar race (#2174)", () => {
  const VISEE = "tri/nantes#s";
  const NON_REPRISE = "Cette épreuve n'a pas pu être reprise du calendrier. Cherchez-la ou saisissez-la à la main.";

  function arriver(id = VISEE, client = nouveauClient()) {
    searchParams = new URLSearchParams({ onglet: "objectifs", epreuve: id });
    return afficher(undefined, client);
  }

  it("opens the form on that race, takes the id out of the address and saves nothing by itself", async () => {
    calendrier(race({ formats: "S" }));
    createSeasonGoal.mockResolvedValue(NOMBRE);
    arriver();

    expect(await screen.findByText(`Triathlon de l’Erdre, ${formatDate(AUJOURDHUI)}`)).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Une épreuve cible" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "Une épreuve cible" })).toHaveFocus();
    expect(screen.getByLabelText("Discipline")).toHaveValue("triathlon-s");
    await waitFor(() => expect(window.history.replaceState).toHaveBeenCalledWith(null, "", "/mon-espace?onglet=objectifs"));
    expect(createSeasonGoal).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
    await waitFor(() =>
      expect(createSeasonGoal).toHaveBeenCalledWith({
        kind: "race", event_type: "triathlon-s", target: null, major: false, public: false, shared_with_club: false,
        calendar_race_id: VISEE, race_name: "Triathlon de l’Erdre", race_date: AUJOURDHUI,
      }),
    );
  });

  it.each([
    ["on a first visit", false],
    ["when the cached goals predate it", true],
  ])("shows the goal that already targets the race instead of a second form, %s", async (_case, stale) => {
    calendrier(race());
    getSeasonGoals.mockResolvedValue([
      NOMBRE,
      { ...NOMBRE, id: 3, kind: "race", target: null, count: null, reached: false, outcome: "upcoming",
        race_name: "Triathlon de l’Erdre", race_date: AUJOURDHUI, calendar_race_id: VISEE },
    ]);
    const client = nouveauClient();
    if (stale) {
      client.setQueryData(queryKeys.calendarRaces(), [race()]);
      client.setQueryData(queryKeys.seasonGoals(currentSeason()), [NOMBRE], { updatedAt: Date.now() - 120_000 });
    }
    arriver(VISEE, client);

    expect(await screen.findByText("Cette épreuve est déjà dans vos objectifs.", { ignore: "[role=status]" })).toBeVisible();
    expect(screen.getByText(`Triathlon de l’Erdre, ${formatDate(AUJOURDHUI)}`).closest("li")).toHaveFocus();
    expect(screen.queryByRole("button", { name: "Enregistrer" })).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: /^Supprimer l'objectif « Triathlon/ }));
    expect(screen.queryByText("Cette épreuve est déjà dans vos objectifs.")).toBeNull();
  });

  const saisi = (extra: Partial<SeasonGoal>): SeasonGoal => ({
    ...NOMBRE, id: 3, kind: "race", target: null, count: null, reached: false, outcome: "upcoming",
    race_name: "triathlon de l'Erdre ", race_date: AUJOURDHUI, calendar_race_id: null, ...extra,
  });

  it("recognizes a goal typed by hand on the same race, whatever the case, accents and apostrophe (#2203)", async () => {
    calendrier(race({ name: "Triathlon dé l’Erdre" }));
    getSeasonGoals.mockResolvedValue([saisi({})]);
    arriver();

    expect(await screen.findByText("Cette épreuve est déjà dans vos objectifs.", { ignore: "[role=status]" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Enregistrer" })).toBeNull();
  });

  it.each([
    ["another name on the same day", { race_name: "Triathlon de Nantes" }],
    ["the same name on another day", { race_date: "2027-06-14" }],
    ["another calendar race of the same name and day", { calendar_race_id: "autre" }],
  ])("still opens the form next to a goal on %s (#2203)", async (_case, extra) => {
    calendrier(race());
    getSeasonGoals.mockResolvedValue([saisi(extra)]);
    arriver();

    expect(await screen.findByRole("button", { name: "Enregistrer" })).toBeInTheDocument();
  });

  it.each([
    ["an unknown id", () => calendrier(race({ id: "autre" }))],
    ["a cancelled race", () => calendrier(race({ status: "annule" }))],
    ["a calendar out of order", () => fetchCalendrier.mockImplementation(async () => new Response(null, { status: 503 }))],
  ])("opens an empty race form with a message on %s", async (_case, prepare) => {
    prepare();
    arriver();

    expect(await screen.findByText(NON_REPRISE, { ignore: "[role=status]" })).toBeVisible();
    expect(screen.getByRole("status")).toHaveTextContent(NON_REPRISE);
    expect(screen.getByRole("radio", { name: "Une épreuve cible" })).toBeChecked();
    expect(screen.getByLabelText("Rechercher une épreuve")).toHaveValue("");
    await waitFor(() => expect(searchParams.has("epreuve")).toBe(false));
  });

  it("does not replace a form the member opened while the calendar was being read", async () => {
    let answer: (r: Response) => void = () => {};
    fetchCalendrier.mockImplementation(() => new Promise<Response>((resolve) => { answer = resolve; }));
    arriver();

    expect(await screen.findByText("Lecture du calendrier…")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Modifier l'objectif « 6 épreuves »" }));
    answer(Response.json([race()]));

    await waitFor(() => expect(searchParams.has("epreuve")).toBe(false));
    expect(screen.getByLabelText("Nombre d'épreuves visé")).toHaveValue("6");
  });

  it("shows the registrations of an upcoming goal taken from the calendar (#2173)", async () => {
    calendrier(race({ status: "ouvert", registrationUrl: "https://example.org/inscription" }));
    getSeasonGoals.mockResolvedValue([{
      ...TEMPS, kind: "race", season: 2026, target: null, best_time: null, outcome: "upcoming",
      calendar_race_id: "tri/nantes#s", race_name: "Triathlon de l’Erdre", race_date: AUJOURDHUI,
    }]);
    afficher();

    const row = (await screen.findByText("Inscriptions ouvertes")).closest("li") as HTMLElement;
    expect(within(row).getByRole("link", { name: /S'inscrire/ })).toHaveAttribute("href", "https://example.org/inscription");
  });

  it("never reads the calendar without a race in the address", async () => {
    afficher();
    await screen.findByText("6 épreuves");
    expect(fetchCalendrier).not.toHaveBeenCalled();
  });
});

describe("SeasonGoals, showing a target race to the club (#1955)", () => {
  const CIBLE_CLUB: SeasonGoal = {
    ...NOMBRE, id: 9, season: currentSeason(), kind: "race", target: null, count: null, reached: false,
    race_name: "Tri de Nantes", race_date: AUJOURDHUI, outcome: "upcoming", shared_with_club: false,
  };
  const CASE = "Montrer au club que je prépare cette épreuve";

  beforeEach(() => {
    getSession.mockResolvedValue(session(LEA));
    getSeasonGoals.mockResolvedValue([CIBLE_CLUB]);
    updateSeasonGoal.mockResolvedValue(CIBLE_CLUB);
  });

  it("is off by default, distinct from the public page, and says who is left out", async () => {
    afficher();
    await userEvent.click(await screen.findByRole("button", { name: /^Modifier l'objectif/ }));

    const box = screen.getByRole("checkbox", { name: CASE });
    expect(box).not.toBeChecked();
    expect(box).toHaveAccessibleDescription(/Réservé aux\s+majeurs/);
    await userEvent.click(box);
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));

    await waitFor(() =>
      expect(updateSeasonGoal).toHaveBeenCalledWith(9, expect.objectContaining({ shared_with_club: true, public: false })),
    );
  });

  it("is only offered for a target race", async () => {
    afficher();
    await userEvent.click(await screen.findByRole("button", { name: /^Modifier l'objectif/ }));
    await userEvent.click(screen.getByRole("radio", { name: "Nombre d'épreuves" }));

    expect(screen.queryByRole("checkbox", { name: CASE })).toBeNull();
  });
});
