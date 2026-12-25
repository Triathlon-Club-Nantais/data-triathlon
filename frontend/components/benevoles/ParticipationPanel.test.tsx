import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi, beforeEach } from "vitest";
import type { AthleteBrief, Participation } from "@/lib/types";

const {
  validateParticipationBenevole,
  renameCourseBenevole,
  reassignParticipationBenevole,
  searchAthletesBenevole,
  updateParticipationFieldsBenevole,
  rejectParticipationBenevole,
  unrejectParticipationBenevole,
} = vi.hoisted(() => ({
  validateParticipationBenevole: vi.fn(),
  renameCourseBenevole: vi.fn(),
  reassignParticipationBenevole: vi.fn(),
  searchAthletesBenevole: vi.fn(),
  updateParticipationFieldsBenevole: vi.fn(),
  rejectParticipationBenevole: vi.fn(),
  unrejectParticipationBenevole: vi.fn(),
}));

vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return {
    ...original,
    apiClient: {
      validateParticipationBenevole,
      renameCourseBenevole,
      reassignParticipationBenevole,
      searchAthletesBenevole,
      updateParticipationFieldsBenevole,
      rejectParticipationBenevole,
      unrejectParticipationBenevole,
    },
  };
});

import { ApiError } from "@/lib/api/client";
import { ParticipationPanel } from "./ParticipationPanel";

const ATHLETE: AthleteBrief = { id: 1, nom: "HERRMANN", prenom: "Mathieu", gender: "M", club: "TCN" };
const AUTRE: AthleteBrief = { id: 2, nom: "KERMARREC", prenom: "Hadrien", gender: "M", club: "TCN" };

function participation(over: Partial<Participation> = {}): Participation {
  return {
    id: 10,
    athlete: ATHLETE,
    course: {
      id: 99,
      name: "Triathlon de Nantes",
      event_date: "2026-06-14",
      event_type: "triathlon",
      provider: "njuko",
      source_url: "https://example.test/r",
      is_relay: false,
    },
    club: "TCN",
    is_tcn: true,
    category: "V2 M",
    bib_number: "412",
    rank_overall: 37,
    rank_category: null,
    rank_gender: null,
    total_time: "02:14:53",
    status: "finisher",
    is_relay: false,
    splits: null,
    created_at: null,
    is_pending_validation: true,
    evidence_url: "https://example.test/resultats",
    ...over,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("ParticipationPanel — lecture", () => {
  it("affiche l'athlète, l'épreuve, le temps et le lien de la pièce justificative", () => {
    render(<ParticipationPanel participation={participation()} onChanged={vi.fn()} />);
    expect(screen.getByText("Mathieu HERRMANN")).toBeInTheDocument();
    expect(screen.getByText(/Triathlon de Nantes/)).toBeInTheDocument();
    expect(screen.getByText("02:14:53")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Lien vers les résultats/ })).toHaveAttribute(
      "href",
      "https://example.test/resultats",
    );
  });

  it("rend les temps intermédiaires en libellés français, dans l'ordre de la discipline (#1180)", () => {
    render(
      <ParticipationPanel
        participation={participation({
          course: { ...participation().course, event_type: "triathlon-m" },
          splits: { swim: "00:25:10", t1: "00:01:30", bike: "01:05:00", t2: "00:01:00", run: "00:42:13" },
        })}
        onChanged={vi.fn()}
      />,
    );
    expect(screen.getByText(/Natation/)).toBeInTheDocument();
    expect(screen.getByText(/Vélo/)).toBeInTheDocument();
    expect(screen.queryByText(/^swim/)).not.toBeInTheDocument();
    expect(screen.queryByText(/^bike/)).not.toBeInTheDocument();
    expect(screen.queryByText(/^run/)).not.toBeInTheDocument();
  });

  it("situe l'épreuve par sa date et son format, pour distinguer deux éditions", () => {
    const course = { ...participation().course, event_type: "triathlon-m" };
    const { rerender } = render(
      <ParticipationPanel participation={participation({ course })} onChanged={vi.fn()} />,
    );
    expect(screen.getByText("14/06/2026 · Triathlon M")).toBeInTheDocument();

    rerender(
      <ParticipationPanel
        participation={participation({ course: { ...course, event_date: null } })}
        onChanged={vi.fn()}
      />,
    );
    expect(screen.getByText("Date inconnue · Triathlon M")).toBeInTheDocument();
  });

  it("n'affiche aucun lien si evidence_url est absent", () => {
    render(<ParticipationPanel participation={participation({ evidence_url: null })} onChanged={vi.fn()} />);
    expect(screen.queryByRole("link", { name: /Lien vers les résultats/ })).not.toBeInTheDocument();
  });

  it("distingue un résultat collectif par son nom d'équipe", () => {
    render(
      <ParticipationPanel participation={participation({ team_name: "Les Requins" })} onChanged={vi.fn()} />,
    );
    expect(screen.getByText("Les Requins")).toBeInTheDocument();
  });
});

