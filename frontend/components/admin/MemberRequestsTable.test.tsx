import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { MemberRequestReview } from "@/lib/types";

const { getMemberRequests, approveMemberRequest, rejectMemberRequest } = vi.hoisted(() => ({
  getMemberRequests: vi.fn(),
  approveMemberRequest: vi.fn(),
  rejectMemberRequest: vi.fn(),
}));

vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return { ...original, apiClient: { getMemberRequests, approveMemberRequest, rejectMemberRequest } };
});

vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { toast } from "sonner";
import { DangerConfirmProvider } from "./DangerConfirm";
import { confirmerDansLeDialog } from "./__tests__/dangerConfirm";
import { MemberRequestsTable } from "./MemberRequestsTable";

const DEMANDE: MemberRequestReview = {
  id: 7,
  created_at: "2026-10-17T10:00:00Z",
  first_name: "Léa",
  last_name: "Martin",
  birth_date: "1990-03-05",
  phone: "0601020304",
  user: { id: 12, display_name: "Léa M.", email: "lea@exemple.fr" },
};

function afficher() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <DangerConfirmProvider>
        <MemberRequestsTable />
      </DangerConfirmProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  getMemberRequests.mockReset();
  approveMemberRequest.mockReset();
  rejectMemberRequest.mockReset();
});

describe("MemberRequestsTable (#1785)", () => {
  it("lists requests with birth date and phone", async () => {
    getMemberRequests.mockResolvedValue([DEMANDE]);
    afficher();
    expect(await screen.findByText("Léa Martin")).toBeInTheDocument();
    expect(screen.getByText("05/03/1990")).toBeInTheDocument();
    expect(screen.getByText("0601020304")).toBeInTheDocument();
    expect(screen.getByText("lea@exemple.fr")).toBeInTheDocument();
  });

  it("says when birth date and phone are missing", async () => {
    getMemberRequests.mockResolvedValue([{ ...DEMANDE, birth_date: null, phone: null }]);
    afficher();
    expect(await screen.findByText("Non renseignée")).toBeInTheDocument();
    expect(screen.getByText("Non renseigné")).toBeInTheDocument();
  });

  it("approves a request", async () => {
    getMemberRequests.mockResolvedValue([DEMANDE]);
    approveMemberRequest.mockResolvedValue(null);
    afficher();
    await userEvent.click(await screen.findByRole("button", { name: /Valider/ }));
    expect(approveMemberRequest).toHaveBeenCalledWith(7, "2026-10-17T10:00:00Z");
  });

  it("rejects a request only once confirmed, names it and moves the focus to the queue", async () => {
    getMemberRequests.mockResolvedValueOnce([DEMANDE]).mockResolvedValue([]);
    rejectMemberRequest.mockResolvedValue(null);
    afficher();
    await userEvent.click(await screen.findByRole("button", { name: /Refuser/ }));
    expect(await screen.findByText("Refuser la demande de Léa Martin ?")).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toHaveTextContent("30 jours");
    expect(rejectMemberRequest).not.toHaveBeenCalled();

    await confirmerDansLeDialog("Refuser la demande");
    await waitFor(() => expect(rejectMemberRequest).toHaveBeenCalledWith(7, "2026-10-17T10:00:00Z"));
    await screen.findByText("Aucune demande d'adhésion en attente.");
    expect(toast.success).toHaveBeenLastCalledWith("Demande de Léa Martin refusée.");
    expect(screen.getByRole("group", { name: "Demandes d'adhésion en attente" })).toHaveFocus();
  });

  it("leaves the request untouched when the refusal is dropped", async () => {
    getMemberRequests.mockResolvedValue([DEMANDE]);
    afficher();
    await userEvent.click(await screen.findByRole("button", { name: /Refuser/ }));
    await confirmerDansLeDialog("Renoncer");
    expect(rejectMemberRequest).not.toHaveBeenCalled();
    expect(screen.getByText("Léa Martin")).toBeInTheDocument();
  });

  it("says when there is no request", async () => {
    getMemberRequests.mockResolvedValue([]);
    afficher();
    expect(await screen.findByText("Aucune demande d'adhésion en attente.")).toBeInTheDocument();
  });
});

describe("MemberRequestsTable in a narrow container", () => {
  it("keeps the table semantics of the card layout and labels each value", async () => {
    getMemberRequests.mockResolvedValue([DEMANDE]);
    afficher();

    const table = await screen.findByRole("table");
    expect(table).toHaveClass("@max-[52rem]:block");
    expect(table.closest('[class~="@container"]')).not.toBeNull();
    expect(table).toHaveAttribute("role", "table");
    const ligne = screen.getByText("Léa Martin").closest("tr") as HTMLElement;
    expect(ligne).toHaveAttribute("role", "row");
    expect(ligne).toHaveTextContent("Date de naissance : 05/03/1990");
    expect(ligne).toHaveTextContent("Téléphone : 0601020304");
    expect(ligne.querySelector(".sticky")).toBeNull();
    expect(screen.getByText("Demandée le", { selector: "span" })).toHaveClass("@min-[52rem]:hidden");
  });
});
