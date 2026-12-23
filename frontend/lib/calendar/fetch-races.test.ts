import { afterEach, describe, expect, it, vi } from "vitest";
import { fetchRaces } from "./fetch-races";

vi.mock("server-only", () => ({}));

const answer = (body: string, status = 200) => vi.fn().mockResolvedValue(new Response(body, { status }));

describe("fetchRaces", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("caches the feed for an hour, with a timeout and no header of ours", async () => {
    const fetch = answer('{"events":[]}');
    vi.stubGlobal("fetch", fetch);

    expect(await fetchRaces()).toEqual([]);
    const [url, init] = fetch.mock.calls[0];
    expect(url).toBe("https://tcn-calendrier-2027.cldudouyt.workers.dev/api/events");
    expect(init).toEqual({ next: { revalidate: 3600 }, signal: expect.any(AbortSignal) });
  });

  it.each([
    ["a network failure", vi.fn().mockRejectedValue(new TypeError("fetch failed"))],
    ["an error status", answer('{"events":[]}', 503)],
    ["a non JSON body", answer("<html>")],
    ["an unexpected shape", answer("{}")],
  ])("returns null on %s", async (_case, fetch) => {
    vi.spyOn(console, "warn").mockImplementation(() => {});
    vi.stubGlobal("fetch", fetch);

    expect(await fetchRaces()).toBeNull();
  });
});
