import { StrictMode } from "react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, act } from "@testing-library/react";
import { ApiError } from "@/lib/api/client";
import userEvent from "@testing-library/user-event";
import {
  readAthlete,
  writeAthlete,
  clearAthlete,
  nomComplet,
  useSelectedAthlete,
  AthletePicker,
} from "./AthletePicker";

const searchAthletes = vi.fn();
const listSeasons = vi.fn().mockResolvedValue([]);
vi.mock("@/lib/api/client", async (importOriginal) => ({
  ApiError: (await importOriginal<typeof import("@/lib/api/client")>()).ApiError,
  apiClient: { searchAthletes: (q: string, limit?: number) => searchAthletes(q, limit), listSeasons: () => listSeasons() },
}));

const ATHLETE = { id: 7, prenom: "Marie", nom: "Gaudin" };

beforeEach(() => {
  // Node 20 (la CI) fournit `window.localStorage` à jsdom, Node 26 non — même
  // stock déterministe que `AppNav.test.tsx`.
  const stock = new Map<string, string>();
  Object.defineProperty(window, "localStorage", {
    configurable: true,
    value: {
      getItem: (cle: string) => stock.get(cle) ?? null,
      setItem: (cle: string, valeur: string) => void stock.set(cle, valeur),
      removeItem: (cle: string) => void stock.delete(cle),
      clear: () => stock.clear(),
    },
  });
});

describe("microcopie — un seul nom pour l'objet (#502)", () => {
  it("nomme la modale « Mon athlète »", () => {
    render(<AthletePicker mode="select" onClose={() => {}} onPick={() => {}} />);
    expect(screen.getByText("Mon athlète")).toBeInTheDocument();
    expect(screen.queryByText("Accès athlète")).not.toBeInTheDocument();
  });

  // Le pied rassurait sur une inquiétude que personne n'a exprimée ; il énonce
  // désormais ce que le choix rapporte (audit § 10, gradient de but).
  //
  // #502, revue UI/UX item 9 : la promesse a divergé de ce qui arrive
  // réellement — « vos résultats » ici, « voir sa saison » sous le bouton du
  // rail, et le bloc livré s'appelle « Ma saison » et montre deux compteurs,
  // pas des résultats. Les trois s'alignent désormais sur le nom du bloc.
  it("énonce la promesse au moment du choix", () => {
    render(<AthletePicker mode="select" onClose={() => {}} onPick={() => {}} />);
    expect(
      screen.getByText("Vous pourrez ensuite faire le lien avec « C'est moi »."),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Pas de blocage d'accès/)).not.toBeInTheDocument();
    expect(
      screen.queryByText("Votre tableau de bord affichera vos résultats en premier."),
    ).not.toBeInTheDocument();
  });
});

describe("clearAthlete", () => {
  it("supprime la sélection retenue", () => {
    writeAthlete(ATHLETE);
    expect(readAthlete()).toEqual(ATHLETE);

    clearAthlete();
    expect(readAthlete()).toBeNull();
  });
});

describe("AthletePicker — aucune correspondance (ETAT-3)", () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    searchAthletes.mockResolvedValue([]);
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("propose d'effacer la recherche quand rien ne correspond", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(<AthletePicker mode="select" onClose={vi.fn()} onPick={vi.fn()} />);

    await user.type(screen.getByPlaceholderText("Rechercher un nom…"), "zzz");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });

    // The status region (#996) repeats the title for screen readers.
    expect(
      await screen.findByText("Aucun athlète trouvé", { ignore: "script, style, [role=status]" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Effacer la recherche" })).toHaveClass("tcn-cible-tactile");
    await user.click(screen.getByRole("button", { name: "Effacer la recherche" }));
    expect(screen.getByPlaceholderText("Rechercher un nom…")).toHaveValue("");
  });

  it.each([
    ["select", true],
    ["search", false],
  ] as const)("en mode %s, dit d'où vient la fiche : %s", async (mode, attendu) => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const onClose = vi.fn();
    render(<AthletePicker mode={mode} onClose={onClose} onPick={vi.fn()} />);
    await user.type(screen.getByRole("combobox"), "zzz");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });

    const lien = screen.queryByRole("link", { name: /Ajouter une épreuve/ });
    expect(!!screen.queryByText("Votre fiche apparaîtra avec votre premier résultat publié.")).toBe(attendu);
    expect(!!lien).toBe(attendu);
    if (lien) {
      expect(lien).toHaveAttribute("href", "/ajouter");
      lien.addEventListener("click", (e) => e.preventDefault());
      await user.click(lien);
      expect(onClose).toHaveBeenCalled();
    }
  });
});

