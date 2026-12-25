import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, fireEvent, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { buildResultsQuery, ResultsFilters } from "./ResultsFilters";
import { nomComplet, writeAthlete } from "@/components/layout/AthletePicker";
import { SeasonSelector } from "@/components/dashboard/SeasonSelector";
import { ScopeToggle } from "@/components/layout/ScopeToggle";

describe("buildResultsQuery", () => {
  it("ignore les champs vides", () => {
    expect(buildResultsQuery({ name: "marie", event_type: "" })).toBe("name=marie");
  });
  it("encode plusieurs filtres", () => {
    const qs = buildResultsQuery({ name: "x", event_type: "triathlon-m", club: "nantais" });
    expect(qs).toContain("name=x");
    expect(qs).toContain("event_type=triathlon-m");
    expect(qs).toContain("club=nantais");
  });
  it("renvoie une chaîne vide si tout est vide", () => {
    expect(buildResultsQuery({})).toBe("");
  });
});

async function openSheet() {
  await userEvent.click(screen.getByRole("button", { name: /^Filtres/ }));
  return screen.findByRole("dialog");
}

const push = vi.fn();
const replace = vi.fn();
let searchParams = new URLSearchParams();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace }),
  useSearchParams: () => searchParams,
  usePathname: () => "/resultats",
}));

describe("ResultsFilters: selected season (#1899)", () => {
  beforeEach(() => {
    push.mockReset();
    replace.mockReset();
    searchParams = new URLSearchParams("seasons=2024&event_type=triathlon-m");
  });

  it("keeps the season on a live search", async () => {
    render(<ResultsFilters />);
    await userEvent.type(screen.getByPlaceholderText("Rechercher un athlète"), "mar");
    await waitFor(() => {
      expect(replace).toHaveBeenLastCalledWith("/resultats?name=mar&event_type=triathlon-m&seasons=2024");
    });
  });

  it.each([
    ["Filtrer", "/resultats?event_type=triathlon-m&seasons=2024"],
    ["Réinitialiser ces filtres", "/resultats?seasons=2024"],
  ])("keeps the season on « %s » in the sheet", async (name, url) => {
    render(<ResultsFilters />);
    const sheet = await openSheet();
    await userEvent.click(within(sheet).getByRole("button", { name }));
    expect(push).toHaveBeenCalledExactlyOnceWith(url);
  });

  it("clears every filter but the season at once, from two filters on", async () => {
    const { unmount } = render(<ResultsFilters />);
    expect(screen.queryByRole("button", { name: "Réinitialiser" })).not.toBeInTheDocument();
    unmount();

    searchParams = new URLSearchParams("seasons=2024&name=marie&event_type=triathlon-m");
    render(<ResultsFilters />);
    await userEvent.click(screen.getByRole("button", { name: "Réinitialiser" }));
    expect(push).toHaveBeenCalledExactlyOnceWith("/resultats?seasons=2024");
    // Au-delà du délai de la recherche live, sur une navigation encore en cours.
    await new Promise((resolve) => setTimeout(resolve, 400));
    expect(replace).not.toHaveBeenCalled();
  });

  it("keeps the season when a chip is removed", async () => {
    render(<ResultsFilters />);
    await userEvent.click(screen.getByRole("button", { name: /^Retirer/ }));
    expect(push).toHaveBeenCalledExactlyOnceWith("/resultats?seasons=2024");
  });
});

