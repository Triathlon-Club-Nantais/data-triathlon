import "server-only";
import { parseFeed, SOURCE_URL, type Race } from "./races";

/** Third-party feed: no cookie nor visitor data goes out, hence not `serverFetch`. */
export async function fetchRaces(): Promise<Race[] | null> {
  try {
    const response = await fetch(`${SOURCE_URL}/api/events`, {
      next: { revalidate: 3600 },
      signal: AbortSignal.timeout(5000),
    });
    const races = response.ok ? parseFeed(await response.json()) : null;
    if (!races) console.warn(`Race calendar feed unusable (HTTP ${response.status})`);
    return races;
  } catch (error) {
    console.warn("Race calendar feed unreachable", error);
    return null;
  }
}
