import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi } from "vitest";
import type { TrainingSession } from "@/lib/types";
import { EntrainementForm } from "./EntrainementForm";

const SEANCE: TrainingSession = {
  id: 1,
  date: "2026-09-20",
  start_time: "18:00:00",
  location: "Base nautique",
  session_type: "Natation",
  note: "",
  participant_count: 0,
  group_ids: [],
  recurrence_id: null,
  detached: false,
  coaches: [],
};

describe("EntrainementForm", () => {
  it("garde ses libellés quand un second formulaire est à l'écran", () => {
    render(
      <>
        <EntrainementForm soumettre={vi.fn()} enCours={false} libelleSoumission="Créer" />
        <EntrainementForm
          entrainement={SEANCE}
          soumettre={vi.fn()}
          enCours={false}
          libelleSoumission="Enregistrer"
        />
      </>,
    );

    const lieux = screen.getAllByLabelText(/^lieu$/i);
    expect(lieux).toHaveLength(2);
    expect(lieux[1]).toHaveValue("Base nautique");
  });

  it("soumet une date seule quand rien d'autre n'est renseigné", async () => {
    const soumettre = vi.fn();
    render(
      <EntrainementForm soumettre={soumettre} enCours={false} libelleSoumission="Créer" />,
    );

    await userEvent.type(screen.getByLabelText(/^date$/i), "2026-09-20");
    await userEvent.click(screen.getByRole("button", { name: /créer/i }));

    expect(soumettre).toHaveBeenCalledWith({
      date: "2026-09-20",
      start_time: null,
      location: null,
      session_type: null,
    });
  });

  it("se sème avec un entraînement existant, prêt à être corrigé", () => {
    render(
      <EntrainementForm
        entrainement={SEANCE}
        soumettre={vi.fn()}
        enCours={false}
        libelleSoumission="Enregistrer"
      />,
    );

    expect(screen.getByLabelText(/^date$/i)).toHaveValue("2026-09-20");
    expect(screen.getByLabelText(/lieu/i)).toHaveValue("Base nautique");
    expect(screen.getByLabelText(/type de séance/i)).toHaveValue("Natation");
  });

  it("pose le lieu sur sa propre ligne de grille hors grande largeur (#1290)", () => {
    render(
      <EntrainementForm
        entrainement={SEANCE}
        soumettre={vi.fn()}
        enCours={false}
        libelleSoumission="Enregistrer"
      />,
    );

    // La fenêtre de séance est étroite : partagé avec trois voisins, le champ
    // tronquait la saisie. Il prend sa propre ligne, hormis en grande largeur.
    const champ = screen.getByLabelText(/^lieu$/i).parentElement;
    expect(champ).toHaveClass("col-span-2");
    expect(screen.getByRole("textbox", { name: /^lieu$/i }).closest("form")).toHaveClass(
      "@container",
    );
  });

  it("désactive la soumission sans date", () => {
    render(<EntrainementForm soumettre={vi.fn()} enCours={false} libelleSoumission="Créer" />);

    expect(screen.getByRole("button", { name: /créer/i })).toBeDisabled();
  });

  it("propose les encadrants, garde celui déjà noté et les soumet (#1957)", async () => {
    const soumettre = vi.fn();
    render(
      <EntrainementForm
        entrainement={{ ...SEANCE, coaches: [{ id: 9, name: "Ancien" }] }}
        soumettre={soumettre}
        enCours={false}
        libelleSoumission="Enregistrer"
        encadrants={[{ id: 7, name: "Camille" }]}
      />,
    );

    expect(screen.getByRole("checkbox", { name: "Ancien" })).toBeChecked();
    await userEvent.click(screen.getByRole("checkbox", { name: "Camille" }));
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));

    expect(soumettre).toHaveBeenCalledWith(expect.objectContaining({ coach_ids: [7, 9] }));
  });

  it.each([
    ["en chargement", false, "Chargement…"],
    ["en erreur", true, "La liste des encadrants n'a pas pu être chargée. Rechargez la page."],
  ])("dit que la liste des encadrants est %s et ne les soumet pas (#1957)", async (_etat, enErreur, message) => {
    const soumettre = vi.fn();
    render(
      <EntrainementForm
        entrainement={SEANCE}
        soumettre={soumettre}
        enCours={false}
        libelleSoumission="Enregistrer"
        encadrantsEnErreur={enErreur}
      />,
    );

    expect(screen.getByRole("group", { name: "Encadrants" })).toHaveTextContent(message);
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
    expect(soumettre).toHaveBeenCalledWith(expect.not.objectContaining({ coach_ids: expect.anything() }));
  });
});
