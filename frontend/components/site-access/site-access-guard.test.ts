import { beforeEach, describe, expect, it, vi } from "vitest";

const { checkSiteAccess } = vi.hoisted(() => ({ checkSiteAccess: vi.fn() }));
vi.mock("@/lib/api/server", () => ({ apiServer: { checkSiteAccess } }));
vi.mock("@/lib/site-access-login", () => ({ connexionAdherent: async () => null }));
vi.unmock("@/components/site-access/site-access-guard");

import { guardPage } from "./site-access-guard";

/** Garde de page (#1915) : rien ne s'exécute avant la réponse du contrôle. */
describe("guardPage", () => {
  const page = vi.fn(() => "contenu protégé");
  beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(console, "error").mockImplementation(() => {});
  });

  it("does not run the page before the check answers", async () => {
    let respond!: (granted: boolean) => void;
    checkSiteAccess.mockReturnValue(new Promise<boolean>((resolve) => (respond = resolve)));
    const rendered = guardPage(page)();
    await new Promise((resolve) => setTimeout(resolve, 10));
    expect(page).not.toHaveBeenCalled();
    respond(true);
    await expect(rendered).resolves.toBe("contenu protégé");
  });

  it("never runs the page on a refusal", async () => {
    checkSiteAccess.mockResolvedValue(false);
    await guardPage(page)();
    expect(page).not.toHaveBeenCalled();
  });

  it("throws on a timed out check, without running the page", async () => {
    checkSiteAccess.mockRejectedValue(new DOMException("délai", "TimeoutError"));
    await expect(guardPage(page)()).rejects.toThrow("délai");
    expect(page).not.toHaveBeenCalled();
  });
});
