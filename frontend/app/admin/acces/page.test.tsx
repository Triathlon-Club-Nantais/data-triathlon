import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

const { useSession } = vi.hoisted(() => ({ useSession: vi.fn() }));
vi.mock("@/lib/queries/auth", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/queries/auth")>()),
  useSession,
}));
vi.mock("@/components/admin/AllowedEmailsTable", () => ({ AllowedEmailsTable: () => <p>adresses</p> }));
vi.mock("@/components/admin/SiteAccessConfig", () => ({ SiteAccessConfig: () => <p>site</p> }));
vi.mock("@/components/admin/BenevoleAccessConfig", () => ({ BenevoleAccessConfig: () => <p>bénévoles</p> }));
vi.mock("@/components/admin/RevokeSessionsCard", () => ({ RevokeSessionsCard: () => <p>sessions</p> }));

import AdminAccesPage from "./page";

const CARTES = ["adresses", "site", "bénévoles", "sessions"];
const cartes = () => CARTES.filter((carte) => screen.queryByText(carte));
const lue = (permissions: string[]) => ({ data: { permissions }, isPending: false, error: null });

describe("AdminAccesPage (#1975)", () => {
  it.each([
    ["allowed_emails:manage", "adresses"],
    ["site_access:manage", "site"],
    ["benevole_access:manage", "bénévoles"],
    ["sessions:revoke", "sessions"],
  ])("shows a holder of %s its card alone", (code, carte) => {
    useSession.mockReturnValue(lue([code]));
    render(<AdminAccesPage />);
    expect(cartes()).toEqual([carte]);
  });

  it("states one refusal when none of the permissions is held", () => {
    useSession.mockReturnValue(lue(["courses:write"]));
    render(<AdminAccesPage />);
    expect(cartes()).toEqual([]);
    expect(screen.getByText("Accès refusé")).toBeInTheDocument();
  });

  it("invites an expired session to sign in again, not to ask for a permission", () => {
    useSession.mockReturnValue({ data: null, isPending: false, error: null });
    render(<AdminAccesPage />);
    expect(screen.getByText("Session expirée")).toBeInTheDocument();
    expect(screen.queryByText("Accès refusé")).not.toBeInTheDocument();
  });

  it("does not turn an unreadable session into a refusal", () => {
    useSession.mockReturnValue({ data: undefined, isPending: false, error: new Error("panne") });
    render(<AdminAccesPage />);
    expect(screen.getByText("Vos pouvoirs n'ont pas pu être lus")).toBeInTheDocument();
    expect(screen.queryByText("Accès refusé")).not.toBeInTheDocument();
  });
});
