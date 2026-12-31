import { describe, it, expect, vi } from "vitest";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ClubPodiumEntry, ClubPodiums } from "@/lib/types";

let searchParams = new URLSearchParams();

vi.mock("next/navigation", () => ({
  useSearchParams: () => searchParams,
  usePathname: () => "/club",
}));

const { getClubPodiums } = vi.hoisted(() => ({ getClubPodiums: vi.fn() }));
vi.mock("@/lib/api/client", () => ({ apiClient: { getClubPodiums } }));

import { currentSeason } from "@/lib/utils/season";
import { PodiumsList, APERCU_PODIUMS } from "./PodiumsList";

function entry(over: Partial<ClubPodiumEntry> & { participation_id: number }): ClubPodiumEntry {
  return {
    participation_id: over.participation_id,
    athlete_id: over.athlete_id ?? over.participation_id,
    athlete_name: over.athlete_name ?? "P N",
    event_name: over.event_name ?? `Course ${over.participation_id}`,
    event_type: over.event_type ?? "triathlon-m",
    is_relay: over.is_relay ?? false,
    event_date: over.event_date ?? "2026-05-10",
    rank: over.rank ?? 1,
    scope: over.scope ?? "overall",
    total_time: over.total_time ?? "01:59:00",
  };
}

const EMPTY: ClubPodiums = { scratch: [], category: [], gender: [], all: [] };

const PODIUMS: ClubPodiums = {
  scratch: [entry({ participation_id: 2, scope: "overall", rank: 2 })],
  category: [entry({ participation_id: 1, scope: "category", rank: 1 })],
  gender: [entry({ participation_id: 3, scope: "gender", rank: 1 })],
  all: [
    entry({ participation_id: 1, scope: "category", rank: 1 }),
    entry({ participation_id: 2, scope: "overall", rank: 2 }),
    entry({ participation_id: 3, scope: "gender", rank: 1 }),
  ],
};

describe("PodiumsList — relais attribué (#894)", () => {
  it("nomme les autres équipiers sous le porteur", () => {
    searchParams = new URLSearchParams();
    const relais = {
      ...entry({ participation_id: 9, athlete_name: "Jean DUPONT", is_relay: true }),
      teammate_names: ["Jean DUPONT", "Paul MARTIN"],
    };
    render(<PodiumsList podiums={{ ...EMPTY, scratch: [relais] }} />);

    expect(screen.getByText("avec Paul MARTIN")).toBeInTheDocument();
  });

  it("ne dit rien d'un podium individuel", () => {
    searchParams = new URLSearchParams();
    render(<PodiumsList podiums={PODIUMS} />);

    expect(screen.queryByText(/^avec /)).not.toBeInTheDocument();
  });
});

