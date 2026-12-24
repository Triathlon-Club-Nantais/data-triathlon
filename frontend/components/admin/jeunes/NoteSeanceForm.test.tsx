import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi, beforeEach } from "vitest";

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

const { updateTrainingSession } = vi.hoisted(() => ({ updateTrainingSession: vi.fn() }));

vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return { ...original, apiClient: { updateTrainingSession } };
});

import { NoteSeanceForm } from "./NoteSeanceForm";

function afficher(props: Partial<React.ComponentProps<typeof NoteSeanceForm>> = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <NoteSeanceForm sessionId={1} note="" peutEcrire {...props} />
    </QueryClientProvider>,
  );
}

describe("NoteSeanceForm", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("affiche la note existante", () => {
    afficher({ note: "Bassin partagé." });

    expect(screen.getByDisplayValue("Bassin partagé.")).toBeInTheDocument();
  });

  it("demande de ne nommer aucun enfant (#1965)", () => {
    afficher();

    expect(screen.getByLabelText(/note de séance/i)).toHaveAccessibleDescription(/ne nommez aucun enfant/i);
  });

  it("follows the server note until something is typed, then again once it is saved (#1900)", async () => {
    updateTrainingSession.mockResolvedValue({});
    const client = new QueryClient();
    const form = (note: string) => (
      <QueryClientProvider client={client}>
        <NoteSeanceForm sessionId={1} note={note} peutEcrire />
      </QueryClientProvider>
    );
    const { rerender } = render(form(""));
    const field = screen.getByLabelText(/note de séance/i);

    rerender(form("Note du collègue"));
    expect(field).toHaveValue("Note du collègue");

    await userEvent.type(field, " et la mienne");
    rerender(form("Autre note"));
    expect(field).toHaveValue("Note du collègue et la mienne");

    await userEvent.click(screen.getByRole("button", { name: /enregistrer/i }));
    expect(updateTrainingSession).toHaveBeenCalledWith(1, { note: "Note du collègue et la mienne" });
    rerender(form("Note du collègue et la mienne"));
    rerender(form("Reprise par le collègue"));
    expect(field).toHaveValue("Reprise par le collègue");
  });

  it("enregistre la note saisie", async () => {
    updateTrainingSession.mockResolvedValue({});

    afficher();
    await userEvent.type(screen.getByLabelText(/note de séance/i), "Bassin partagé.");
    await userEvent.click(screen.getByRole("button", { name: /enregistrer/i }));

    expect(updateTrainingSession).toHaveBeenCalledWith(1, { note: "Bassin partagé." });
  });

  it("n'enregistre pas une soumission vide", async () => {
    afficher();

    // Le bouton est désactivé tant que le champ est vide : rien à cliquer,
    // et une soumission clavier ne déclenche donc pas la mutation.
    expect(screen.getByRole("button", { name: /enregistrer/i })).toBeDisabled();
    expect(updateTrainingSession).not.toHaveBeenCalled();
  });

  it("n'enregistre pas une soumission uniquement faite d'espaces", async () => {
    afficher();

    await userEvent.type(screen.getByLabelText(/note de séance/i), "   ");

    expect(screen.getByRole("button", { name: /enregistrer/i })).toBeDisabled();
  });

  it("efface une note déjà enregistrée", async () => {
    updateTrainingSession.mockResolvedValue({});

    afficher({ note: "Mauvaise séance." });
    await userEvent.clear(screen.getByLabelText(/note de séance/i));
    await userEvent.click(screen.getByRole("button", { name: /enregistrer/i }));

    expect(updateTrainingSession).toHaveBeenCalledWith(1, { note: "" });
  });

  it("n'affiche aucun contrôle d'écriture sans jeunes:write", () => {
    afficher({ peutEcrire: false, note: "Bassin partagé." });

    expect(screen.queryByLabelText(/note de séance/i)).not.toBeInTheDocument();
    expect(screen.getByText("Bassin partagé.")).toBeInTheDocument();
  });

  it("n'affiche rien sans note existante ni pouvoir d'écriture", () => {
    const { container } = afficher({ peutEcrire: false, note: "" });

    expect(container).toBeEmptyDOMElement();
  });

  it("keeps the caret where the text is being corrected (#2050)", async () => {
    afficher();
    const field = screen.getByLabelText<HTMLTextAreaElement>(/note de séance/i);
    await userEvent.type(field, "Bassin partagé");
    expect(screen.getByRole("button", { name: "Enregistrer la note" })).toHaveClass("max-sm:min-h-11");

    await userEvent.type(field, "nord ", { initialSelectionStart: 7, initialSelectionEnd: 7 });

    expect(field).toHaveValue("Bassin nord partagé");
  });

  it("says a kept draft is not saved, and forgets it once saved (#2050)", async () => {
    updateTrainingSession.mockResolvedValue({});
    const client = new QueryClient();
    const form = (note: string) => (
      <QueryClientProvider client={client}>
        <NoteSeanceForm sessionId={1} note={note} peutEcrire />
      </QueryClientProvider>
    );
    const first = render(form(""));
    await userEvent.type(screen.getByLabelText(/note de séance/i), "Note de A");
    first.unmount();
    const second = render(form(""));
    expect(screen.getByText("Note non enregistrée.")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Enregistrer la note" }));
    await waitFor(() => expect(screen.queryByText("Note non enregistrée.")).not.toBeInTheDocument());
    second.unmount();

    // Un collègue a changé la note depuis : le brouillon enregistré ne la masque pas.
    render(form("Note de B"));
    expect(screen.getByLabelText(/note de séance/i)).toHaveValue("Note de B");
  });
});
