import { render, screen, fireEvent } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { ClubMember, ClubMembersSeason } from "@/lib/types";

const { mutate, unlink, link } = vi.hoisted(() => ({ mutate: vi.fn(), unlink: vi.fn(), link: vi.fn() }));
vi.mock("@/lib/queries/admin/club-members", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/queries/admin/club-members")>();
  return {
    ...original,
    useImportClubMembers: () => ({ mutate, isPending: false }),
    useSyncClubMembers: () => ({ mutate: vi.fn(), isPending: false }),
    useLinkClubMember: () => ({ mutate: link, isPending: false }),
    useUnlinkClubMember: () => ({ mutate: unlink, isPending: false }),
  };
});

import { ClubMembersImport, ClubMembersPanel } from "./ClubMembersPanel";

function membre(extra: Partial<ClubMember>): ClubMember {
  return {
    id: 1, season: 2026, licence_id: "C1", nom: "MARTIN", prenom: "Anne", gender: "F",
    athlete_id: 5, link_status: "auto", source: "fftri", candidates: [], ...extra,
  };
}

function saison(extra: Partial<ClubMembersSeason>): ClubMembersSeason {
  return { season: 2026, seasons: [2026], total: 0, linked: 0, unlinked: 0, ambiguous: 0, members: [], ...extra };
}

describe("ClubMembersImport", () => {
  it("importe le fichier pour la saison choisie", () => {
    render(<ClubMembersImport defaultSeason={2025} />);
    const fichier = new File(["Nom,Prenom\nA,B\n"], "licencies.csv", { type: "text/csv" });

    fireEvent.change(screen.getByLabelText(/fichier des licenciés/i), { target: { files: [fichier] } });
    fireEvent.click(screen.getByRole("button", { name: /importer/i }));

    expect(mutate).toHaveBeenCalledWith({ season: 2025, file: fichier }, expect.anything());
  });

  it("refuse une saison vide", () => {
    render(<ClubMembersImport defaultSeason={2025} />);
    const fichier = new File(["x"], "licencies.csv", { type: "text/csv" });
    fireEvent.change(screen.getByLabelText(/fichier des licenciés/i), { target: { files: [fichier] } });
    fireEvent.change(screen.getByLabelText(/saison \(année de début\)/i), { target: { value: "" } });

    expect(screen.getByRole("button", { name: /importer/i })).toBeDisabled();
  });
});