describe("PodiumsList — filtrage selon ?rank= (#104, #132, #581)", () => {
  it("sans ?rank= (défaut scratch) : n'affiche que les badges « Général »", () => {
    searchParams = new URLSearchParams();
    render(<PodiumsList podiums={PODIUMS} />);
    expect(screen.getByText("Général")).toBeInTheDocument();
    expect(screen.queryByText("Catégorie")).not.toBeInTheDocument();
    expect(screen.queryByText("Sexe")).not.toBeInTheDocument();
  });

  it("?rank=category : n'affiche que les badges « Catégorie »", () => {
    searchParams = new URLSearchParams("rank=category");
    render(<PodiumsList podiums={PODIUMS} />);
    expect(screen.getByText("Catégorie")).toBeInTheDocument();
    expect(screen.queryByText("Général")).not.toBeInTheDocument();
  });

  it("?rank=all : montre le mélange des trois scopes", () => {
    searchParams = new URLSearchParams("rank=all");
    render(<PodiumsList podiums={PODIUMS} />);
    expect(screen.getByText("Général")).toBeInTheDocument();
    expect(screen.getByText("Catégorie")).toBeInTheDocument();
    expect(screen.getByText("Sexe")).toBeInTheDocument();
  });

  it("liste vide d'une saison passée → pas de « pas encore »", () => {
    searchParams = new URLSearchParams(`seasons=${currentSeason() - 2}`);
    render(<PodiumsList podiums={EMPTY} />);
    expect(screen.getByText("Aucun podium enregistré.")).toBeInTheDocument();
  });

  it("liste vide sous un filtre de sexe → nomme le sexe et propose de le retirer", () => {
    searchParams = new URLSearchParams("sexe=F&seasons=2025");
    render(<PodiumsList podiums={EMPTY} gender="F" />);
    expect(screen.getByText("Aucun podium enregistré chez les femmes.")).toBeInTheDocument();
    expect(screen.queryByText("Pas encore de podium enregistré.")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Retirer le filtre par sexe" })).toHaveAttribute(
      "href",
      "/club?seasons=2025",
    );
  });

  it("liste vide → message d'attente, aucun badge", () => {
    searchParams = new URLSearchParams();
    render(<PodiumsList podiums={EMPTY} />);
    expect(screen.getByText("Pas encore de podium enregistré.")).toBeInTheDocument();
  });
});

describe("PodiumsList — podiums ailleurs qu'au général (#2283)", () => {
  const CATEGORIE: ClubPodiums = {
    ...EMPTY,
    category: PODIUMS.category,
    all: PODIUMS.category,
  };

  it("le dit et mène à « Tous », filtres gardés", () => {
    searchParams = new URLSearchParams("seasons=2025&sexe=F");
    render(<PodiumsList podiums={CATEGORIE} gender="F" />);

    expect(screen.getByText("Pas de podium au classement général.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Voir les podiums de tous les classements" })).toHaveAttribute(
      "href",
      "/club?seasons=2025&sexe=F&rank=all",
    );
    expect(screen.queryByText(/enregistré/)).not.toBeInTheDocument();
  });

  it("garde le focus clavier sur la liste après « tous les classements » (#2304)", async () => {
    searchParams = new URLSearchParams();
    const { rerender } = render(<PodiumsList podiums={CATEGORIE} />);
    await userEvent.click(screen.getByRole("link", { name: "Voir les podiums de tous les classements" }));

    searchParams = new URLSearchParams("rank=all");
    rerender(<PodiumsList podiums={CATEGORIE} />);

    expect(screen.getByRole("list", { name: "Podiums" })).toHaveFocus();
  });

  it("ne prend pas le focus quand « Tous » est choisi ailleurs", () => {
    searchParams = new URLSearchParams("rank=all");
    render(<PodiumsList podiums={CATEGORIE} />);

    expect(screen.getByRole("list", { name: "Podiums" })).not.toHaveFocus();
  });

  it("ne parle pas du général quand un autre classement est affiché", () => {
    searchParams = new URLSearchParams("rank=gender");
    render(<PodiumsList podiums={CATEGORIE} />);

    expect(screen.queryByText("Pas de podium au classement général.")).not.toBeInTheDocument();
  });
});

describe("PodiumsList — icône par scope (#128)", () => {
  it("?rank=all : chaque scope porte une icône avec aria-label distinct", () => {
    searchParams = new URLSearchParams("rank=all");
    render(<PodiumsList podiums={PODIUMS} />);
    expect(screen.getByLabelText("Podium général")).toBeInTheDocument();
    expect(screen.getByLabelText("Podium de catégorie")).toBeInTheDocument();
    expect(screen.getByLabelText("Podium de genre")).toBeInTheDocument();
  });
});

