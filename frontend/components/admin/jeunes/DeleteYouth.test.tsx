import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { replace } = vi.hoisted(() => ({ replace: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace }) }));
vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

const { deleteProfile, deleteProfileLogEntry } = vi.hoisted(() => ({
  deleteProfile: vi.fn(),
  deleteProfileLogEntry: vi.fn(),
}));
vi.mock("@/lib/api/client", () => ({ apiClient: { deleteProfile, deleteProfileLogEntry } }));

import { toast } from "sonner";
import { DangerConfirmProvider } from "@/components/admin/DangerConfirm";
import { queryKeys } from "@/lib/queries/keys";
import { DeleteLogEntry } from "./DeleteLogEntry";
import { DeleteProfile } from "./DeleteProfile";

function monter(element: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(queryKeys.profile(7), { id: 7 });
  const rendu = render(
    <QueryClientProvider client={client}>
      <DangerConfirmProvider>{element}</DangerConfirmProvider>
    </QueryClientProvider>,
  );
  return { client, ...rendu };
}

beforeEach(() => {
  vi.clearAllMocks();
  deleteProfile.mockResolvedValue(null);
  deleteProfileLogEntry.mockResolvedValue(null);
});

describe("DeleteProfile", () => {
  it("returns to the list and drops the cached detail once the screen is left", async () => {
    const { client, unmount } = monter(<DeleteProfile profileId={7} name="Alix Martin" notedSessions={0} />);
    await userEvent.click(screen.getByRole("button", { name: "Supprimer le profil" }));
    expect(screen.getByRole("dialog")).toHaveTextContent("Alix Martin");
    await userEvent.click(screen.getByRole("button", { name: "Supprimer définitivement" }));

    await waitFor(() => expect(replace).toHaveBeenCalledWith("/encadrement/jeunes"));
    expect(deleteProfile).toHaveBeenCalledWith(7);
    // Encore en cache tant que la fiche est montée : la retirer la ferait redemander.
    expect(client.getQueryData(queryKeys.profile(7))).toBeDefined();
    unmount();
    expect(client.getQueryData(queryKeys.profile(7))).toBeUndefined();
  });

  it("forgets the roll call note still being written about the deleted youth", async () => {
    const { client } = monter(<DeleteProfile profileId={7} name="Alix Martin" notedSessions={0} />);
    client.setQueryData(queryKeys.appelLocal("notes"), { 7: { texte: "brouillon" }, 8: { texte: "autre" } });
    await userEvent.click(screen.getByRole("button", { name: "Supprimer le profil" }));
    await userEvent.click(screen.getByRole("button", { name: "Supprimer définitivement" }));

    await waitFor(() => expect(replace).toHaveBeenCalled());
    expect(client.getQueryData(queryKeys.appelLocal("notes"))).toEqual({ 8: { texte: "autre" } });
  });

  it("does nothing when the confirmation is dismissed", async () => {
    monter(<DeleteProfile profileId={7} name="Alix Martin" notedSessions={0} />);
    await userEvent.click(screen.getByRole("button", { name: "Supprimer le profil" }));
    await userEvent.click(screen.getByRole("button", { name: "Renoncer" }));

    expect(deleteProfile).not.toHaveBeenCalled();
    expect(replace).not.toHaveBeenCalled();
  });

  it("stays on the profile and says why when the server refuses", async () => {
    deleteProfile.mockRejectedValue(new Error("Refusé."));
    monter(<DeleteProfile profileId={7} name="Alix Martin" notedSessions={0} />);
    await userEvent.click(screen.getByRole("button", { name: "Supprimer le profil" }));
    await userEvent.click(screen.getByRole("button", { name: "Supprimer définitivement" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Refusé."));
    expect(replace).not.toHaveBeenCalled();
  });
});

describe("DeleteLogEntry", () => {
  it("deletes the entry after confirmation", async () => {
    monter(
      <>
        <h2 id="jeune-journal" tabIndex={-1}>
          Journal de bord
        </h2>
        <DeleteLogEntry profileId={7} entryId={3} entryDate="2026-06-01" entryText="Chute à vélo" />
      </>,
    );
    await userEvent.click(screen.getByRole("button", { name: "Supprimer l'entrée du 01/06/2026" }));
    // Deux entrées du même jour : la confirmation cite le texte.
    expect(screen.getByRole("dialog")).toHaveTextContent("Chute à vélo");
    await userEvent.click(screen.getByRole("button", { name: "Supprimer" }));

    await waitFor(() => expect(deleteProfileLogEntry).toHaveBeenCalledWith(7, 3));
    // La ligne disparaît avec son bouton : le focus va au titre du journal.
    await waitFor(() => expect(screen.getByText("Journal de bord")).toHaveFocus());
  });

  it("keeps the entry when the confirmation is dismissed", async () => {
    monter(<DeleteLogEntry profileId={7} entryId={3} entryDate="2026-06-01" entryText="Chute à vélo" />);
    await userEvent.click(screen.getByRole("button", { name: "Supprimer l'entrée du 01/06/2026" }));
    await userEvent.click(screen.getByRole("button", { name: "Renoncer" }));

    expect(deleteProfileLogEntry).not.toHaveBeenCalled();
  });
});