describe("AthletePicker: search error state (#953)", () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  afterEach(() => {
    vi.useRealTimers();
    searchAthletes.mockReset();
  });

  async function search(text: string) {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(<AthletePicker mode="select" onClose={vi.fn()} onPick={vi.fn()} />);
    await user.type(screen.getByPlaceholderText("Rechercher un nom…"), text);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });
    return user;
  }

  const hors = { ignore: "script, style, [role=status]" };

  it("does not claim no athlete matched when the site access is missing (401)", async () => {
    searchAthletes.mockRejectedValue(new ApiError(401, "unauthorized"));
    await search("ma");

    expect(await screen.findByText("Accès au site requis", hors)).toBeInTheDocument();
    expect(screen.queryByText("Aucun athlète trouvé", hors)).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Saisir le code d'accès" })).toHaveAttribute(
      "href",
      "/acces",
    );
  });

  it("names the site access with the words of the access gate (#953)", async () => {
    searchAthletes.mockRejectedValue(new ApiError(401, "unauthorized"));
    await search("ma");

    expect(await screen.findByText(/Saisissez le code d'accès du club/, hors)).toBeInTheDocument();
    expect(screen.queryByText(/mot de passe/, hors)).not.toBeInTheDocument();
  });

  it("does not claim no athlete matched when the API fails (500)", async () => {
    searchAthletes.mockRejectedValue(new ApiError(500, "boom"));
    await search("ma");

    expect(await screen.findByText("Recherche indisponible", hors)).toBeInTheDocument();
    expect(screen.queryByText("Aucun athlète trouvé", hors)).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Recherche indisponible");
  });

  it("tells how long to wait on a rate limit (429)", async () => {
    searchAthletes.mockRejectedValue(new ApiError(429, "slow down", 180));
    await search("ma");

    expect(await screen.findByText("Trop de recherches d'affilée", hors)).toBeInTheDocument();
    expect(screen.getByText("Réessayez dans 3 minutes.")).toBeInTheDocument();
  });

  it("gives the access link the orange focus ring and a tactile target (#953)", async () => {
    searchAthletes.mockRejectedValue(new ApiError(401, "unauthorized"));
    await search("ma");

    expect(await screen.findByRole("link", { name: "Saisir le code d'accès" })).toHaveClass(
      "tcn-lien-action",
      "tcn-lien-action--tactile",
    );
  });

  it("styles the retry button as an action link (#953)", async () => {
    searchAthletes.mockRejectedValue(new ApiError(500, "boom"));
    await search("ma");

    expect(await screen.findByRole("button", { name: "Réessayer" })).toHaveClass(
      "tcn-lien-action",
      "tcn-lien-action--tactile",
    );
  });

  it("does not offer a retry next to the access code on a 401, nothing changed (#953)", async () => {
    searchAthletes.mockRejectedValue(new ApiError(401, "unauthorized"));
    await search("ma");

    await screen.findByRole("link", { name: "Saisir le code d'accès" });
    expect(screen.queryByRole("button", { name: "Réessayer" })).not.toBeInTheDocument();
  });

  it("keeps the retry inert until the rate limit wait has elapsed (429, #953)", async () => {
    searchAthletes.mockRejectedValue(new ApiError(429, "slow down", 180));
    const user = await search("ma");

    const reessayer = await screen.findByRole("button", { name: "Réessayer" });
    expect(reessayer).toHaveAttribute("aria-disabled", "true");
    const appels = searchAthletes.mock.calls.length;
    await user.click(reessayer);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });
    expect(searchAthletes).toHaveBeenCalledTimes(appels);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(180_000);
    });
    expect(reessayer).not.toHaveAttribute("aria-disabled");
    await user.click(reessayer);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });
    expect(searchAthletes).toHaveBeenCalledTimes(appels + 1);
  });

  it("retries the same query and shows the results once the API answers", async () => {
    searchAthletes
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValueOnce([
        { id: 1, prenom: "Marie", nom: "Gaudin", club: "TCN", participation_count: 3 },
      ]);
    const user = await search("ma");

    await user.click(await screen.findByRole("button", { name: "Réessayer" }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });

    expect(await screen.findByRole("option", { name: /Marie Gaudin/ })).toBeInTheDocument();
    expect(searchAthletes).toHaveBeenLastCalledWith("ma", 13);
    expect(screen.queryByText("Recherche indisponible", hors)).not.toBeInTheDocument();
  });
});