describe("ParticipationPanel — barre d'action", () => {
  it("colle au-dessus du bandeau de consentement à partir de lg (#1873)", () => {
    render(<ParticipationPanel participation={participation()} onChanged={vi.fn()} />);
    const barre = screen.getByRole("button", { name: "Valider ce résultat" }).parentElement!;
    expect(barre).toHaveClass("bottom-0", "lg:bottom-[var(--tcn-consent-height,0px)]");
    expect(barre.style.bottom).toBe("");
  });
});

describe("ParticipationPanel — enregistrement unique", () => {
  it("n'offre qu'un seul bouton d'enregistrement, et seulement sur un brouillon modifié", async () => {
    render(<ParticipationPanel participation={participation()} onChanged={vi.fn()} />);
    expect(screen.queryByRole("button", { name: "Enregistrer" })).not.toBeInTheDocument();

    await userEvent.type(screen.getByLabelText(/Dossard/), "3");
    expect(screen.queryByRole("button", { name: /Enregistrer le nom/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Enregistrer les modifications/ })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Enregistrer" })).toBeInTheDocument();
  });

  it("signale les modifications non enregistrées dès la première frappe", async () => {
    render(<ParticipationPanel participation={participation()} onChanged={vi.fn()} />);
    expect(screen.queryByText(/Modifications non enregistrées/)).not.toBeInTheDocument();

    await userEvent.type(screen.getByLabelText(/Dossard/), "3");

    expect(screen.getByText(/Modifications non enregistrées/)).toBeInTheDocument();
  });

  it("enregistre le nom d'épreuve et les champs en un seul geste", async () => {
    renameCourseBenevole.mockResolvedValue({ ...participation().course, name: "Triathlon de Nantes 2026" });
    updateParticipationFieldsBenevole.mockResolvedValue(participation({ bib_number: "4123" }));
    render(<ParticipationPanel participation={participation()} onChanged={vi.fn()} />);

    await userEvent.type(screen.getByLabelText(/Nom de l'épreuve/), " 2026");
    await userEvent.type(screen.getByLabelText(/Dossard/), "3");
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));

    await waitFor(() => expect(renameCourseBenevole).toHaveBeenCalledWith(99, "Triathlon de Nantes 2026"));
    expect(updateParticipationFieldsBenevole).toHaveBeenCalledWith(10, { bib_number: "4123" });
  });

  it("rend le focus à « Valider ce résultat » quand « Enregistrer » disparaît après un succès", async () => {
    updateParticipationFieldsBenevole.mockResolvedValue(participation({ bib_number: "4123" }));
    render(<ParticipationPanel participation={participation()} onChanged={vi.fn()} />);

    await userEvent.type(screen.getByLabelText(/Dossard/), "3");
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));

    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "Enregistrer" })).not.toBeInTheDocument(),
    );
    expect(screen.getByRole("button", { name: "Valider ce résultat" })).toHaveFocus();
  });

  it("valide en enregistrant d'abord le dossard saisi", async () => {
    updateParticipationFieldsBenevole.mockResolvedValue(participation({ bib_number: "4123" }));
    validateParticipationBenevole.mockResolvedValue(
      participation({ bib_number: "4123", is_pending_validation: false }),
    );
    const onChanged = vi.fn();
    render(<ParticipationPanel participation={participation()} onChanged={onChanged} />);

    await userEvent.type(screen.getByLabelText(/Dossard/), "3");
    await userEvent.click(screen.getByRole("button", { name: /Valider ce résultat/ }));

    await waitFor(() => expect(validateParticipationBenevole).toHaveBeenCalledWith(10));
    expect(updateParticipationFieldsBenevole).toHaveBeenCalledWith(10, { bib_number: "4123" });
  });

  it("réattribue au moment de l'enregistrement, pas au clic sur le résultat", async () => {
    searchAthletesBenevole.mockResolvedValue([AUTRE]);
    reassignParticipationBenevole.mockResolvedValue(participation({ athlete: AUTRE }));
    render(<ParticipationPanel participation={participation()} onChanged={vi.fn()} />);

    await userEvent.type(screen.getByLabelText(/Réattribuer/), "Kerm");
    await waitFor(() => expect(screen.getByText(/Hadrien KERMARREC/)).toBeInTheDocument());
    await userEvent.click(screen.getByText(/Hadrien KERMARREC/));
    expect(reassignParticipationBenevole).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
    await waitFor(() => expect(reassignParticipationBenevole).toHaveBeenCalledWith(10, 2));
  });

  it("valide un brouillon propre sans rien modifier au préalable", async () => {
    const validee = participation({ is_pending_validation: false });
    validateParticipationBenevole.mockResolvedValue(validee);
    const onChanged = vi.fn();
    render(<ParticipationPanel participation={participation()} onChanged={onChanged} />);

    await userEvent.click(screen.getByRole("button", { name: /Valider ce résultat/ }));

    await waitFor(() => expect(validateParticipationBenevole).toHaveBeenCalledWith(10));
    expect(onChanged).toHaveBeenCalledWith(validee);
    expect(updateParticipationFieldsBenevole).not.toHaveBeenCalled();
    expect(renameCourseBenevole).not.toHaveBeenCalled();
  });

  it("affiche « Validation… », pas « Enregistrement… », en validant un brouillon propre", async () => {
    // Le geste le plus fréquent de l'écran — valider une entrée non
    // modifiée — n'enregistre rien : seul l'appel de validation tourne. Avant
    // #490 (revue de branche finale), le bouton affichait quand même
    // « Enregistrement… » pendant cet appel.
    let resoudre!: (p: Participation) => void;
    validateParticipationBenevole.mockReturnValue(
      new Promise<Participation>((resolve) => {
        resoudre = resolve;
      }),
    );
    render(<ParticipationPanel participation={participation()} onChanged={vi.fn()} />);

    await userEvent.click(screen.getByRole("button", { name: /Valider ce résultat/ }));

    expect(await screen.findByRole("button", { name: "Validation…" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Enregistrement…" })).not.toBeInTheDocument();

    resoudre(participation({ is_pending_validation: false }));
    await waitFor(() => expect(validateParticipationBenevole).toHaveBeenCalled());
  });

  it("ne fait pas dire « Enregistrement… » au bouton primaire en cliquant sur « Enregistrer » (#490, revue UI/UX, item 5)", async () => {
    // Avant #490 (revue UI/UX), le ternaire du bouton primaire lisait
    // `enCours` avant `validationEnCours` : `enregistrer()` pose `enCours`
    // sans toucher `validationEnCours`, donc cliquer sur « Enregistrer »
    // faisait passer le bouton primaire — jamais pressé — à
    // « Enregistrement… », pendant que le bouton réellement pressé restait
    // muet sur son propre état et se contentait de griser.
    let resoudre!: (p: Participation) => void;
    updateParticipationFieldsBenevole.mockReturnValue(
      new Promise<Participation>((resolve) => {
        resoudre = resolve;
      }),
    );
    render(<ParticipationPanel participation={participation()} onChanged={vi.fn()} />);

    await userEvent.type(screen.getByLabelText(/Dossard/), "3");
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));

    expect(await screen.findByRole("button", { name: "Enregistrement…" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Valider ce résultat" })).toBeInTheDocument();

    resoudre(participation({ bib_number: "4123" }));
    await waitFor(() => expect(updateParticipationFieldsBenevole).toHaveBeenCalled());
  });
});

describe("ParticipationPanel — erreurs", () => {
  it("nomme l'étape en échec dans une zone d'erreur unique", async () => {
    updateParticipationFieldsBenevole.mockRejectedValue(new ApiError(409, "Ce dossard est déjà pris."));
    render(<ParticipationPanel participation={participation()} onChanged={vi.fn()} />);

    await userEvent.type(screen.getByLabelText(/Dossard/), "3");
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));

    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent(
        "Les champs n'ont pas pu être enregistrés : Ce dossard est déjà pris.",
      ),
    );
    expect(screen.getAllByRole("alert")).toHaveLength(1);
  });

  it("signale une collision de renommage en français", async () => {
    renameCourseBenevole.mockRejectedValue(new ApiError(409, "Une autre épreuve porte déjà ce nom."));
    render(<ParticipationPanel participation={participation()} onChanged={vi.fn()} />);

    await userEvent.type(screen.getByLabelText(/Nom de l'épreuve/), " 2026");
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));

    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent("Une autre épreuve porte déjà ce nom."),
    );
  });

  it("signale un conflit de réattribution en français", async () => {
    searchAthletesBenevole.mockResolvedValue([AUTRE]);
    reassignParticipationBenevole.mockRejectedValue(
      new ApiError(409, "Cet athlète a déjà un résultat sur cette épreuve."),
    );
    render(<ParticipationPanel participation={participation()} onChanged={vi.fn()} />);

    await userEvent.type(screen.getByLabelText(/Réattribuer/), "Kerm");
    await waitFor(() => expect(screen.getByText(/Hadrien KERMARREC/)).toBeInTheDocument());
    await userEvent.click(screen.getByText(/Hadrien KERMARREC/));
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));

    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent(
        "Cet athlète a déjà un résultat sur cette épreuve.",
      ),
    );
  });

  it("prévient le parent d'une session expirée plutôt que d'afficher une erreur générique", async () => {
    updateParticipationFieldsBenevole.mockRejectedValue(new ApiError(401, "non autorisé"));
    const onSessionExpired = vi.fn();
    render(
      <ParticipationPanel
        participation={participation()}
        onChanged={vi.fn()}
        onSessionExpired={onSessionExpired}
      />,
    );

    await userEvent.type(screen.getByLabelText(/Dossard/), "3");
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));

    await waitFor(() => expect(onSessionExpired).toHaveBeenCalled());
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("ne montre jamais deux erreurs à la fois quand un rejet échoue après un enregistrement en échec", async () => {
    updateParticipationFieldsBenevole.mockRejectedValue(new ApiError(409, "Ce dossard est déjà pris."));
    render(<ParticipationPanel participation={participation()} onChanged={vi.fn()} />);

    await userEvent.type(screen.getByLabelText(/Dossard/), "3");
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent(
        "Les champs n'ont pas pu être enregistrés : Ce dossard est déjà pris.",
      ),
    );

    rejectParticipationBenevole.mockRejectedValue(new ApiError(409, "Ce signalement n'a pas pu être enregistré."));
    await userEvent.click(screen.getByRole("button", { name: /Signaler non conforme/ }));
    await userEvent.click(screen.getByRole("button", { name: /Confirmer/ }));

    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent("Ce signalement n'a pas pu être enregistré."),
    );
    expect(screen.getAllByRole("alert")).toHaveLength(1);
  });
});