describe("PodiumsList — annonce du changement (#477)", () => {
  it("annonce le nombre de podiums affichés dans une région role=status", () => {
    searchParams = new URLSearchParams();
    render(<PodiumsList podiums={PODIUMS} />);
    expect(screen.getByRole("status")).toHaveTextContent("1 podium affiché");
  });

  it("reste montée et annonce zéro quand la bascule ne laisse plus aucun podium (revue de code)", () => {
    searchParams = new URLSearchParams();
    render(<PodiumsList podiums={EMPTY} />);
    expect(screen.getByRole("status")).toHaveTextContent("0 podium affiché");
  });
});

describe("PodiumsList — extension de la liste (PROF-3, #488)", () => {
  const NEUF: ClubPodiums = {
    ...EMPTY,
    scratch: Array.from({ length: 9 }, (_, i) =>
      entry({ participation_id: i + 1, scope: "overall", rank: 1 }),
    ),
  };

  it("n'offre pas d'extension quand tout tient dans l'aperçu", () => {
    searchParams = new URLSearchParams();
    render(
      <PodiumsList
        podiums={{ ...EMPTY, scratch: NEUF.scratch.slice(0, APERCU_PODIUMS) }}
      />,
    );
    expect(screen.queryByRole("button", { name: /Voir les/ })).not.toBeInTheDocument();
    expect(screen.getAllByRole("listitem")).toHaveLength(APERCU_PODIUMS);
  });

  it("ouvre la liste entière au clic", async () => {
    searchParams = new URLSearchParams();
    const user = userEvent.setup();
    render(<PodiumsList podiums={NEUF} />);

    await user.click(screen.getByRole("button", { name: "Voir les 3 autres podiums" }));

    expect(screen.getAllByRole("listitem")).toHaveLength(9);
  });

  it("porte aria-expanded, à jour après le clic", async () => {
    searchParams = new URLSearchParams();
    const user = userEvent.setup();
    render(<PodiumsList podiums={NEUF} />);
    const bouton = screen.getByRole("button", { name: "Voir les 3 autres podiums" });
    expect(bouton).toHaveAttribute("aria-expanded", "false");
    await user.click(bouton);
    expect(screen.getByRole("button", { name: "Réduire la liste" })).toHaveAttribute("aria-expanded", "true");
  });

  it("réduit la liste au second clic, focus préservé, et l'annonce suit", async () => {
    searchParams = new URLSearchParams();
    const user = userEvent.setup();
    render(<PodiumsList podiums={NEUF} />);
    const bouton = screen.getByRole("button", { name: "Voir les 3 autres podiums" });
    await user.click(bouton);
    const reduire = screen.getByRole("button", { name: "Réduire la liste" });
    expect(reduire).toBe(bouton);
    await user.click(reduire);
    expect(screen.getAllByRole("listitem")).toHaveLength(APERCU_PODIUMS);
    expect(screen.getByRole("button", { name: "Voir les 3 autres podiums" })).toHaveFocus();
    expect(screen.getByText("6 podiums affichés")).toBeInTheDocument();
  });

  it("accorde le singulier quand il ne reste qu'un podium", () => {
    searchParams = new URLSearchParams();
    render(
      <PodiumsList
        podiums={{ ...EMPTY, scratch: NEUF.scratch.slice(0, APERCU_PODIUMS + 1) }}
      />,
    );
    expect(screen.getByRole("button", { name: "Voir l'autre podium" })).toBeInTheDocument();
  });
});

