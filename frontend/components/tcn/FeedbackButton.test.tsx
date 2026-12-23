import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi } from "vitest";

const { submitFeedback, captureEvent } = vi.hoisted(() => ({
  submitFeedback: vi.fn(),
  captureEvent: vi.fn(),
}));

vi.mock("@/lib/posthog", () => ({ captureEvent }));

vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return { ...original, apiClient: { submitFeedback } };
});

import { FeedbackButton } from "./FeedbackButton";

describe("FeedbackButton", () => {
  it("le bouton flottant est visible", () => {
    render(<FeedbackButton />);

    expect(screen.getByRole("button", { name: /signaler un bug/i })).toBeInTheDocument();
  });

  it("borde la description à 3:1 sur son fond, comme le champ Titre (#1609)", async () => {
    const user = userEvent.setup();
    render(<FeedbackButton />);

    await user.click(screen.getByRole("button", { name: /signaler un bug/i }));

    expect(screen.getByLabelText("Description").getAttribute("style")).toContain("1.5px solid var(--tcn-text-faint)");
  });

  it("bloque la soumission si le titre et la description sont vides", async () => {
    const user = userEvent.setup();
    render(<FeedbackButton />);

    await user.click(screen.getByRole("button", { name: /signaler un bug/i }));
    await user.click(screen.getByRole("button", { name: "Envoyer" }));

    expect(screen.getByText(/obligatoires/i)).toBeInTheDocument();
    expect(submitFeedback).not.toHaveBeenCalled();
  });

  it("announces the validation error and links it to the fields (#930)", async () => {
    const user = userEvent.setup();
    render(<FeedbackButton />);

    await user.click(screen.getByRole("button", { name: /signaler un bug/i }));
    await user.click(screen.getByRole("button", { name: "Envoyer" }));

    const alerte = screen.getByRole("alert");
    expect(alerte).toHaveTextContent(/obligatoires/i);
    expect(alerte.style.color).toBe("var(--tcn-danger-text)");
    for (const champ of [screen.getByLabelText("Titre"), screen.getByLabelText("Description")]) {
      expect(champ).toHaveAttribute("aria-invalid", "true");
      expect(champ).toHaveAttribute("aria-describedby", alerte.id);
    }
  });

  it("marks only the missing field and names it (#930)", async () => {
    const user = userEvent.setup();
    render(<FeedbackButton />);

    await user.click(screen.getByRole("button", { name: /signaler un bug/i }));
    await user.type(screen.getByLabelText("Titre"), "Un titre");
    await user.click(screen.getByRole("button", { name: "Envoyer" }));

    expect(screen.getByRole("alert")).toHaveTextContent("La description est obligatoire.");
    expect(screen.getByLabelText("Titre")).not.toHaveAttribute("aria-invalid");
    expect(screen.getByLabelText("Description")).toHaveAttribute("aria-invalid", "true");
  });

  it("announces a submission error without marking the fields invalid (#930)", async () => {
    submitFeedback.mockRejectedValueOnce(new Error("offline"));
    const user = userEvent.setup();
    render(<FeedbackButton />);

    await user.click(screen.getByRole("button", { name: /signaler un bug/i }));
    await user.type(screen.getByLabelText("Titre"), "Un titre");
    await user.type(screen.getByLabelText("Description"), "Une description.");
    await user.click(screen.getByRole("button", { name: "Envoyer" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Erreur réseau, réessayez.");
    expect(screen.getByLabelText("Titre")).not.toHaveAttribute("aria-invalid");
  });

  it("ne se ferme ni au voile ni à Échap une fois la saisie commencée (#1114)", async () => {
    const user = userEvent.setup();
    render(<FeedbackButton />);

    await user.click(screen.getByRole("button", { name: /signaler un bug/i }));
    await user.type(screen.getByLabelText("Description"), "Un long signalement.");
    await user.click(screen.getByRole("dialog").parentElement as HTMLElement);
    await user.keyboard("{Escape}");

    expect(screen.getByLabelText("Description")).toHaveValue("Un long signalement.");
  });

  it("garde le brouillon d'une fermeture à la réouverture, jusqu'à l'envoi (#1114)", async () => {
    const user = userEvent.setup();
    render(<FeedbackButton />);

    await user.click(screen.getByRole("button", { name: /signaler un bug/i }));
    await user.type(screen.getByLabelText("Titre"), "Brouillon");
    await user.click(screen.getByRole("button", { name: "Fermer" }));
    await user.click(screen.getByRole("button", { name: /signaler un bug/i }));

    expect(screen.getByLabelText("Titre")).toHaveValue("Brouillon");
  });

  it("shows a visible label above each field (#1926)", async () => {
    const user = userEvent.setup();
    render(<FeedbackButton />);
    await user.click(screen.getByRole("button", { name: /signaler un bug/i }));

    for (const label of ["Titre", "Description"]) {
      expect(screen.getByText(label, { selector: "label" })).toBeVisible();
      expect(screen.getByLabelText(label)).not.toHaveAttribute("aria-label");
    }
  });

  it("announces the confirmation from a region that was already there (#1926)", async () => {
    submitFeedback.mockResolvedValue({ id: 1, status: "nouveau" });
    const user = userEvent.setup();
    render(<FeedbackButton />);
    await user.click(screen.getByRole("button", { name: /signaler un bug/i }));
    const status = screen.getByRole("status");
    expect(status).toBeEmptyDOMElement();

    await user.type(screen.getByLabelText("Titre"), "Un titre");
    await user.type(screen.getByLabelText("Description"), "Une description.");
    await user.click(screen.getByRole("button", { name: "Envoyer" }));

    await waitFor(() => expect(status).toHaveTextContent("Signalement envoyé."));
    expect(screen.getByRole("status")).toBe(status);
  });

  it("affiche une confirmation après envoi", async () => {
    submitFeedback.mockResolvedValue({ id: 1, status: "nouveau" });
    const user = userEvent.setup();
    render(<FeedbackButton />);

    await user.click(screen.getByRole("button", { name: /signaler un bug/i }));
    await user.type(screen.getByLabelText("Titre"), "Un titre");
    await user.type(screen.getByLabelText("Description"), "Une description.");
    await user.click(screen.getByRole("button", { name: "Envoyer" }));

    await waitFor(() => {
      expect(screen.getByText(/bien été envoyé/i)).toBeInTheDocument();
    });
    expect(submitFeedback).toHaveBeenCalledWith(
      expect.objectContaining({ type: "bug", title: "Un titre", body: "Une description." }),
    );
    // `feedback_submitted` part du backend, une fois le retour enregistré (#1033).
    expect(captureEvent).not.toHaveBeenCalled();
  });

  it("propose de demander le retrait de ses données, avec ce qu'il faut indiquer (#334)", async () => {
    const user = userEvent.setup();
    submitFeedback.mockResolvedValue({ status: "ok" });
    render(<FeedbackButton />);

    await user.click(screen.getByRole("button", { name: /signaler un bug/i }));
    await user.click(screen.getByRole("radio", { name: "Retrait de mes données" }));

    expect(screen.getByText(/nom, votre prénom.*épreuve.*adresse électronique/i)).toBeInTheDocument();
    expect(screen.getByLabelText("Description")).toHaveAccessibleDescription(/sous un mois/);
    expect(screen.getByText(/sous un mois/i)).toBeInTheDocument();
    await user.type(screen.getByLabelText("Titre"), "Retrait");
    await user.type(screen.getByLabelText("Description"), "DUPONT Jean, Triathlon de Nantes 2026");
    await user.click(screen.getByRole("button", { name: "Envoyer" }));

    await waitFor(() =>
      expect(submitFeedback).toHaveBeenCalledWith(expect.objectContaining({ type: "retrait" })),
    );
  });
});
