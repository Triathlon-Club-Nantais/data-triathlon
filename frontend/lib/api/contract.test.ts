// Every API client method, called against a spy `fetch`, must hit a method and a
// path the backend publishes (#1948). `backend/openapi.json` is kept up to date
// by `backend/tests/test_openapi_contract.py`.
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it, vi } from "vitest";
import { apiClient } from "@/lib/api/client";
import { apiServer } from "@/lib/api/server";
import * as sse from "@/lib/api/sse";

vi.mock("next/headers", () => ({
  cookies: async () => ({ getAll: () => [], get: () => undefined }),
}));

const schema = JSON.parse(
  readFileSync(path.resolve(__dirname, "../../../backend/openapi.json"), "utf-8"),
) as { paths: Record<string, Record<string, unknown>> };

// Every argument is `1` unless a method needs another shape, so a path parameter
// can only ever be `1`: a typo in a literal segment cannot pass for a parameter.
const ARGS: Record<string, unknown[]> = {
  setParticipationTeammates: [1, [1]],
};

function isPublished(method: string, pathname: string): boolean {
  const called = pathname.split("/");
  return Object.entries(schema.paths).some(([template, operations]) => {
    const expected = template.split("/");
    return (
      method.toLowerCase() in operations &&
      expected.length === called.length &&
      expected.every((segment, i) => (segment.startsWith("{") ? called[i] === "1" : segment === called[i]))
    );
  });
}

type AnyFunction = (...args: unknown[]) => unknown;

const METHODS = Object.entries({ apiClient, apiServer, sse }).flatMap(([client, methods]) =>
  Object.entries(methods as Record<string, AnyFunction>).map(
    ([name, method]) => [`${client}.${name}`, name, method] as const,
  ),
);

describe("API clients match the backend contract", () => {
  it.each(METHODS)("%s", async (_label, name, method) => {
    const fetchSpy = vi.fn<typeof fetch>(async () => new Response("{}"));
    vi.stubGlobal("fetch", fetchSpy);

    const result = method(...(ARGS[name] ?? [1, 1, 1]));
    // The SSE clients are async generators: nothing is sent until they are read.
    if (result && typeof result === "object" && Symbol.asyncIterator in result) {
      await (result as AsyncGenerator).next();
    } else {
      await result;
    }

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    const [url, init] = fetchSpy.mock.calls[0];
    const sent = init?.method ?? "GET";
    const { pathname } = new URL(String(url), "http://front");
    expect(isPublished(sent, pathname), `${sent} ${pathname} is not in backend/openapi.json`).toBe(true);
  });
});
