import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi } from "vitest";
import type { Participation } from "@/lib/types";

import { ValidationQueue } from "./ValidationQueue";

function p(over: Partial<Participation> & { id: number }): Participation {
  return {
    id: over.id,
    athlete: over.athlete ?? { id: over.id, nom: "N", prenom: "P", gender: "F", club: "TCN" },
    course: over.course ?? {
      id: over.id,
      name: `Course ${over.id}`,
      event_date: "2026-05-10",
      event_type: "triathlon-m",
      provider: "manuel",
      source_url: "",
      is_relay: false,
    },
    club: "TCN",
    is_tcn: true,
    category: null,
    bib_number: null,
    rank_overall: null,
    rank_category: null,
    rank_gender: null,
    total_time: over.total_time ?? "01:00:00",
    status: "finisher",
    is_relay: false,
    team_name: over.team_name ?? null,
    evidence_url: over.evidence_url ?? null,
    is_pending_validation: true,
    splits: null,
    created_at: "2026-05-11T10:00:00Z",
  };
}

describe("ValidationQueue — files vides (ETAT-3)", () => {
  it("ne remercie pas un bénévole qui arrive sur une file déjà vide (#490, revue UI/UX)", () => {
    // `traitees` par défaut (0) : personne n'a rien traité dans cette
    // session, donc « File vide, merci ! » remercierait un geste qui n'a pas
    // eu lieu.
    render(<ValidationQueue participations={[]} selectedId={null} onSelect={vi.fn()} />);

    expect(screen.getByText("Aucune entrée en attente de validation")).toBeInTheDocument();
    expect(screen.queryByText("File vide, merci !")).not.toBeInTheDocument();
  });
});

describe("ValidationQueue", () => {
  it("liste les résultats en attente avec l'athlète et l'épreuve", () => {
    const resultats = [
      p({ id: 1, athlete: { id: 1, nom: "DUPONT", prenom: "Jean", gender: "M", club: "TCN" } }),
      p({ id: 2, athlete: { id: 2, nom: "MARTIN", prenom: "Paul", gender: "M", club: "TCN" } }),
    ];
    render(<ValidationQueue participations={resultats} selectedId={null} onSelect={vi.fn()} />);

    expect(screen.getByText(/DUPONT/)).toBeInTheDocument();
    expect(screen.getByText(/MARTIN/)).toBeInTheDocument();
    expect(screen.getAllByText(/Course/)).toHaveLength(2);
  });

  it("tells two editions of a race apart by date and format", () => {
    const course = { ...p({ id: 1 }).course, name: "Triathlon de Nantes" };
    render(
      <ValidationQueue
        participations={[
          p({ id: 1, course }),
          p({ id: 2, course: { ...course, id: 2, event_date: null, event_type: "triathlon", format_label: "Découverte" } }),
        ]}
        selectedId={null}
        onSelect={vi.fn()}
      />,
    );
    expect(screen.getByText("10/05/2026 · Triathlon M")).toBeInTheDocument();
    expect(screen.getByText("Date inconnue · Triathlon · Découverte")).toBeInTheDocument();
  });

  it("distingue un résultat collectif par son nom d'équipe", () => {
    render(
      <ValidationQueue
        participations={[p({ id: 1, team_name: "Les Ecureuils" })]}
        selectedId={null}
        onSelect={vi.fn()}
      />,
    );
    expect(screen.getByText("Les Ecureuils")).toBeInTheDocument();
  });

  it("appelle onSelect au clic sur une ligne", async () => {
    const onSelect = vi.fn();
    const user = userEvent.setup();
    render(
      <ValidationQueue
        participations={[p({ id: 42 })]}
        selectedId={null}
        onSelect={onSelect}
      />,
    );

    await user.click(screen.getByRole("button", { name: /Course 42/ }));
    expect(onSelect).toHaveBeenCalledWith(42);
  });

  it("marque la ligne sélectionnée", () => {
    render(
      <ValidationQueue
        participations={[p({ id: 1 }), p({ id: 2 })]}
        selectedId={2}
        onSelect={vi.fn()}
      />,
    );
    expect(screen.getByRole("button", { name: /Course 2/ })).toHaveAttribute("aria-current", "true");
    expect(screen.getByRole("button", { name: /Course 1/ })).not.toHaveAttribute("aria-current");
  });

  it("peint le fond des lignes par une classe, pas un style en ligne (#608)", () => {
    // Même défaut que #439 : un `background` en ligne battrait
    // `.tcn-rowlink:hover` et couperait tout survol au clavier comme à la
    // souris (`.tcn-rowlink--file` / `.tcn-rowlink--file[aria-current="true"]`,
    // `app/globals.css`).
    render(
      <ValidationQueue
        participations={[p({ id: 1 }), p({ id: 2 })]}
        selectedId={2}
        onSelect={vi.fn()}
      />,
    );
    const selectionnee = screen.getByRole("button", { name: /Course 2/ });
    const autre = screen.getByRole("button", { name: /Course 1/ });
    expect(selectionnee.className).toMatch(/(^|\s)tcn-rowlink--file(\s|$)/);
    expect(autre.className).toMatch(/(^|\s)tcn-rowlink--file(\s|$)/);
    expect(selectionnee.style.background).toBe("");
    expect(autre.style.background).toBe("");
  });

  it("affiche un onglet Non conformes et bascule la liste affichée", async () => {
    const user = userEvent.setup();
    const dupont = p({ id: 1, athlete: { id: 1, nom: "DUPONT", prenom: "Jean", gender: "M", club: "TCN" } });
    const martin = p({ id: 9, athlete: { id: 9, nom: "MARTIN", prenom: "Paul", gender: "M", club: "TCN" } });
    render(
      <ValidationQueue
        participations={[dupont]}
        rejected={[martin]}
        selectedId={null}
        onSelect={vi.fn()}
      />,
    );

    expect(screen.getByText(/DUPONT/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /non conformes/i }));
    expect(screen.getByText(/MARTIN/)).toBeInTheDocument();
    expect(screen.queryByText(/DUPONT/)).not.toBeInTheDocument();
  });

  it("carries the 44 px mobile target and a visible active state on its tabs (#1928)", () => {
    render(
      <ValidationQueue participations={[p({ id: 1 })]} selectedId={null} onSelect={vi.fn()} />,
    );

    const file = screen.getByRole("button", { name: /^File/ });
    const nonConformes = screen.getByRole("button", { name: /non conformes/i });
    for (const tab of [file, nonConformes]) expect(tab).toHaveClass("tcn-cible-tactile");
    expect(file).toHaveAttribute("aria-pressed", "true");
    expect(nonConformes).toHaveAttribute("aria-pressed", "false");
    expect(file.style.background).not.toBe(nonConformes.style.background);
  });
});