describe("ClubMembersPanel", () => {
  const props = { season: 2026, onSeasonChange: vi.fn(), isLoading: false };

  it("recale la saison par défaut de l'import quand la saison affichée change", () => {
    const { rerender } = render(<ClubMembersPanel {...props} data={saison({})} />);
    expect(screen.getByLabelText(/saison \(année de début\)/i)).toHaveValue(2025);

    rerender(<ClubMembersPanel {...props} season={2024} data={saison({ season: 2024 })} />);

    expect(screen.getByLabelText(/saison \(année de début\)/i)).toHaveValue(2023);
  });

  // Base UI rend `null` à `onValueChange` quand l'option retenue quitte la
  // liste : c'est le cas pendant le chargement de la saison choisie, `data`
  // retombant à `undefined`. `Number(null)` demandait la saison 0 (422).
  it("ne demande jamais la saison 0 pendant le chargement de la saison choisie", async () => {
    const onSeasonChange = vi.fn();
    const { rerender } = render(
      <ClubMembersPanel {...props} onSeasonChange={onSeasonChange} data={saison({ seasons: [2026, 2025, 2024] })} />,
    );

    await userEvent.click(screen.getByRole("combobox", { name: /^saison$/i }));
    await userEvent.click(await screen.findByRole("option", { name: /2024/ }));
    rerender(<ClubMembersPanel {...props} season={2024} onSeasonChange={onSeasonChange} data={undefined} isLoading />);
    rerender(<ClubMembersPanel {...props} season={2024} onSeasonChange={onSeasonChange} data={saison({ season: 2024, seasons: [2026, 2025, 2024] })} />);

    expect(onSeasonChange.mock.calls).toEqual([[2024]]);
  });

  it("invite à relire la liste ou à importer quand la saison est vide", () => {
    render(<ClubMembersPanel {...props} data={saison({})} />);

    expect(screen.getByText(/aucun licencié pour cette saison/i)).toBeInTheDocument();
  });

  it("dit que tout le monde est rattaché quand il ne reste rien à rattacher", () => {
    render(
      <ClubMembersPanel {...props} data={saison({ total: 1, linked: 1, members: [membre({})] })} />,
    );

    expect(screen.getByText(/tous les licenciés sont rattachés/i)).toBeInTheDocument();
    expect(screen.queryByText(/aucun licencié pour cette saison/i)).not.toBeInTheDocument();
  });

  it("accorde « licencié » au singulier", () => {
    render(
      <ClubMembersPanel {...props} data={saison({ total: 1, linked: 1, members: [membre({})] })} />,
    );

    expect(screen.getByText(/^1 licencié :/)).toBeInTheDocument();
  });

  it("nomme le licencié sur le bouton de rattachement", () => {
    render(
      <ClubMembersPanel
        {...props}
        data={saison({
          total: 1, unlinked: 1,
          members: [membre({ nom: "DURAND", prenom: "Paul", athlete_id: null, link_status: "unlinked" })],
        })}
      />,
    );

    expect(screen.getByRole("button", { name: /rattacher durand paul à une fiche/i })).toBeInTheDocument();
  });

  it("liste, repliés, les rattachements faits à la main, et annule l'un", () => {
    render(
      <ClubMembersPanel
        {...props}
        data={saison({
          total: 2, linked: 2,
          members: [membre({}), membre({ id: 2, nom: "DURAND", prenom: "Paul", link_status: "manual" })],
        })}
      />,
    );

    const summary = screen.getByText("Rattachements faits à la main (1)");
    expect(summary.closest("details")).not.toHaveAttribute("open");
    fireEvent.click(screen.getByRole("button", { name: /annuler le rattachement de durand paul/i }));

    expect(unlink).toHaveBeenCalledWith(2, expect.anything());
  });

  it("mène d'un rattachement fait à la main à la fiche rattachée", () => {
    render(
      <ClubMembersPanel
        {...props}
        data={saison({
          total: 1, linked: 1,
          members: [membre({ nom: "DURAND", prenom: "Paul", athlete_id: 4812, link_status: "manual" })],
        })}
      />,
    );

    expect(screen.getByRole("link", { name: "fiche n° 4812" })).toHaveAttribute("href", "/athletes/4812");
  });

  const departager = membre({
    id: 7, nom: "GUERIN", prenom: "Antoine", athlete_id: null, link_status: "ambiguous",
    candidates: [
      { athlete_id: 162409, nom: "GUERIN", prenom: "Antoine", course_name: "Triathlon d'Angers",
        event_date: "2024-05-19", club: "TRIATHLON CLUB NANTAIS" },
      { athlete_id: 167473, nom: "GUERIN", prenom: "Antoine", course_name: null, event_date: null, club: null },
    ],
  });

  it("place les licenciés à départager en tête, avant les licenciés sans fiche", () => {
    render(
      <ClubMembersPanel
        {...props}
        data={saison({
          total: 2, unlinked: 1, ambiguous: 1,
          members: [membre({ id: 3, nom: "ABOT", prenom: "Cynthia", athlete_id: null, link_status: "unlinked" }), departager],
        })}
      />,
    );

    const boutons = screen.getAllByRole("button", { name: /à une fiche$/i }).map((b) => b.getAttribute("aria-label"));
    expect(boutons).toEqual(["Rattacher GUERIN Antoine à une fiche", "Rattacher ABOT Cynthia à une fiche"]);
  });

  it("propose la fiche aux nom et prénom inversés d'un licencié sans fiche, en tête de liste (#2166)", () => {
    const sansFiche = membre({ id: 3, nom: "INCONNU", prenom: "Zoé", athlete_id: null, link_status: "unlinked" });
    const inverse = membre({
      id: 9, nom: "MARTIN", prenom: "Anne", athlete_id: null, link_status: "unlinked",
      candidates: [{ athlete_id: 88, nom: "ANNE", prenom: "Martin", course_name: null, event_date: null, club: null }],
    });
    render(<ClubMembersPanel {...props} data={saison({ total: 2, unlinked: 2, members: [sansFiche, inverse] })} />);

    const boutons = screen.getAllByRole("button", { name: /à une fiche$/i }).map((b) => b.getAttribute("aria-label"));
    expect(boutons).toEqual(["Rattacher MARTIN Anne à une fiche", "Rattacher INCONNU Zoé à une fiche"]);
    expect(screen.getByText("Fiche possible à vérifier")).toBeInTheDocument();
    expect(screen.getAllByText("Aucune fiche à ce nom")).toHaveLength(1);
    expect(screen.getByText(/ANNE Martin/)).toBeInTheDocument();
    expect(link).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Rattacher à cette fiche (MARTIN Anne, fiche n° 88)" }));

    expect(link).toHaveBeenCalledWith({ memberId: 9, athleteId: 88 }, expect.anything());
  });

  it("montre les fiches candidates d'un licencié à départager et rattache à la fiche choisie en un clic", () => {
    render(<ClubMembersPanel {...props} data={saison({ total: 1, ambiguous: 1, members: [departager] })} />);

    expect(screen.getByRole("link", { name: "fiche n° 162409" })).toHaveAttribute("href", "/athletes/162409");
    expect(screen.getByText(/triathlon d'angers/i)).toBeInTheDocument();
    expect(screen.getByText("TRIATHLON CLUB NANTAIS")).toBeInTheDocument();
    expect(screen.getByText(/aucun résultat/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Rattacher à cette fiche (GUERIN Antoine, fiche n° 167473)" }));

    expect(link).toHaveBeenCalledWith({ memberId: 7, athleteId: 167473 }, expect.anything());
  });
});
