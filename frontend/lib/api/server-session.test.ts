import { describe, expect, it, vi } from "vitest";

// `cache` ne mémoïse que dans le rendu serveur de React : simulé ici.
vi.mock("react", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  cache: <T>(fn: () => T) => {
    let cached: { value: T } | undefined;
    return () => (cached ??= { value: fn() }).value;
  },
}));
vi.mock("next/headers", () => ({ cookies: async () => ({ getAll: () => [], get: () => undefined }) }));

describe("getSession", () => {
  it("reads /auth/me once when the guard and the page both ask (#1915)", async () => {
    const fetchMock = vi.fn(async () => new Response("{}"));
    vi.stubGlobal("fetch", fetchMock);
    // Projet `node` sans isolation : `server.ts` a pu être chargé sans le mock.
    vi.resetModules();
    const { apiServer } = await import("./server");
    await Promise.all([apiServer.getSession(), apiServer.getSession()]);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    // Ce `server.ts` mémoïsé ne doit pas resservir au fichier suivant.
    vi.resetModules();
  });
});