describe("AthletePicker — classement par pertinence, servi par l'API (NAV-8, #484)", () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("affiche les résultats dans l'ordre rendu par l'API, sans les retrier par volume", async () => {
    searchAthletes.mockResolvedValue([
      { id: 1, nom: "HERRMANN", prenom: "Mathieu", gender: "", club: "TCN", participation_count: 3 },
      { id: 2, nom: "HERRY", prenom: "Yves", gender: "", club: "TCN", participation_count: 5 },
    ]);
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(<AthletePicker mode="select" onClose={vi.fn()} onPick={vi.fn()} />);

    await user.type(screen.getByPlaceholderText("Rechercher un nom…"), "herr");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });

    const noms = (await screen.findAllByText(/Mathieu HERRMANN|Yves HERRY/)).map(
      (el) => el.textContent,
    );
    expect(noms).toEqual(["Mathieu HERRMANN", "Yves HERRY"]);
    expect(searchAthletes).toHaveBeenCalledWith("herr", 13);
  });

  it("affiche le nombre de participations rendu par l'API", async () => {
    searchAthletes.mockResolvedValue([
      { id: 1, nom: "GAUDIN", prenom: "Marie", gender: "", club: "TCN", participation_count: 3 },
    ]);
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(<AthletePicker mode="select" onClose={vi.fn()} onPick={vi.fn()} />);

    await user.type(screen.getByPlaceholderText("Rechercher un nom…"), "gaudin");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });

    expect(await screen.findByText(/3 épreuves/)).toBeInTheDocument();
  });
});