describe("ParticipationPanel — rejet", () => {
  it("signale non conforme après confirmation et propage le résultat au parent", async () => {
    const rejetee = participation({ is_rejected: true });
    rejectParticipationBenevole.mockResolvedValue(rejetee);
    const onChanged = vi.fn();
    render(<ParticipationPanel participation={participation()} onChanged={onChanged} />);

    await userEvent.click(screen.getByRole("button", { name: /Signaler non conforme/ }));
    await userEvent.click(screen.getByRole("button", { name: /Confirmer/ }));

    await waitFor(() => expect(rejectParticipationBenevole).toHaveBeenCalledWith(10));
    expect(onChanged).toHaveBeenCalledWith(rejetee);
  });

  it("amène la confirmation du signalement au centre, hors de la barre collante", async () => {
    const scrollIntoView = vi.fn();
    const original = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = scrollIntoView;
    try {
      render(<ParticipationPanel participation={participation()} onChanged={vi.fn()} />);
      await userEvent.click(screen.getByRole("button", { name: "Signaler non conforme" }));

      expect(scrollIntoView).toHaveBeenCalledWith({ block: "center" });
      expect(scrollIntoView.mock.contexts[0]).toContainElement(screen.getByRole("button", { name: "Revenir" }));
    } finally {
      Element.prototype.scrollIntoView = original;
    }
  });

  it("sort « Signaler non conforme » de la barre collante", () => {
    render(<ParticipationPanel participation={participation()} onChanged={vi.fn()} />);

    const barre = screen.getByRole("button", { name: "Valider ce résultat" }).parentElement!;
    expect(barre).toHaveStyle({ position: "sticky" });
    expect(barre).not.toContainElement(screen.getByRole("button", { name: "Signaler non conforme" }));
  });

  it("n'appelle rien si le signalement n'est pas confirmé", async () => {
    render(<ParticipationPanel participation={participation()} onChanged={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: /Signaler non conforme/ }));
    expect(rejectParticipationBenevole).not.toHaveBeenCalled();
  });

  it("avertit que les modifications seront perdues avant de confirmer un rejet sur un brouillon sale", async () => {
    // `agirSurLeRejet("rejeter")` n'enregistre rien et ne vérifie pas `sale` :
    // sans cet avertissement, une saisie en cours partait en silence au rejet
    // — le même défaut que #490 (PROF-10) ferme côté validation (#490, revue
    // de branche finale).
    render(<ParticipationPanel participation={participation()} onChanged={vi.fn()} />);

    await userEvent.type(screen.getByLabelText(/Dossard/), "3");
    await userEvent.click(screen.getByRole("button", { name: /Signaler non conforme/ }));

    expect(screen.getByText(/Les modifications non enregistrées seront perdues/)).toBeInTheDocument();
  });

  it("n'avertit pas d'une perte de saisie sur un brouillon propre", async () => {
    render(<ParticipationPanel participation={participation()} onChanged={vi.fn()} />);

    await userEvent.click(screen.getByRole("button", { name: /Signaler non conforme/ }));

    expect(screen.queryByText(/Les modifications non enregistrées seront perdues/)).not.toBeInTheDocument();
  });

  it("laisse une entrée rejetée en lecture seule", () => {
    render(
      <ParticipationPanel participation={participation({ is_rejected: true })} onChanged={vi.fn()} />,
    );
    expect(screen.queryByLabelText(/Dossard/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Enregistrer" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Valider ce résultat/ })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Lever le signalement/ })).toBeInTheDocument();
  });

  it("rouvre l'édition une fois le rejet annulé", () => {
    render(
      <ParticipationPanel participation={participation({ is_rejected: false })} onChanged={vi.fn()} />,
    );
    expect(screen.getByLabelText(/Dossard/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Valider ce résultat/ })).toBeInTheDocument();
  });

  it("propage la réouverture au parent une fois le rejet annulé", async () => {
    const reouverte = participation({ is_rejected: false });
    unrejectParticipationBenevole.mockResolvedValue(reouverte);
    const onChanged = vi.fn();
    render(
      <ParticipationPanel participation={participation({ is_rejected: true })} onChanged={onChanged} />,
    );

    await userEvent.click(screen.getByRole("button", { name: /Lever le signalement/ }));

    await waitFor(() => expect(unrejectParticipationBenevole).toHaveBeenCalledWith(10));
    expect(onChanged).toHaveBeenCalledWith(reouverte);
  });

  it("garde un seul vocabulaire — « non conforme »/« signalement », jamais « rejet » (#490, revue UI/UX, item 7)", () => {
    render(
      <ParticipationPanel participation={participation({ is_rejected: true })} onChanged={vi.fn()} />,
    );

    expect(screen.getByText("Levez d'abord le signalement pour modifier ce résultat.")).toBeInTheDocument();
    expect(screen.queryByText(/rejet/i)).not.toBeInTheDocument();
  });

  it("nomme le geste de confirmation, pas une question, et distingue son bouton frère (#490, revue UI/UX, item 7)", async () => {
    render(<ParticipationPanel participation={participation()} onChanged={vi.fn()} />);

    await userEvent.click(screen.getByRole("button", { name: /Signaler non conforme/ }));

    expect(screen.getByRole("button", { name: "Confirmer le signalement" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Revenir" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Confirmer ?" })).not.toBeInTheDocument();
    expect(screen.queryByText(/rejet/i)).not.toBeInTheDocument();
  });

  it("empile la ligne de confirmation du signalement plutôt que de la mettre en flex (#490, revue UI/UX, item 6)", async () => {
    // À 360 px de large, deux pistes `flex: 1` n'ont que 69 px de glyphes pour
    // « Confirmer le signalement » et « Signalement… », et `.tcn-btn` interdit
    // le retour à la ligne : la feuille gagnait un défilement horizontal
    // exactement en confirmant un signalement.
    render(<ParticipationPanel participation={participation()} onChanged={vi.fn()} />);

    await userEvent.click(screen.getByRole("button", { name: /Signaler non conforme/ }));

    const confirmer = screen.getByRole("button", { name: "Confirmer le signalement" });
    const revenir = screen.getByRole("button", { name: "Revenir" });
    const ligne = confirmer.parentElement;
    expect(ligne).toBe(revenir.parentElement);
    expect(ligne).toHaveStyle({ flexDirection: "column" });
    expect(confirmer).toHaveStyle({ width: "100%" });
  });

  it("cerne « Signaler non conforme » d'une bordure lisible (WCAG 1.4.11, #490, revue UI/UX, item 3)", () => {
    // `--tcn-danger-border` (#f2c2ad sur blanc) ne vaut que 1,60:1 — sous le
    // seuil de 3:1 pour un contour de composant. `--tcn-danger-text`
    // (#c04008) vaut 5,28:1.
    render(<ParticipationPanel participation={participation()} onChanged={vi.fn()} />);

    // `toHaveStyle` passe par `getComputedStyle`, dont l'implémentation
    // simplifiée de jsdom résout `border-color: var(...)` à la couleur
    // initiale (transparent) plutôt que d'échoir la chaîne brute — au
    // contraire de `color`, qu'elle recopie telle quelle. La propriété
    // `style` de l'élément, elle, porte la valeur non résolue que React y a
    // posée.
    const signaler = screen.getByRole("button", { name: /Signaler non conforme/ });
    expect(signaler.style.borderColor).toBe("var(--tcn-danger-text)");
  });
});

