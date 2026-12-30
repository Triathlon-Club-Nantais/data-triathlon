import { beforeEach, describe, expect, it, vi } from "vitest";

const { checkSiteAccess } = vi.hoisted(() => ({ checkSiteAccess: vi.fn() }));
vi.mock("@/lib/api/server", () => ({ apiServer: { checkSiteAccess } }));
vi.mock("@/lib/site-access-login", () => ({ connexionAdherent: async () => null }));
vi.unmock("@/components/site-access/garde-acces");

import { gardePage } from "./garde-acces";

/** Garde de page (#1915) : rien ne s'exécute avant la réponse du contrôle. */
describe("gardePage", () => {
  const page = vi.fn(() => "contenu protégé");
  beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(console, "error").mockImplementation(() => {});
  });

  it("n'exécute pas la page tant que le contrôle n'a pas répondu", async () => {
    let repondre!: (acces: boolean) => void;
    checkSiteAccess.mockReturnValue(new Promise<boolean>((r) => (repondre = r)));
    const rendu = gardePage(page)();
    await new Promise((r) => setTimeout(r, 10));
    expect(page).not.toHaveBeenCalled();
    repondre(true);
    await expect(rendu).resolves.toBe("contenu protégé");
  });

  it("n'exécute jamais la page sur un refus", async () => {
    checkSiteAccess.mockResolvedValue(false);
    await gardePage(page)();
    expect(page).not.toHaveBeenCalled();
  });

  it("lève sur un contrôle hors délai, sans exécuter la page", async () => {
    checkSiteAccess.mockRejectedValue(new DOMException("délai", "TimeoutError"));
    await expect(gardePage(page)()).rejects.toThrow("délai");
    expect(page).not.toHaveBeenCalled();
  });
});