describe("ResultsFilters — recherche live", () => {
  beforeEach(() => {
    push.mockReset();
    replace.mockReset();
    searchParams = new URLSearchParams();
  });

  it("filtre sur le nom d'athlète dès la frappe, sans clic ni Entrée", async () => {
    render(<ResultsFilters />);

    await userEvent.type(screen.getByPlaceholderText("Rechercher un athlète"), "mar");

    await waitFor(() => {
      expect(replace).toHaveBeenCalledWith(expect.stringContaining("name=mar"));
    });
  });

  it("filtre sur le nom d'épreuve dès la frappe, sans clic ni Entrée", async () => {
    render(<ResultsFilters />);
    await openSheet();

    await userEvent.type(screen.getByPlaceholderText("Rechercher une épreuve"), "nantes");

    await waitFor(() => {
      expect(replace).toHaveBeenCalledWith(expect.stringContaining("event_name=nantes"));
    });
  });

  it("n'empile pas d'entrée d'historique par groupe de frappe (utilise replace, pas push)", async () => {
    render(<ResultsFilters />);

    await userEvent.type(screen.getByPlaceholderText("Rechercher un athlète"), "mar");

    await waitFor(() => {
      expect(replace).toHaveBeenCalled();
    });
    expect(push).not.toHaveBeenCalled();
  });

  it("applies through push on Enter in the athlete field (explicit history entry)", async () => {
    searchParams = new URLSearchParams("event_type=triathlon-m&scope=club");
    render(<ResultsFilters />);

    await userEvent.type(screen.getByPlaceholderText("Rechercher un athlète"), "{Enter}");

    expect(push).toHaveBeenCalledWith("/resultats?event_type=triathlon-m&scope=club");
  });

  it("ne propage pas un filtre discipline/dates modifié mais pas encore appliqué (#387)", async () => {
    // Changer la date sans cliquer sur "Filtrer" ne doit pas être appliqué
    // par la recherche live déclenchée par le champ texte : seuls les
    // champs texte filtrent dès la frappe, le reste attend une action
    // explicite (bouton, Entrée).
    render(<ResultsFilters />);
    await openSheet();
    fireEvent.change(screen.getByLabelText("Du"), { target: { value: "2026-01-01" } });
    // Still typing with the sheet open: the event name is the other live field.

    await userEvent.type(screen.getByPlaceholderText("Rechercher une épreuve"), "mar");

    await waitFor(() => {
      expect(replace).toHaveBeenCalled();
    });
    expect(replace.mock.calls.at(-1)?.[0]).not.toContain("date_from=");
  });

  it("porte la croix de retrait d'un chip de filtre à la taille tactile minimale (24 px, #479)", async () => {
    // WCAG 2.2 2.5.8 : 24 px CSS minimum. `size-3` + `p-0.5` (16 px) était
    // sous le plancher.
    searchParams = new URLSearchParams("name=marie");
    render(<ResultsFilters />);

    const croix = await screen.findByRole("button", { name: /retirer athlète/i });

    expect(croix.className).toMatch(/(^|\s)size-6(\s|$)/);
    expect(croix.parentElement?.className).toMatch(/(^|\s)h-7(\s|$)/);
  });
});

describe("ResultsFilters: resync with the URL on navigation (#949)", () => {
  beforeEach(() => {
    push.mockReset();
    replace.mockReset();
  });

  it("empties the fields when Back returns to an unfiltered URL", async () => {
    searchParams = new URLSearchParams("name=Dupont&event_type=triathlon-m");
    const { rerender } = render(<ResultsFilters />);
    expect(screen.getByPlaceholderText("Rechercher un athlète")).toHaveValue("Dupont");

    searchParams = new URLSearchParams();
    rerender(<ResultsFilters />);

    const champ = screen.getByPlaceholderText("Rechercher un athlète");
    expect(champ).toHaveValue("");
    await userEvent.type(champ, "{Enter}");
    expect(push.mock.calls.at(-1)?.[0]).not.toContain("name=Dupont");
    expect(push.mock.calls.at(-1)?.[0]).not.toContain("event_type=");
  });

  it("keeps the typing under way when its own live search lands in the URL", async () => {
    searchParams = new URLSearchParams();
    const { rerender } = render(<ResultsFilters />);
    const champ = screen.getByPlaceholderText("Rechercher un athlète");

    await userEvent.type(champ, "mar");
    await waitFor(() => expect(replace).toHaveBeenCalledWith(expect.stringContaining("name=mar")));
    await userEvent.type(champ, "ie");
    const url = replace.mock.calls.at(-1)?.[0] as string;
    searchParams = new URLSearchParams(url.split("?")[1]);
    rerender(<ResultsFilters />);

    expect(champ).toHaveValue("marie");
    expect(champ).toHaveFocus();
  });

  it("keeps the typing when an older live search lands after a newer one was sent", async () => {
    searchParams = new URLSearchParams();
    const { rerender } = render(<ResultsFilters />);
    const champ = screen.getByPlaceholderText("Rechercher un athlète");

    await userEvent.type(champ, "mar");
    await waitFor(() => expect(replace).toHaveBeenCalledWith(expect.stringContaining("name=mar")));
    const ancienne = replace.mock.calls.at(-1)?.[0] as string;
    await userEvent.type(champ, "ie");
    await waitFor(() => expect(replace).toHaveBeenCalledWith(expect.stringContaining("name=marie")));
    const recente = replace.mock.calls.at(-1)?.[0] as string;

    searchParams = new URLSearchParams(ancienne.split("?")[1]);
    rerender(<ResultsFilters />);
    expect(champ).toHaveValue("marie");

    searchParams = new URLSearchParams(recente.split("?")[1]);
    rerender(<ResultsFilters />);
    expect(champ).toHaveValue("marie");

    searchParams = new URLSearchParams("name=Dupont");
    rerender(<ResultsFilters />);
    expect(champ).toHaveValue("Dupont");
  });
});