describe("ParticipationPanel — remontée de l'état sale", () => {
  it("prévient le parent quand le brouillon devient sale", async () => {
    const onBrouillonSale = vi.fn();
    render(
      <ParticipationPanel
        participation={participation()}
        onChanged={vi.fn()}
        onBrouillonSale={onBrouillonSale}
      />,
    );

    await userEvent.type(screen.getByLabelText(/Dossard/), "3");

    await waitFor(() => expect(onBrouillonSale).toHaveBeenLastCalledWith(true));
  });
});

describe("ParticipationPanel, already published result (#2153)", () => {
  const match = {
    participation_id: 10,
    course_id: 7,
    event_name: "Triathlon officiel",
    event_date: "2026-07-11",
    is_relay: true,
    includes_athlete: true,
  };

  it("links to the published event and warns about counting the result twice", () => {
    render(<ParticipationPanel participation={participation()} publishedMatch={match} onChanged={vi.fn()} />);

    expect(screen.getByRole("link", { name: "Triathlon officiel (Relais) (nouvel onglet)" })).toHaveAttribute("href", "/courses/7");
    expect(screen.getByText(/compterait le résultat deux fois/)).toBeInTheDocument();
  });

  it("says when the published result belongs to another profile", () => {
    render(
      <ParticipationPanel
        participation={participation()}
        publishedMatch={{ ...match, includes_athlete: false }}
        onChanged={vi.fn()}
      />,
    );

    expect(screen.getByText(/au nom d'une autre fiche/)).toBeInTheDocument();
  });

  it("shows nothing without a match", () => {
    render(<ParticipationPanel participation={participation()} onChanged={vi.fn()} />);

    expect(screen.queryByText("Résultat peut-être déjà publié")).not.toBeInTheDocument();
  });
});
