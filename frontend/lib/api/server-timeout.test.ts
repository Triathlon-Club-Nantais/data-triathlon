import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("next/headers", () => ({ cookies: async () => ({ getAll: () => [], get: () => undefined }) }));

import { apiServer, SERVER_TIMEOUT_MS } from "./server";

/** Délai maximal des appels serveur (#1915). */
describe("apiServer maximum delay", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it.each([
    ["public read", () => apiServer.getStats()],
    ["session", () => apiServer.getSession()],
    ["permissioned route", () => apiServer.listAthleteSeasonActivity()],
    ["access check", () => apiServer.checkSiteAccess()],
  ])("aborts an unanswered call (%s)", async (_case, call) => {
    const shortSignal = AbortSignal.timeout(5);
    const timeoutSpy = vi.spyOn(AbortSignal, "timeout").mockReturnValue(shortSignal);
    vi.stubGlobal(
      "fetch",
      (_url: string, init: RequestInit) =>
        new Promise((_, reject) => init.signal!.addEventListener("abort", () => reject(init.signal!.reason))),
    );

    await expect(call()).rejects.toMatchObject({ name: "TimeoutError" });
    expect(timeoutSpy).toHaveBeenCalledWith(SERVER_TIMEOUT_MS);
  });
});
