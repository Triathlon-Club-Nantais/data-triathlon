import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api/client";

const { getSession, refresh } = vi.hoisted(() => ({ getSession: vi.fn(), refresh: vi.fn() }));
vi.mock("@/lib/api/server", () => ({ apiServer: { getSession } }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }), unstable_rethrow: () => {} }));

import BenevolatLayout from "./layout";

const FICHE = { id: 42, nom: "DURAND", prenom: "Camille" };

const session = (permissions: string[], extra: object = {}) => ({
  id: 1,
  email: "membre@exemple.fr",
  display_name: "Membre",
  created_at: "2026-09-01T00:00:00Z",
  permissions,
  roles: [],
  groups: [],
  can_administer: false,
  is_member: true,
  athlete: null,
  athlete_claim: null,
  member_request: null,
  ...extra,
});

let journal: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  vi.clearAllMocks();
  journal = vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => journal.mockRestore());

describe("BenevolatLayout", () => {
  it("invite un anonyme à se connecter, sous le vrai en-tête de la page", async () => {
    getSession.mockResolvedValue(null);

    render(await BenevolatLayout({ children: <p>formulaire</p> }));

    expect(screen.queryByText("formulaire")).not.toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 1, name: "Créditer un athlète pour le quota de saison" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Se connecter" })).toHaveAttribute("href", "/login");
  });

  it("ouvre la page à un adhérent rattaché à sa fiche, sans aucun pouvoir (#1976)", async () => {
    getSession.mockResolvedValue(session([], { athlete: FICHE }));

    render(await BenevolatLayout({ children: <p>formulaire</p> }));

    expect(screen.getByText("formulaire")).toBeInTheDocument();
  });

  it("dit à un adhérent sans fiche comment se rattacher", async () => {
    getSession.mockResolvedValue(session(["courses:write"]));

    render(await BenevolatLayout({ children: <p>formulaire</p> }));

    expect(screen.queryByText("formulaire")).not.toBeInTheDocument();
    expect(screen.getByText(/La déclaration de bénévolat est réservée/)).toBeInTheDocument();
    expect(screen.queryByText(/Recherchez un athlète et décrivez/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Trouvez votre fiche/ })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Se connecter" })).not.toBeInTheDocument();
  });

  it("mène un connecté non adhérent à la demande d'adhésion", async () => {
    getSession.mockResolvedValue(session([], { is_member: false }));

    render(await BenevolatLayout({ children: <p>formulaire</p> }));

    expect(screen.getByRole("link", { name: "Demander à rejoindre le club" })).toBeInTheDocument();
  });

  it.each([
    ["un 503", new ApiError(503, "Service Unavailable")],
    ["une coupure réseau", new TypeError("fetch failed")],
  ])("rend l'écran d'indisponibilité du site sur %s, sans planter", async (_cas, erreur) => {
    getSession.mockRejectedValue(erreur);

    render(await BenevolatLayout({ children: <p>formulaire</p> }));

    expect(screen.queryByText("formulaire")).not.toBeInTheDocument();
    expect(screen.getByText("Cette page n'a pas pu s'afficher")).toBeInTheDocument();
    screen.getByRole("button", { name: "Réessayer" }).click();
    expect(refresh).toHaveBeenCalled();
  });

  it("garde la page ouverte à qui porte pages:preview, même sans fiche", async () => {
    getSession.mockResolvedValue(session(["pages:preview"]));

    render(await BenevolatLayout({ children: <p>formulaire</p> }));

    expect(screen.getByText("formulaire")).toBeInTheDocument();
  });
});