describe("ValidationQueue — progression (#490, PROF-9)", () => {
  it("n'affiche pas de compteur tant que rien n'a été traité", () => {
    render(<ValidationQueue participations={[]} selectedId={null} onSelect={vi.fn()} traitees={0} />);
    expect(screen.queryByText(/traité/)).not.toBeInTheDocument();
  });

  it("compte les entrées traitées dans la session", () => {
    render(<ValidationQueue participations={[]} selectedId={null} onSelect={vi.fn()} traitees={7} />);
    expect(screen.getByText("7 traités")).toBeInTheDocument();
  });

  it("accorde le compteur au singulier", () => {
    render(<ValidationQueue participations={[]} selectedId={null} onSelect={vi.fn()} traitees={1} />);
    expect(screen.getByText("1 traité")).toBeInTheDocument();
  });

  it("fait de la file épuisée un état de réussite", () => {
    render(<ValidationQueue participations={[]} selectedId={null} onSelect={vi.fn()} traitees={3} />);
    expect(screen.getByText("File vide, merci !")).toBeInTheDocument();
  });

  it("garde un état vide neutre sur les non conformes", async () => {
    render(<ValidationQueue participations={[]} rejected={[]} selectedId={null} onSelect={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: /Non conformes/ }));
    expect(screen.getByText("Aucun résultat signalé non conforme")).toBeInTheDocument();
    expect(screen.queryByText("File vide, merci !")).not.toBeInTheDocument();
  });
});

it("marks only the entries whose result is already published (#2153)", () => {
  render(
    <ValidationQueue
      participations={[p({ id: 1 }), p({ id: 2 })]}
      publishedMatches={[
        { participation_id: 2, course_id: 7, event_name: "Tri officiel", event_date: null, is_relay: false, includes_athlete: true },
      ]}
      selectedId={null}
      onSelect={vi.fn()}
    />,
  );
  expect(screen.getAllByText("Résultat peut-être déjà publié")).toHaveLength(1);
});