describe("AthletePicker — ARIA combobox and listbox (#996)", () => {
  const DEUX = [
    { id: 1, nom: "HERRMANN", prenom: "Mathieu", gender: "", club: "TCN", participation_count: 3 },
    { id: 2, nom: "HERRY", prenom: "Yves", gender: "", club: "TCN", participation_count: 5 },
  ];

  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  async function chercher(terme: string, onPick = vi.fn()) {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(<AthletePicker mode="select" onClose={vi.fn()} onPick={onPick} />);
    await user.type(screen.getByRole("combobox"), terme);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });
    return user;
  }

  it("exposes the field as a combobox that controls the results listbox", async () => {
    searchAthletes.mockResolvedValue(DEUX);
    await chercher("herr");

    const champ = screen.getByRole("combobox");
    const liste = await screen.findByRole("listbox", { name: "Athlètes trouvés" });
    expect(champ).toHaveAttribute("aria-autocomplete", "list");
    expect(champ).toHaveAttribute("aria-expanded", "true");
    expect(champ).toHaveAttribute("aria-controls", liste.id);
    expect(screen.getAllByRole("option")).toHaveLength(2);
    expect(champ).not.toHaveAttribute("aria-activedescendant");
  });

  it("is collapsed while there is nothing to list", () => {
    render(<AthletePicker mode="select" onClose={vi.fn()} onPick={vi.fn()} />);

    expect(screen.getByRole("combobox")).toHaveAttribute("aria-expanded", "false");
  });

  it("moves the active option with the arrow keys, bounded at both ends", async () => {
    searchAthletes.mockResolvedValue(DEUX);
    const user = await chercher("herr");
    await screen.findByRole("listbox");
    const champ = screen.getByRole("combobox");
    const [premier, second] = screen.getAllByRole("option");

    await user.keyboard("{ArrowDown}");
    expect(champ).toHaveFocus();
    expect(champ).toHaveAttribute("aria-activedescendant", premier.id);
    expect(premier).toHaveAttribute("aria-selected", "true");
    expect(second).toHaveAttribute("aria-selected", "false");

    await user.keyboard("{ArrowDown}{ArrowDown}");
    expect(champ).toHaveAttribute("aria-activedescendant", second.id);

    await user.keyboard("{ArrowUp}{ArrowUp}");
    expect(champ).toHaveAttribute("aria-activedescendant", premier.id);
  });

  it("picks the active option on Enter", async () => {
    searchAthletes.mockResolvedValue(DEUX);
    const onPick = vi.fn();
    const user = await chercher("herr", onPick);
    await screen.findByRole("listbox");

    await user.keyboard("{ArrowDown}{ArrowDown}{Enter}");

    expect(onPick).toHaveBeenCalledWith({ id: 2, prenom: "Yves", nom: "HERRY" });
  });

  it("picks the only result on Enter, without an arrow key", async () => {
    searchAthletes.mockResolvedValue([DEUX[1]]);
    const onPick = vi.fn();
    const user = await chercher("herry", onPick);
    await screen.findByRole("listbox");

    await user.keyboard("{Enter}");

    expect(onPick).toHaveBeenCalledExactlyOnceWith({ id: 2, prenom: "Yves", nom: "HERRY" });
  });

  it("makes a single result active as soon as it shows", async () => {
    searchAthletes.mockResolvedValue([DEUX[1]]);
    const user = await chercher("herry");
    const option = await screen.findByRole("option");
    const champ = screen.getByRole("combobox");

    expect(option).toHaveAttribute("aria-selected", "true");
    expect(champ).toHaveAttribute("aria-activedescendant", option.id);

    // Stale while the next query loads: Enter would not pick it, so it is not shown active.
    await user.keyboard("z");
    expect(option).toHaveAttribute("aria-selected", "false");
    expect(champ).not.toHaveAttribute("aria-activedescendant");
  });

  it("leaves a single result inactive when a screen matches too", async () => {
    searchAthletes.mockResolvedValue([DEUX[1]]);
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(<AthletePicker mode="search" onClose={vi.fn()} onPick={vi.fn()} screens={[{ label: "Résultats", href: "/resultats", context: "Club" }]} />);
    await user.type(screen.getByRole("combobox"), "resu");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });

    expect(await screen.findByRole("option")).toHaveAttribute("aria-selected", "false");
    expect(screen.getByRole("combobox")).not.toHaveAttribute("aria-activedescendant");
  });

  it("ignores Enter while several results are listed or a new search is loading", async () => {
    searchAthletes.mockResolvedValue(DEUX);
    const onPick = vi.fn();
    const user = await chercher("herr", onPick);
    await screen.findByRole("listbox");
    await user.keyboard("{Enter}");
    expect(onPick).not.toHaveBeenCalled();

    searchAthletes.mockResolvedValue([DEUX[1]]);
    await user.keyboard("y");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });
    expect(screen.getAllByRole("option")).toHaveLength(1);
    // The row on screen still answers the previous query.
    await user.keyboard("z{Enter}");
    expect(onPick).not.toHaveBeenCalled();
  });

  it("announces each search state in a status region", async () => {
    searchAthletes.mockResolvedValue(DEUX);
    render(<AthletePicker mode="select" onClose={vi.fn()} onPick={vi.fn()} />);
    expect(screen.getByRole("status")).toHaveTextContent("Saisissez au moins 2 lettres");

    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.type(screen.getByRole("combobox"), "herr");
    expect(screen.getByRole("status")).toHaveTextContent("Recherche…");

    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });
    expect(screen.getByRole("status")).toHaveTextContent("2 athlètes trouvés");
  });

  it("announces a single result and an empty search", async () => {
    searchAthletes.mockResolvedValueOnce([DEUX[0]]).mockResolvedValueOnce([]);
    const user = await chercher("herrm");
    expect(screen.getByRole("status")).toHaveTextContent("1 athlète trouvé");

    await user.type(screen.getByRole("combobox"), "zz");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });
    expect(screen.getByRole("status")).toHaveTextContent("Aucun athlète trouvé");
  });

  it("announces more than 12 results instead of the truncated count", async () => {
    searchAthletes.mockResolvedValue(
      Array.from({ length: 13 }, (_, i) => ({ ...DEUX[0], id: i + 1 })),
    );
    await chercher("herr");
    expect(screen.getAllByRole("option")).toHaveLength(12);
    expect(screen.getByRole("status")).toHaveTextContent(
      "Plus de 12 athlètes trouvés, précisez la recherche",
    );
    expect(
      screen.getByText("Plus de 12 athlètes trouvés, précisez la recherche", {
        ignore: "[role=status], [role=status] *",
      }),
    ).toBeVisible();
  });

  it("outlines the active option so keyboard users can see it", async () => {
    searchAthletes.mockResolvedValue(DEUX);
    const user = await chercher("herr");
    await user.keyboard("{ArrowDown}");
    const [premier, second] = screen.getAllByRole("option");
    expect(premier.style.outline).toBe("2px solid var(--tcn-orange)");
    expect(second.style.outline).toBe("");
  });

  it("names each option with club and event count so homonyms differ (#998)", async () => {
    searchAthletes.mockResolvedValue([
      { id: 1, nom: "Dupont", prenom: "Jean", gender: "", club: "TCN", participation_count: 3 },
      { id: 2, nom: "Dupont", prenom: "Jean", gender: "", club: null, participation_count: 1 },
    ]);
    await chercher("dupont");

    expect(
      await screen.findByRole("option", { name: "Choisir Jean Dupont, TCN, 3 épreuves" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("option", { name: "Choisir Jean Dupont, Sans club, 1 épreuve" }),
    ).toBeInTheDocument();
  });

  it("names each option after navigation in search mode, where a pick chooses nothing (#952)", async () => {
    searchAthletes.mockResolvedValue([
      { id: 1, nom: "Dupont", prenom: "Jean", gender: "", club: "TCN", participation_count: 3 },
    ]);
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(<AthletePicker mode="search" onClose={vi.fn()} onPick={vi.fn()} />);
    await user.type(screen.getByRole("combobox"), "dupont");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });

    expect(
      await screen.findByRole("option", { name: "Ouvrir la fiche de Jean Dupont, TCN, 3 épreuves" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /^Choisir/ })).not.toBeInTheDocument();
  });

  it("renders no listbox and no aria-controls without results", () => {
    render(<AthletePicker mode="select" onClose={vi.fn()} onPick={vi.fn()} />);
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(screen.getByRole("combobox")).not.toHaveAttribute("aria-controls");
  });
});