describe("PodiumsList — aperçu servi seul, liste chargée au dépliage (#1354)", () => {
  const NEUF = Array.from({ length: 9 }, (_, i) => entry({ participation_id: i + 1, scope: "overall", rank: 1 }));
  const APERCU: ClubPodiums = { ...EMPTY, scratch: NEUF.slice(0, APERCU_PODIUMS) };
  const TOTAUX = { scratch: 9, category: 0, gender: 0, all: 0 };

  it("compte les podiums restants sur les totaux, pas sur l'aperçu", () => {
    searchParams = new URLSearchParams();
    render(<PodiumsList podiums={APERCU} totals={TOTAUX} />);
    expect(screen.getByRole("button", { name: "Voir les 3 autres podiums" })).toBeInTheDocument();
  });

  it("charge la liste complète au dépliage, avec le filtre de disciplines de l'URL", async () => {
    searchParams = new URLSearchParams("sports=federal");
    getClubPodiums.mockResolvedValue({ ...EMPTY, scratch: NEUF });
    const user = userEvent.setup();
    render(<PodiumsList podiums={APERCU} totals={TOTAUX} />);

    await user.click(screen.getByRole("button", { name: "Voir les 3 autres podiums" }));

    expect(await screen.findAllByRole("listitem")).toHaveLength(9);
    expect(getClubPodiums).toHaveBeenCalledWith({ federal_only: true, seasons: [currentSeason()], rank_type: "scratch" });
  });

  it("charge la liste complète sur les saisons de l'URL", async () => {
    searchParams = new URLSearchParams("seasons=2024,2025");
    getClubPodiums.mockResolvedValue({ ...EMPTY, scratch: NEUF });
    const user = userEvent.setup();
    render(<PodiumsList podiums={APERCU} totals={TOTAUX} />);

    await user.click(screen.getByRole("button", { name: "Voir les 3 autres podiums" }));

    await screen.findAllByRole("listitem");
    expect(getClubPodiums).toHaveBeenCalledWith({ federal_only: true, seasons: [2024, 2025], rank_type: "scratch" });
  });

  it("oublie la liste chargée quand le filtre de disciplines change", async () => {
    searchParams = new URLSearchParams();
    getClubPodiums.mockResolvedValue({ ...EMPTY, scratch: NEUF });
    const user = userEvent.setup();
    const { rerender } = render(<PodiumsList podiums={APERCU} totals={TOTAUX} />);
    await user.click(screen.getByRole("button", { name: "Voir les 3 autres podiums" }));
    expect(await screen.findAllByRole("listitem")).toHaveLength(9);

    searchParams = new URLSearchParams("sports=all");
    const autres = { ...EMPTY, scratch: [entry({ participation_id: 50 })] };
    rerender(<PodiumsList podiums={autres} totals={{ ...TOTAUX, scratch: 1 }} />);

    expect(screen.getAllByRole("listitem")).toHaveLength(1);
  });

  it("ne charge qu'une fois et reste déplié malgré un double clic", async () => {
    searchParams = new URLSearchParams();
    getClubPodiums.mockClear();
    let resoudre: (v: ClubPodiums) => void = () => {};
    getClubPodiums.mockReturnValue(new Promise<ClubPodiums>((r) => (resoudre = r)));
    const user = userEvent.setup();
    render(<PodiumsList podiums={APERCU} totals={TOTAUX} />);
    const bouton = screen.getByRole("button", { name: "Voir les 3 autres podiums" });

    await user.click(bouton);
    await user.click(bouton);
    resoudre({ ...EMPTY, scratch: NEUF });

    await waitFor(() => expect(screen.getAllByRole("listitem")).toHaveLength(9));
    expect(getClubPodiums).toHaveBeenCalledTimes(1);
  });

  it("requests full podiums with the gender filter", async () => {
    searchParams = new URLSearchParams();
    getClubPodiums.mockResolvedValue({ ...EMPTY, scratch: NEUF });
    const user = userEvent.setup();
    render(<PodiumsList podiums={APERCU} totals={TOTAUX} gender="F" />);

    await user.click(screen.getByRole("button", { name: "Voir les 3 autres podiums" }));

    await screen.findAllByRole("listitem");
    expect(getClubPodiums).toHaveBeenCalledWith({
      federal_only: true,
      seasons: [currentSeason()],
      gender: "F",
      rank_type: "scratch",
    });
  });
});

