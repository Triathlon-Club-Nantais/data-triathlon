import { useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

const { addProfileLogEntry, getProfile } = vi.hoisted(() => ({
  addProfileLogEntry: vi.fn(),
  getProfile: vi.fn(),
}));

vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return { ...original, apiClient: { addProfileLogEntry, getProfile } };
});

import { toast } from "sonner";
import { ApiError } from "@/lib/api/client";
import { localToday } from "@/lib/utils/date";
import { useMemoire } from "@/lib/queries/useMemoire";
import { AjouterNoteJeuneDialog } from "./AjouterNoteJeuneDialog";

function WithDraft({ onOpenChange }: { onOpenChange: (open: boolean) => void }) {
  // Le même porteur que l'appel : le cache React Query prévient en différé.
  const [texte, ecrire] = useMemoire<string>(["draft"], "");
  const setTexte = (value: string) => ecrire(() => value);
  const [douteux, setDouteux] = useState<string>();
  const [envoi, ecrireEnvoi] = useMemoire(["sending"], false);
  return (
    <AjouterNoteJeuneDialog
      profileId={42}
      jeuneNom="Alix Martin"
      texte={texte}
      onTexteChange={setTexte}
      envoi={envoi}
      onEnvoi={(value) => ecrireEnvoi(() => value)}
      douteux={douteux}
      onDoute={setDouteux}
      open
      onOpenChange={onOpenChange}
    />
  );
}

function afficher(onOpenChange = vi.fn()) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return {
    onOpenChange,
    ...render(
      <QueryClientProvider client={client}>
        <WithDraft onOpenChange={onOpenChange} />
      </QueryClientProvider>,
    ),
  };
}

describe("AjouterNoteJeuneDialog", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("nomme le jeune dans le titre", () => {
    afficher();

    expect(screen.getByText(/alix martin/i)).toBeInTheDocument();
  });

  it("délègue au journal de bord existant (#867)", async () => {
    addProfileLogEntry.mockResolvedValue({});
    const { onOpenChange } = afficher();

    await userEvent.type(screen.getByLabelText(/^note$/i), "A progressé sur le crawl.");
    await userEvent.click(screen.getByRole("button", { name: /enregistrer/i }));

    expect(addProfileLogEntry).toHaveBeenCalledWith(
      42,
      "A progressé sur le crawl.",
      expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/),
      expect.any(String),
    );
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("date la note du jour local de l'encadrant, pas de celui du serveur", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(2026, 8, 24, 0, 30));
    addProfileLogEntry.mockResolvedValue({});
    afficher();

    await userEvent.type(screen.getByLabelText(/^note$/i), "Séance de nuit.");
    await userEvent.click(screen.getByRole("button", { name: /enregistrer/i }));

    expect(addProfileLogEntry).toHaveBeenCalledWith(42, "Séance de nuit.", "2026-09-24", expect.any(String));
  });

  it("n'enregistre pas une note vide", async () => {
    afficher();

    expect(screen.getByRole("button", { name: /enregistrer/i })).toBeDisabled();
  });

  it("keeps the caret where the text is being corrected (#2087)", async () => {
    afficher();
    const field = screen.getByLabelText<HTMLTextAreaElement>("Note");
    await userEvent.type(field, "Bassin partagé");

    await userEvent.type(field, "nord ", { initialSelectionStart: 7, initialSelectionEnd: 7 });

    expect(field).toHaveValue("Bassin nord partagé");
  });

  it("empties a reopened field once the earlier send succeeds (#2087)", async () => {
    let succeed = () => {};
    addProfileLogEntry.mockReturnValue(new Promise<void>((resolve) => { succeed = () => resolve(); }));
    const client = new QueryClient();
    const dialog = (key: number) => (
      <QueryClientProvider client={client}>
        <WithDraft key={key} onOpenChange={() => {}} />
      </QueryClientProvider>
    );
    const view = render(dialog(1));
    await userEvent.type(screen.getByLabelText("Note"), "Bonne séance");
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
    view.rerender(dialog(2));
    expect(screen.getByLabelText("Note")).toHaveValue("Bonne séance");

    succeed();

    await waitFor(() => expect(screen.getByLabelText("Note")).toHaveValue(""));
  });

  describe("after a lost answer (#2062)", () => {
    const send = async () => userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
    const journal = (...texts: string[]) => ({
      log_entries: texts.map((text, id) => ({ id, text, entry_date: localToday() })),
    });
    const lose = async () => {
      addProfileLogEntry.mockRejectedValueOnce(new ApiError(0, "Erreur réseau"));
      const view = afficher();
      await userEvent.type(screen.getByLabelText("Note"), "Bonne séance");
      await send();
      await waitFor(() => expect(toast.error).toHaveBeenCalled());
      return view;
    };

    it("says the note may already be in the journal", async () => {
      await lose();

      expect(screen.getByRole("alert")).toHaveTextContent(/peut-être déjà au journal/);
    });

    it("does not send again a note the server already has", async () => {
      const { onOpenChange } = await lose();
      getProfile.mockResolvedValue(journal("Bonne séance"));

      await send();

      await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
      expect(addProfileLogEntry).toHaveBeenCalledTimes(1);
    });

    it("sends again a note the server does not have", async () => {
      await lose();
      getProfile.mockResolvedValue(journal("Autre chose"));
      addProfileLogEntry.mockResolvedValue({});

      await send();

      await waitFor(() => expect(addProfileLogEntry).toHaveBeenCalledTimes(2));
    });

    it("writes the same note again on a later day, under a new key (#2115)", async () => {
      vi.useFakeTimers({ toFake: ["Date"] });
      vi.setSystemTime(new Date(2026, 11, 21, 18, 0));
      await lose();
      vi.setSystemTime(new Date(2026, 11, 23, 18, 0));
      getProfile.mockResolvedValue(journal());
      addProfileLogEntry.mockResolvedValue({});

      await send();

      await waitFor(() => expect(addProfileLogEntry).toHaveBeenCalledTimes(2));
      const [first, later] = addProfileLogEntry.mock.calls.map((call) => call[3]);
      expect(later).not.toBe(first);
      vi.useRealTimers();
    });

    it("sends nothing while the journal cannot be read", async () => {
      await lose();
      getProfile.mockRejectedValue(new ApiError(0, "Erreur réseau"));

      await send();

      await waitFor(() => expect(toast.error).toHaveBeenCalledTimes(2));
      expect(addProfileLogEntry).toHaveBeenCalledTimes(1);
      expect(screen.getByLabelText("Note")).toHaveValue("Bonne séance");
    });
  });
});