describe("événement de synchronisation tcn-athlete-changed", () => {
  it("est émis par writeAthlete", () => {
    const ecouteur = vi.fn();
    window.addEventListener("tcn-athlete-changed", ecouteur);
    writeAthlete(ATHLETE);
    expect(ecouteur).toHaveBeenCalledTimes(1);
  });

  it("est émis par clearAthlete", () => {
    const ecouteur = vi.fn();
    window.addEventListener("tcn-athlete-changed", ecouteur);
    clearAthlete();
    expect(ecouteur).toHaveBeenCalledTimes(1);
  });
});

function SondeAthlete() {
  const athlete = useSelectedAthlete();
  return <div data-testid="sonde">{athlete ? nomComplet(athlete) : "aucun"}</div>;
}

describe("useSelectedAthlete", () => {
  it("rend null quand aucun athlète n'est retenu", () => {
    render(<SondeAthlete />);
    expect(screen.getByTestId("sonde")).toHaveTextContent("aucun");
  });

  it("rend l'athlète retenu sans boucler — le snapshot est mémorisé", () => {
    // Sans cache, `getSnapshot` rendrait un objet neuf à chaque rendu et React
    // lèverait « The result of getSnapshot should be cached to avoid an
    // infinite loop » : ce rendu, en StrictMode (deux passes), est la seule
    // façon d'établir la stabilité de la référence depuis l'extérieur.
    writeAthlete(ATHLETE);
    render(
      <StrictMode>
        <SondeAthlete />
      </StrictMode>,
    );
    expect(screen.getByTestId("sonde")).toHaveTextContent("Marie Gaudin");
  });

  it("se resynchronise quand le stock change, sans remontage", () => {
    render(<SondeAthlete />);
    expect(screen.getByTestId("sonde")).toHaveTextContent("aucun");

    act(() => writeAthlete(ATHLETE));
    expect(screen.getByTestId("sonde")).toHaveTextContent("Marie Gaudin");

    act(() => clearAthlete());
    expect(screen.getByTestId("sonde")).toHaveTextContent("aucun");
  });
});

