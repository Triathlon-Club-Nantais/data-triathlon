import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SessionUser } from "@/lib/types";
import { InvitationMonEspace } from "./InvitationMonEspace";

const MEMBRE: SessionUser = {
  id: 1,
  email: "membre@exemple.fr",
  display_name: "Jean Dupont",
  created_at: "2026-08-01T14:54:28Z",
  permissions: [],
  roles: [],
  groups: [],
  can_administer: false,
  is_member: true,
  athlete: null,
  athlete_claim: null,
  member_request: null,
  can_supervise: false,
};

const BOUTON = { name: /Trouvez votre fiche/ };
const ouverture = vi.fn();
const ecouter = (e: Event) => ouverture((e as CustomEvent).detail);

beforeEach(() => {
  const stock = new Map<string, string>();
  Object.defineProperty(window, "localStorage", {
    configurable: true,
    value: {
      getItem: (cle: string) => stock.get(cle) ?? null,
      setItem: (cle: string, valeur: string) => void stock.set(cle, valeur),
      removeItem: (cle: string) => void stock.delete(cle),
    },
  });
  ouverture.mockReset();
  window.addEventListener("tcn-athlete-open-picker", ecouter);
});
afterEach(() => window.removeEventListener("tcn-athlete-open-picker", ecouter));

describe("InvitationMonEspace: opening the record search (#2297)", () => {
  it.each([
    ["Jean Dupont", "Jean Dupont"],
    ["  Jean Gael Dupont ", "Jean Gael Dupont"],
    ["jdupont", ""],
    ["", ""],
  ])("sends the account name %j as %j", async (display_name, attendu) => {
    render(<InvitationMonEspace session={{ ...MEMBRE, display_name }} />);

    await userEvent.click(screen.getByRole("button", BOUTON));

    expect(ouverture).toHaveBeenCalledWith(attendu);
  });

  it("says before any search that the record comes with the first published result", () => {
    render(<InvitationMonEspace session={MEMBRE} />);

    expect(screen.getByText("Pas encore de résultat publié ? Votre fiche apparaîtra avec le premier.")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Continuer avec la fiche/ })).not.toBeInTheDocument();
  });

  it("offers the athlete retained in this browser first, with the search still below", () => {
    window.localStorage.setItem("tcn-athlete", JSON.stringify({ id: 12, prenom: "Jean", nom: "Dupont" }));
    render(<InvitationMonEspace session={MEMBRE} />);

    const lien = screen.getByRole("link", { name: "Continuer avec la fiche de Jean Dupont" });
    expect(lien).toHaveAttribute("href", "/athletes/12");
    expect(lien).toHaveClass("ph-no-capture");
    const bouton = screen.getByRole("button", BOUTON);
    expect(lien.compareDocumentPosition(bouton) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(ouverture).not.toHaveBeenCalled();
  });

  it("does not offer again the record the club has just refused", () => {
    window.localStorage.setItem("tcn-athlete", JSON.stringify({ id: 12, prenom: "Jean", nom: "Dupont" }));
    const athlete_claim = { status: "rejected", athlete: { id: 12, prenom: "Jean", nom: "Dupont" } } as SessionUser["athlete_claim"];
    render(<InvitationMonEspace session={{ ...MEMBRE, athlete_claim }} />);

    expect(screen.queryByRole("link", { name: /Continuer avec la fiche/ })).not.toBeInTheDocument();
  });
});