describe("ResultsFilters: the URL is slow to change (#2064)", () => {
  // `searchParams` never moves here: every navigation is still under way.
  const athlete = () => screen.getByPlaceholderText("Rechercher un athlète");
  const pastDebounce = () => new Promise((resolve) => setTimeout(resolve, 400));

  beforeEach(() => {
    push.mockReset();
    replace.mockReset();
  });

  it.each(["Athlète : marie", "Triathlon M"])("keeps the « %s » chip removed", async (label) => {
    searchParams = new URLSearchParams("name=marie&event_type=triathlon-m");
    render(<ResultsFilters />);
    await userEvent.click(screen.getByRole("button", { name: `Retirer ${label}` }));
    await pastDebounce();
    expect(replace).not.toHaveBeenCalled();
  });

  it("does not restore the first removed chip when a second one is removed", async () => {
    searchParams = new URLSearchParams("name=marie&event_type=triathlon-m&date_from=2026-01-01");
    render(<ResultsFilters />);
    await userEvent.click(screen.getByRole("button", { name: "Retirer Triathlon M" }));
    await userEvent.click(screen.getByRole("button", { name: /^Retirer Du/ }));
    expect(push).toHaveBeenLastCalledWith("/resultats?name=marie");
  });

  it("keeps the sheet filters cleared by « Réinitialiser ces filtres »", async () => {
    searchParams = new URLSearchParams("event_name=nantes&event_type=triathlon-m");
    render(<ResultsFilters />);
    const sheet = await openSheet();
    await userEvent.click(within(sheet).getByRole("button", { name: "Réinitialiser ces filtres" }));
    await pastDebounce();
    expect(replace).not.toHaveBeenCalled();
  });

  it("keeps the date brought back by Back after an undone request", async () => {
    searchParams = new URLSearchParams();
    const { rerender } = render(<ResultsFilters />);
    const sheet = await openSheet();
    fireEvent.change(within(sheet).getByLabelText(/^Du/), { target: { value: "2026-01-01" } });
    await userEvent.click(within(sheet).getByRole("button", { name: "Filtrer" }));
    await userEvent.click(within(await openSheet()).getByRole("button", { name: "Réinitialiser ces filtres" }));
    searchParams = new URLSearchParams("date_from=2026-01-01");
    rerender(<ResultsFilters />);
    await userEvent.type(athlete(), "mar");
    await pastDebounce();
    expect(replace).toHaveBeenLastCalledWith("/resultats?name=mar&date_from=2026-01-01");
  });

  it("keeps a chip removed right after a keystroke, and the keystroke with it", async () => {
    searchParams = new URLSearchParams("event_type=triathlon-m");
    render(<ResultsFilters />);
    await userEvent.type(athlete(), "mar");
    await userEvent.click(screen.getByRole("button", { name: "Retirer Triathlon M" }));
    expect(push).toHaveBeenLastCalledWith("/resultats?name=mar");
    await pastDebounce();
    expect(athlete()).toHaveValue("mar");
    expect(replace).not.toHaveBeenCalled();
  });

  const seasons = [{ start_year: 2023, label: "Saison 2023 — 2024", event_count: 3, participation_count: 12, is_current: false }];
  const withSelector = () => (
    <>
      <SeasonSelector seasons={seasons} />
      <ResultsFilters />
    </>
  );
  const pickSeason = async () => {
    await userEvent.click(screen.getByRole("button", { name: /choisir les saisons/ }));
    await userEvent.click(await screen.findByRole("radio", { name: /2023/ }));
  };

  it("does not bring cleared filters back when a season is picked (season selector)", async () => {
    searchParams = new URLSearchParams("name=marie&event_type=triathlon-m");
    render(withSelector());
    await userEvent.click(screen.getByRole("button", { name: "Réinitialiser" }));
    await pickSeason();
    expect(push).toHaveBeenLastCalledWith("/resultats?seasons=2023");
  });

  it("keeps the picked season on a filter change made before it lands", async () => {
    searchParams = new URLSearchParams("name=marie&event_type=triathlon-m");
    render(withSelector());
    await userEvent.click(screen.getByRole("button", { name: "Réinitialiser" }));
    await pickSeason();
    await userEvent.keyboard("{Escape}");
    await userEvent.type(athlete(), "luc");
    await pastDebounce();
    expect(replace).toHaveBeenLastCalledWith("/resultats?name=luc&seasons=2023");
  });

  it("keeps a season picked first when a chip is removed before it lands", async () => {
    searchParams = new URLSearchParams("name=marie&event_type=triathlon-m");
    render(withSelector());
    await pickSeason();
    await userEvent.keyboard("{Escape}");
    await userEvent.click(screen.getByRole("button", { name: "Retirer Triathlon M" }));
    expect(push).toHaveBeenLastCalledWith("/resultats?name=marie&seasons=2023");
  });

  it("forgets pending requests once /resultats is left", async () => {
    searchParams = new URLSearchParams("name=marie");
    const { unmount } = render(<ResultsFilters />);
    await userEvent.click(screen.getByRole("button", { name: "Retirer Athlète : marie" }));
    unmount();
    render(<SeasonSelector seasons={seasons} />);
    await pickSeason();
    expect(push).toHaveBeenLastCalledWith("/resultats?name=marie&seasons=2023");
  });

  it("does not bring cleared filters back when the scope changes before it lands", async () => {
    searchParams = new URLSearchParams("name=marie&event_type=triathlon-m");
    render(
      <>
        <ScopeToggle />
        <ResultsFilters />
      </>,
    );
    await userEvent.click(screen.getByRole("button", { name: "Réinitialiser" }));
    await userEvent.click(screen.getByRole("button", { name: /Membres/ }));
    expect(push).toHaveBeenLastCalledWith("/resultats?scope=club");
  });

  it("drops a keystroke made right before « Réinitialiser »", async () => {
    searchParams = new URLSearchParams("name=marie&event_type=triathlon-m");
    render(<ResultsFilters />);
    await userEvent.type(athlete(), "x");
    await userEvent.click(screen.getByRole("button", { name: "Réinitialiser" }));
    await pastDebounce();
    expect(athlete()).toHaveValue("");
    expect(replace).not.toHaveBeenCalled();
  });

  it("does not undo « Filtrer » clicked right after a keystroke", async () => {
    searchParams = new URLSearchParams();
    render(<ResultsFilters />);
    const sheet = await openSheet();
    fireEvent.change(screen.getByLabelText("Du"), { target: { value: "2026-01-01" } });
    await userEvent.type(screen.getByLabelText("Épreuve"), "mar");
    await userEvent.click(within(sheet).getByRole("button", { name: "Filtrer" }));
    await pastDebounce();
    expect(replace).not.toHaveBeenCalled();
  });

  it("keeps a validated date when typing in « Athlète » before the URL changes", async () => {
    searchParams = new URLSearchParams();
    render(<ResultsFilters />);
    const sheet = await openSheet();
    fireEvent.change(screen.getByLabelText("Du"), { target: { value: "2026-01-01" } });
    await userEvent.click(within(sheet).getByRole("button", { name: "Filtrer" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await userEvent.type(athlete(), "mar");
    await waitFor(() =>
      expect(replace).toHaveBeenLastCalledWith("/resultats?name=mar&date_from=2026-01-01"),
    );
  });

  const menuLink = () => (
    <a href="/resultats" onClick={(event) => event.preventDefault()}>
      Résultats
    </a>
  );

  it("forgets the pending season when a link to the displayed address abandons it", async () => {
    searchParams = new URLSearchParams();
    render(
      <>
        {menuLink()}
        {withSelector()}
      </>,
    );
    await pickSeason();
    await userEvent.click(screen.getByRole("link", { name: "Résultats", hidden: true }));
    await userEvent.type(athlete(), "mar");
    await pastDebounce();
    expect(replace).toHaveBeenLastCalledWith("/resultats?name=mar");
  });

  it("empties the fields of a search abandoned by such a link", async () => {
    searchParams = new URLSearchParams();
    render(
      <>
        {menuLink()}
        <ResultsFilters />
      </>,
    );
    await userEvent.type(athlete(), "mar");
    await pastDebounce();
    await userEvent.click(screen.getByRole("link", { name: "Résultats" }));
    expect(athlete()).toHaveValue("");
  });

  it("does not replay over the link a search still being typed", async () => {
    searchParams = new URLSearchParams("name=zzz");
    render(
      <>
        {menuLink()}
        <ResultsFilters />
      </>,
    );
    await userEvent.type(athlete(), "a");
    await userEvent.click(screen.getByRole("link", { name: "Résultats" }));
    await pastDebounce();
    expect(replace).not.toHaveBeenCalled();
    expect(athlete()).toHaveValue("");
  });

  it("starts the next request from the link just followed", async () => {
    searchParams = new URLSearchParams("name=zzz&event_type=triathlon-m");
    render(
      <>
        {menuLink()}
        <ScopeToggle />
        <ResultsFilters />
      </>,
    );
    await userEvent.click(screen.getByRole("link", { name: "Résultats" }));
    await userEvent.click(screen.getByRole("button", { name: /Membres TCN/ }));
    expect(push).toHaveBeenLastCalledWith("/resultats?scope=club");
  });

  it("keeps the pending search when the link opens in a new tab", async () => {
    searchParams = new URLSearchParams();
    render(
      <>
        {menuLink()}
        <ResultsFilters />
      </>,
    );
    await userEvent.type(athlete(), "mar");
    await pastDebounce();
    fireEvent.click(screen.getByRole("link", { name: "Résultats" }), { ctrlKey: true });
    expect(athlete()).toHaveValue("mar");
  });
});

describe("ResultsFilters — libellés associés (WCAG 3.3.2)", () => {
  beforeEach(() => {
    push.mockReset();
    replace.mockReset();
    searchParams = new URLSearchParams();
  });

  it("associe chacun des cinq libellés à son champ", async () => {
    render(<ResultsFilters />);
    // Read before the sheet opens: it hides the rest of the page from queries.
    expect(screen.getByLabelText("Athlète")).toBeInTheDocument();
    await openSheet();

    // Un `<label>` posé à côté d'un `<input>` n'est pas un libellé : un lecteur
    // d'écran annonçait « Du » et « Au » comme deux champs de date anonymes.
    expect(screen.getByLabelText("Épreuve")).toBeInTheDocument();
    expect(screen.getByLabelText("Discipline")).toBeInTheDocument();
    expect(screen.getByLabelText("Du")).toBeInTheDocument();
    expect(screen.getByLabelText("Au")).toBeInTheDocument();
  });

  it("associe les deux dates par htmlFor/id, pas par proximité", async () => {
    render(<ResultsFilters />);
    await openSheet();

    const du = screen.getByLabelText("Du");
    expect(du).toHaveAttribute("type", "date");
    expect(du.id).toBeTruthy();
  });
});

describe("ResultsFilters: filters sheet", () => {
  beforeEach(() => {
    push.mockReset();
    replace.mockReset();
    searchParams = new URLSearchParams();
  });

  it("porte le nombre de filtres repliés actifs, athlète non compté", () => {
    // « Athlète » reste visible hors du volet : il ne fait pas partie du compte.
    searchParams = new URLSearchParams("name=marie&event_type=triathlon-m&date_from=2026-01-01");
    render(<ResultsFilters />);

    expect(screen.getByRole("button", { name: "Filtres (2)" })).toBeInTheDocument();
  });

  it("n'affiche aucun compte quand aucun filtre replié n'est actif", () => {
    searchParams = new URLSearchParams("name=marie");
    render(<ResultsFilters />);

    expect(screen.getByRole("button", { name: "Filtres" })).toBeInTheDocument();
  });

  it("keeps only the athlete search in view, at every width (#1876)", async () => {
    searchParams = new URLSearchParams("event_name=nantes");
    render(<ResultsFilters />);

    for (const label of ["Épreuve", "Discipline", "Du", "Au"]) {
      expect(screen.queryByLabelText(label)).not.toBeInTheDocument();
    }
    expect(screen.queryByRole("button", { name: "Filtrer" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Réinitialiser" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Filtres (1)" })).not.toHaveClass("sm:hidden");
    await openSheet();
    expect(screen.getByLabelText("Épreuve")).toHaveValue("nantes");
  });

  it("« Filtrer » du volet pousse l'URL et ferme le volet (#485)", async () => {
    render(<ResultsFilters />);

    await userEvent.click(screen.getByRole("button", { name: "Filtres" }));
    const dialogue = await screen.findByRole("dialog");
    const epreuveVolet = screen.getByLabelText("Épreuve");
    fireEvent.change(epreuveVolet, { target: { value: "nantes" } });
    await userEvent.click(within(dialogue).getByRole("button", { name: "Filtrer" }));

    expect(push).toHaveBeenCalledWith(expect.stringContaining("event_name=nantes"));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
  });

  it("se ferme par la croix du volet sans modifier l'URL (#485)", async () => {
    render(<ResultsFilters />);

    await userEvent.click(screen.getByRole("button", { name: "Filtres" }));
    const dialogue = await screen.findByRole("dialog");
    await userEvent.click(within(dialogue).getByRole("button", { name: "Fermer les filtres" }));

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    expect(push).not.toHaveBeenCalled();
  });

  it("fermer le volet sans appliquer (Échap) ne laisse pas une discipline abandonnée s'appliquer via Entrée dans « Athlète » (#I2)", async () => {
    render(<ResultsFilters />);

    await userEvent.click(screen.getByRole("button", { name: "Filtres" }));
    await screen.findByRole("dialog");
    const disciplineVolet = screen.getByLabelText("Discipline");
    await userEvent.click(disciplineVolet);
    await userEvent.click(await screen.findByRole("option", { name: /triathlon m/i }));

    await userEvent.keyboard("{Escape}");
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });

    await userEvent.type(screen.getByPlaceholderText("Rechercher un athlète"), "mar{Enter}");

    expect(push).toHaveBeenCalledWith(expect.stringContaining("name=mar"));
    expect(push.mock.calls.at(-1)?.[0]).not.toContain("event_type=");
  });

  it("rouvrir le volet après un abandon (Échap) ne montre plus la discipline abandonnée comme active (#I2)", async () => {
    render(<ResultsFilters />);

    await userEvent.click(screen.getByRole("button", { name: "Filtres" }));
    await screen.findByRole("dialog");
    const disciplineVolet = screen.getByLabelText("Discipline");
    await userEvent.click(disciplineVolet);
    await userEvent.click(await screen.findByRole("option", { name: /triathlon m/i }));

    await userEvent.keyboard("{Escape}");
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });

    await userEvent.click(screen.getByRole("button", { name: "Filtres" }));
    await screen.findByRole("dialog");
    const disciplineReouverte = screen.getByLabelText("Discipline");
    expect(disciplineReouverte).toHaveTextContent("Toutes les disciplines");
  });

  it("« Réinitialiser ces filtres » du volet ne remet pas à zéro le champ « Athlète », qui n'y figure pas (#M2, #485)", async () => {
    searchParams = new URLSearchParams("name=marie");
    render(<ResultsFilters />);

    await userEvent.click(screen.getByRole("button", { name: "Filtres" }));
    await screen.findByRole("dialog");
    await userEvent.click(screen.getByRole("button", { name: "Réinitialiser ces filtres" }));

    expect(push).toHaveBeenCalledWith(expect.stringContaining("name=marie"));
  });

  it("annonce l'état du volet sur le bouton « Filtres » (aria-expanded, aria-haspopup, #485)", async () => {
    render(<ResultsFilters />);

    const bouton = screen.getByRole("button", { name: "Filtres" });
    expect(bouton).toHaveAttribute("aria-haspopup", "dialog");
    expect(bouton).toHaveAttribute("aria-expanded", "false");

    await userEvent.click(bouton);
    await screen.findByRole("dialog");

    expect(bouton).toHaveAttribute("aria-expanded", "true");
  });
});