describe("AthletePicker: screens in the ⌘K palette (#1246)", () => {
  const SCREENS = [
    { label: "Journal d'administration", href: "/admin/journal", context: "Administration · Conformité" },
    { label: "Licenciés du club", href: "/admin/membres", context: "Administration · Données" },
  ];

  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    searchAthletes.mockResolvedValue([]);
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  async function search(term: string) {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(<AthletePicker mode="search" onClose={vi.fn()} onPick={vi.fn()} screens={SCREENS} />);
    await user.type(screen.getByRole("combobox"), term);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });
    return user;
  }

  it("names the field and the hint after names and screens", () => {
    render(<AthletePicker mode="search" onClose={vi.fn()} onPick={vi.fn()} screens={SCREENS} />);
    expect(screen.getByRole("combobox", { name: "Rechercher un nom ou un écran" })).toBeInTheDocument();
    expect(screen.getByText("Saisissez au moins 2 lettres d'un nom, d'un écran ou d'une épreuve.")).toBeInTheDocument();
  });

  it("counts the screens in the status and shows no empty state when one matches", async () => {
    await search("journal");

    expect(screen.getByRole("status")).toHaveTextContent("1 écran, aucun athlète");
    expect(screen.getByRole("link", { name: /Journal d'administration/ })).toHaveAttribute("href", "/admin/journal");
    expect(screen.queryByText("Aucun athlète trouvé", { ignore: "[role=status]" })).not.toBeInTheDocument();
  });

  it("matches without accents and keeps the athlete wording when no screen matches", async () => {
    const user = await search("licencies");
    expect(screen.getByRole("status")).toHaveTextContent("1 écran, aucun athlète");

    await user.type(screen.getByRole("combobox"), "zz");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });
    expect(screen.getByRole("status")).toHaveTextContent("Aucun athlète trouvé");
  });
});

