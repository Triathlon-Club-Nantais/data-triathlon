import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("next/headers", () => ({ cookies: async () => ({ getAll: () => [], get: () => undefined }) }));

import { apiServer, SERVER_TIMEOUT_MS } from "./server";

/** Délai maximal des appels serveur (#1915). */
describe("apiServer : délai maximal", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it.each([
    ["lecture publique", () => apiServer.getStats()],
    ["session", () => apiServer.getSession()],
    ["route à pouvoir", () => apiServer.listAthleteSeasonActivity()],
    ["contrôle d'accès", () => apiServer.checkSiteAccess()],
  ])("abandonne un appel sans réponse (%s)", async (_cas, appeler) => {
    const court = AbortSignal.timeout(5);
    const delai = vi.spyOn(AbortSignal, "timeout").mockReturnValue(court);
    vi.stubGlobal(
      "fetch",
      (_url: string, init: RequestInit) =>
        new Promise((_, rejeter) => init.signal!.addEventListener("abort", () => rejeter(init.signal!.reason))),
    );

    await expect(appeler()).rejects.toMatchObject({ name: "TimeoutError" });
    expect(delai).toHaveBeenCalledWith(SERVER_TIMEOUT_MS);
  });
});