describe("PodiumsList — une carte chargée à la fois (#2272)", () => {
  const liste = (scope: "overall" | "category", depuis: number) =>
    Array.from({ length: 9 }, (_, i) => entry({ participation_id: depuis + i, scope, rank: 1 }));
  const SCRATCH = liste("overall", 1);
  const CATEGORIE = liste("category", 101);
  const APERCU: ClubPodiums = {
    ...EMPTY,
    scratch: SCRATCH.slice(0, APERCU_PODIUMS),
    category: CATEGORIE.slice(0, APERCU_PODIUMS),
  };
  const TOTAUX = { scratch: 9, category: 9, gender: 0, all: 9 };
  const deplier = () => screen.getByRole("button", { name: "Voir les 3 autres podiums" });
  const vue = () => <PodiumsList podiums={APERCU} totals={TOTAUX} />;

  it("demande chaque carte à son dépliage et garde l'état de chacune", async () => {
    searchParams = new URLSearchParams();
    getClubPodiums.mockClear();
    getClubPodiums.mockImplementation(async ({ rank_type }) => ({
      ...EMPTY,
      [rank_type]: rank_type === "scratch" ? SCRATCH : CATEGORIE,
    }));
    const user = userEvent.setup();
    const { rerender } = render(vue());
    await user.click(deplier());
    expect(await screen.findAllByRole("listitem")).toHaveLength(9);

    searchParams = new URLSearchParams("rank=category");
    rerender(vue());
    expect(screen.getAllByRole("listitem")).toHaveLength(APERCU_PODIUMS);
    await user.click(deplier());
    expect(await screen.findByText("Course 109")).toBeInTheDocument();
    expect(getClubPodiums.mock.calls.map(([o]) => o.rank_type)).toEqual(["scratch", "category"]);

    await user.click(screen.getByRole("button", { name: "Réduire la liste" }));
    searchParams = new URLSearchParams();
    rerender(vue());
    expect(screen.getAllByRole("listitem")).toHaveLength(9);

    searchParams = new URLSearchParams("rank=category");
    rerender(vue());
    await user.click(deplier());
    expect(screen.getAllByRole("listitem")).toHaveLength(9);
    expect(getClubPodiums).toHaveBeenCalledTimes(2);
  });

  it("range chaque réponse dans sa carte, même arrivée après un changement de mode", async () => {
    searchParams = new URLSearchParams();
    const attentes: Record<string, (v: ClubPodiums) => void> = {};
    getClubPodiums.mockImplementation(
      ({ rank_type }) => new Promise<ClubPodiums>((r) => (attentes[rank_type] = r)),
    );
    const user = userEvent.setup();
    const { rerender } = render(vue());
    await user.click(deplier());

    searchParams = new URLSearchParams("rank=category");
    rerender(vue());
    await user.click(deplier());
    await act(async () => attentes.category({ ...EMPTY, category: CATEGORIE }));
    await act(async () => attentes.scratch({ ...EMPTY, scratch: SCRATCH }));

    expect(screen.getAllByRole("listitem")).toHaveLength(9);
    expect(screen.getByText("Course 109")).toBeInTheDocument();
    searchParams = new URLSearchParams();
    rerender(vue());
    expect(screen.getByText("Course 9")).toBeInTheDocument();
    expect(screen.queryByText("Course 109")).not.toBeInTheDocument();
  });

  it("ignore la réponse d'une saison quittée", async () => {
    searchParams = new URLSearchParams();
    let resoudre: (v: ClubPodiums) => void = () => {};
    getClubPodiums.mockReturnValue(new Promise<ClubPodiums>((r) => (resoudre = r)));
    const user = userEvent.setup();
    const { rerender } = render(vue());
    await user.click(deplier());

    searchParams = new URLSearchParams("seasons=2024");
    rerender(vue());
    await act(async () => resoudre({ ...EMPTY, scratch: SCRATCH }));

    expect(screen.getAllByRole("listitem")).toHaveLength(APERCU_PODIUMS);
    expect(deplier()).toHaveAttribute("aria-expanded", "false");
  });
});