describe("AthletePicker — event search line (#2052)", () => {
  const NAME = "Chercher « Vannes » dans les épreuves";
  const LEA = { id: 1, nom: "VANNES", prenom: "Léa", gender: "", club: "TCN", participation_count: 3 };

  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    searchAthletes.mockResolvedValue([]);
    listSeasons.mockResolvedValue([{ start_year: 2026 }, { start_year: 2025 }]);
  });

  afterEach(() => {
    vi.useRealTimers();
    listSeasons.mockResolvedValue([]);
  });

  async function search(term: string, mode: "search" | "select" = "search") {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const onClose = vi.fn();
    const onPick = vi.fn();
    render(<AthletePicker mode={mode} onClose={onClose} onPick={onPick} />);
    await user.type(screen.getByRole("combobox"), term);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });
    return { user, onClose, onPick };
  }

  it("offers the line even without any athlete, across all seasons", async () => {
    await search("Vannes");

    expect(screen.getByRole("option", { name: NAME })).toHaveAttribute("href", "/resultats?event_name=Vannes&seasons=2026%2C2025");
    expect(screen.getByRole("button", { name: "Effacer la recherche" })).toBeInTheDocument();
  });

  it("offers nothing under two characters", async () => {
    await search("V");

    expect(screen.queryByRole("option")).not.toBeInTheDocument();
  });

  it("is reached with the arrows after the athletes and opens on Enter", async () => {
    searchAthletes.mockResolvedValue([LEA]);
    const { user, onClose, onPick } = await search("Vannes");
    const line = screen.getByRole("option", { name: NAME });
    // Navigation itself belongs to Next: only the activation is observed.
    line.addEventListener("click", (e) => e.preventDefault());

    // The only athlete is already active: one arrow reaches the line.
    await user.keyboard("{ArrowDown}");
    expect(screen.getByRole("combobox")).toHaveAttribute("aria-activedescendant", line.id);
    await user.keyboard("{Enter}");

    expect(onClose).toHaveBeenCalled();
    expect(onPick).not.toHaveBeenCalled();
  });

  it("says that the event search is offered, and what to type", async () => {
    await search("V");
    expect(screen.getByText("Saisissez au moins 2 lettres d'un nom ou d'une épreuve.")).toBeInTheDocument();

    await userEvent.setup({ advanceTimers: vi.advanceTimersByTime }).type(screen.getByRole("combobox"), "annes");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });
    expect(screen.getByText("Aucun athlète trouvé, recherche dans les épreuves proposée")).toBeInTheDocument();
  });

  it("leaves Enter inert when the athlete search failed, the line staying within reach", async () => {
    searchAthletes.mockRejectedValue(new Error("down"));
    const { user } = await search("Vannes");
    const line = screen.getByRole("option", { name: NAME });
    const champ = screen.getByRole("combobox");

    expect(champ).not.toHaveAttribute("aria-activedescendant");
    await user.keyboard("{ArrowDown}");
    expect(champ).toHaveAttribute("aria-activedescendant", line.id);
  });

  it("keeps Enter on the only athlete", async () => {
    searchAthletes.mockResolvedValue([LEA]);
    const { user, onPick } = await search("Vannes");

    await user.keyboard("{Enter}");

    expect(onPick).toHaveBeenCalledWith({ id: 1, prenom: "Léa", nom: "VANNES" });
  });

  it("is not offered when the palette designates one's own profile", async () => {
    await search("Vannes", "select");

    expect(screen.queryByText(NAME)).not.toBeInTheDocument();
  });
});

describe("AthletePicker: starting text (#2297)", () => {
  const ouvrir = (initialQuery?: string) =>
    render(<AthletePicker mode="select" initialQuery={initialQuery} onClose={() => {}} onPick={onPick} />);
  const onPick = vi.fn();

  beforeEach(() => {
    searchAthletes.mockReset();
    onPick.mockReset();
  });

  it("fills and selects the field, and searches without typing or choosing", async () => {
    searchAthletes.mockResolvedValue([{ ...ATHLETE, gender: "F", club: "TCN", participation_count: 2 }]);
    ouvrir("Marie Gaudin");

    const champ = screen.getByRole("combobox") as HTMLInputElement;
    expect(champ).toHaveValue("Marie Gaudin");
    expect(champ.selectionStart).toBe(0);
    expect(champ.selectionEnd).toBe("Marie Gaudin".length);
    expect(screen.queryByText("Aucune fiche à ce nom")).not.toBeInTheDocument();
    expect(await screen.findByRole("option")).toBeInTheDocument();
    expect(searchAthletes).toHaveBeenCalledWith("Marie Gaudin", 13);
    expect(onPick).not.toHaveBeenCalled();
  });

  it("suggests the last name alone when the starting text finds nothing", async () => {
    searchAthletes.mockResolvedValue([]);
    ouvrir("Marie Gaudin");

    expect(await screen.findByText("Aucune fiche à ce nom", { ignore: "[role=status]" })).toBeInTheDocument();
    expect(
      screen.getByText("Essayez votre nom de famille seul. Sans résultat publié, votre fiche n'existe pas encore."),
    ).toBeInTheDocument();

    expect(screen.getByRole("status")).toHaveTextContent("Aucune fiche à ce nom");

    // A typed text is no longer the starting one: back to the usual message.
    await userEvent.type(screen.getByRole("combobox"), "Gaudin", { initialSelectionStart: 0, initialSelectionEnd: 12 });
    expect(await screen.findByText("Votre fiche apparaîtra avec votre premier résultat publié.")).toBeInTheDocument();
    expect(screen.queryByText("Aucune fiche à ce nom")).not.toBeInTheDocument();
  });
});