const JEAN = { id: 12, prenom: "Jean", nom: "Dupont" };

describe("ResultsFilters — pastille de l'athlète retenu (NAV-10, #503)", () => {
  // Restauré en `afterEach` : sans lui, le prochain `describe` hériterait en
  // silence de ce faux `localStorage`.
  const descripteurOriginal = Object.getOwnPropertyDescriptor(window, "localStorage")!;

  beforeEach(() => {
    push.mockReset();
    replace.mockReset();
    searchParams = new URLSearchParams();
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

  afterEach(() => {
    Object.defineProperty(window, "localStorage", descripteurOriginal);
  });

  it("ne propose rien quand aucun athlète n'est retenu", () => {
    render(<ResultsFilters />);
    expect(screen.queryByRole("button", { name: /Mes résultats/ })).not.toBeInTheDocument();
  });

  it("propose le filtre sans jamais l'appliquer au chargement", () => {
    writeAthlete(JEAN);
    render(<ResultsFilters />);

    expect(screen.getByRole("button", { name: "Mes résultats — Jean Dupont" })).toBeInTheDocument();
    // Le cœur de NAV-10 : proposé, jamais posé en silence.
    expect(push).not.toHaveBeenCalled();
    expect(replace).not.toHaveBeenCalled();
  });

  it("pose ?name=<nom complet> au clic, les autres filtres conservés", async () => {
    writeAthlete(JEAN);
    searchParams = new URLSearchParams("event_type=triathlon-m&scope=club");
    render(<ResultsFilters />);

    await userEvent.click(screen.getByRole("button", { name: "Mes résultats — Jean Dupont" }));

    expect(push).toHaveBeenCalledWith(expect.stringContaining("name=Jean+Dupont"));
    expect(push).toHaveBeenCalledWith(expect.stringContaining("event_type=triathlon-m"));
    expect(push).toHaveBeenCalledWith(expect.stringContaining("scope=club"));
  });

  it("disparaît une fois le filtre posé — le chip actif porte déjà la révocation", () => {
    writeAthlete(JEAN);
    searchParams = new URLSearchParams(`name=${nomComplet(JEAN)}`);
    render(<ResultsFilters />);

    expect(screen.queryByRole("button", { name: /Mes résultats/ })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retirer Athlète : Jean Dupont" })).toBeInTheDocument();
  });

  it("disparaît aussi quand le filtre posé diffère seulement par la casse ou les accents", () => {
    // « jean dupont » tapé à la main et « Jean Dupont » retenu désignent le
    // même filtre : sans comparaison insensible, la pastille et le chip actif
    // s'affichaient en même temps pour dire la même chose (revue #503).
    writeAthlete(JEAN);
    searchParams = new URLSearchParams("name=jean dupont");
    render(<ResultsFilters />);

    expect(screen.queryByRole("button", { name: /Mes résultats/ })).not.toBeInTheDocument();
  });
});

describe("ResultsFilters, touch targets under md (#1440)", () => {
  beforeEach(() => {
    searchParams = new URLSearchParams("name=marie");
  });

  it("gives the Filtres button, the chip cross, the sheet cross and the Discipline select a 44px target", async () => {
    render(<ResultsFilters />);

    const filtres = screen.getByRole("button", { name: "Filtres" });
    expect(filtres).toHaveClass("tcn-cible-tactile");
    const retirer = screen.getByRole("button", { name: /^Retirer/ });
    expect(retirer).toHaveClass("max-md:size-11");
    // The badge clips its overflow at the padding box: 48px minus the border keeps 44px.
    expect(retirer.parentElement).toHaveClass("max-md:h-12");

    await userEvent.click(filtres);
    const dialogue = await screen.findByRole("dialog");
    expect(within(dialogue).getByRole("button", { name: "Fermer les filtres" })).toHaveClass(
      "tcn-cible-tactile",
    );
    expect(within(dialogue).getByRole("combobox", { name: "Discipline" })).toHaveClass("tcn-cible-tactile");
  });
});
