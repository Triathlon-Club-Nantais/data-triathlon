import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// Data Cache réduit à ce qui compte ici : clé par URL et cookie, purge par tag.
const cache = new Map<string, { tags: string[]; body: string }>();

vi.mock("next/headers", () => ({ cookies: async () => ({ get: () => undefined, getAll: () => [] }) }));
vi.mock("next/cache", () => ({
  revalidateTag: (tag: string) => {
    for (const [key, entry] of cache) if (entry.tags.includes(tag)) cache.delete(key);
  },
}));

import { POST as purgeRoute } from "@/app/cache/courses/route";
import { apiClient } from "./client";
import { COURSE_CACHE_PURGE_PATH } from "./course-cache";
import { apiServer } from "./server";
import { rescrapeEventStream } from "./sse";

let backend: string[] = [];

beforeEach(() => {
  cache.clear();
  backend = [];
  vi.stubGlobal("window", {});
  vi.stubGlobal("fetch", async (url: string, init: RequestInit & { next?: { revalidate?: number; tags?: string[] } } = {}) => {
    if (url === COURSE_CACHE_PURGE_PATH) return purgeRoute();
    if (url.endsWith("/rescrape")) return new Response('data: {"phase":"done"}\n\n');
    const key = `${url} ${JSON.stringify(init.headers)}`;
    const hit = cache.get(key);
    if (hit) return new Response(hit.body);
    if (!init.method) backend.push(url.replace(/^.*\/api\/v1/, ""));
    if (init.next?.revalidate) cache.set(key, { tags: init.next.tags ?? [], body: "{}" });
    return new Response("{}");
  });
});
afterEach(() => vi.unstubAllGlobals());

/** Les trois lectures d'une page de classement. */
async function rankingPage(page: number) {
  await Promise.all([apiServer.getCourse(7, { page }), apiServer.getCourseSummary(7), apiServer.getCourseSources(7)]);
}

describe("course data cache (#2009)", () => {
  it("reads only the ranking again on the following pages", async () => {
    await rankingPage(1);
    expect(backend).toHaveLength(3);
    await rankingPage(2);
    await rankingPage(3);

    expect(backend.slice(3)).toEqual(["/courses/7?page=2", "/courses/7?page=3"]);
  });

  it.each([
    ["a mutation", () => apiClient.saveParticipation({})],
    [
      "a streamed admin action",
      async () => {
        for await (const event of rescrapeEventStream(7)) expect(event.phase).toBe("done");
      },
    ],
  ])("reads fresh summary and sources after %s", async (_label, action) => {
    await rankingPage(1);
    await action();
    backend = [];

    await rankingPage(1);

    expect(backend).toHaveLength(3);
  });
});
