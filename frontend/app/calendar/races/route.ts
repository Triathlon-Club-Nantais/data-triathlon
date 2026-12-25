import { fetchRaces } from "@/lib/calendar/fetch-races";

/** Unguarded on purpose: the feed is public at its source and carries no club data. */
export async function GET(): Promise<Response> {
  const races = await fetchRaces();
  return races ? Response.json(races) : new Response(null, { status: 503 });
}
