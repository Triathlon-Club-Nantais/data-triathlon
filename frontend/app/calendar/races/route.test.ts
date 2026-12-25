import { describe, expect, it, vi } from "vitest";

const { fetchRaces } = vi.hoisted(() => ({ fetchRaces: vi.fn() }));
vi.mock("@/lib/calendar/fetch-races", () => ({ fetchRaces }));

import { GET } from "./route";

describe("GET /calendar/races", () => {
  it("returns the races of the feed", async () => {
    fetchRaces.mockResolvedValue([{ id: "r1" }]);
    const response = await GET();

    expect(response.status).toBe(200);
    expect(await response.json()).toEqual([{ id: "r1" }]);
  });

  it("answers 503 without a body when the feed is unusable", async () => {
    fetchRaces.mockResolvedValue(null);
    const response = await GET();

    expect(response.status).toBe(503);
    expect(await response.text()).toBe("");
  });
});
