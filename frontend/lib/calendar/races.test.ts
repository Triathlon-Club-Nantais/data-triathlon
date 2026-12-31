import { describe, expect, it } from "vitest";
import {
  buildIcs,
  filterRaces,
  foldLine,
  goalCandidates,
  NO_FILTERS,
  parisDay,
  parseFeed,
  raceEventType,
  recentRaces,
  statusLabel,
  upcomingRaces,
} from "./races";

const entry = (over: Record<string, unknown> = {}) => ({
  id: "r1",
  department: "44",
  date: "2027-05-15",
  name: "Triathlon d’Angers",
  formats: "S, M",
  town: "Angers",
  kind: "Triathlon",
  transport: "D",
  journey: "TER direct",
  lastMile: "Bus",
  registrationStatus: "ouvert",
  registrationUrl: "https://example.org/inscription",
  officialUrl: "https://example.org",
  registrationEvidence: "Bouton « S’inscrire » présent",
  lastCheckedAt: "2026-12-18T23:29:00+01:00",
  coords: [47.47, -0.56],
  ...over,
});
const parse = (...entries: unknown[]) => parseFeed({ events: entries })!;
const one = (over: Record<string, unknown> = {}) => parse(entry(over))[0];

describe("parseFeed", () => {
  it("drops an invalid entry and keeps the others", () => {
    const races = parse(entry(), entry({ id: "r2", date: "bientôt" }), null, entry({ id: "r3", name: "" }), entry({ id: "r4", date: "2027-02-31" }), entry({ id: "r5" }));
    expect(races.map((r) => r.id)).toEqual(["r1", "r5"]);
  });

  it("keeps a single entry per id", () => {
    expect(parse(entry(), entry())).toHaveLength(1);
  });

  it.each(["javascript:alert(1)", "http://example.org", "https:example.org"])("refuses the URL %s", (url) => {
    const race = one({ registrationUrl: url, officialUrl: url });
    expect(race.registrationUrl).toBeNull();
    expect(race.status).toBe("non_verifie");
  });

  it("is not a calendar when the shape is wrong or every entry is invalid", () => {
    expect(parseFeed({ error: "boom" })).toBeNull();
    expect(parseFeed("<html>")).toBeNull();
    expect(parseFeed({ events: [{}] })).toBeNull();
    expect(parseFeed({ events: [] })).toEqual([]);
  });
});

describe("registration status", () => {
  it.each(["registrationEvidence", "lastCheckedAt"])("falls back to not verified without %s", (field) => {
    expect(one({ [field]: null }).status).toBe("non_verifie");
  });

  it("falls back to not verified without any https link, and never reads as closed", () => {
    const race = one({ registrationStatus: "ferme", registrationUrl: null, officialUrl: null });
    expect(statusLabel(race)).toBe("Inscriptions non vérifiées");
  });

  it("treats an unknown status as not verified", () => {
    expect(one({ registrationStatus: "peut-être" }).status).toBe("non_verifie");
  });

  it("offers registration only for a verified open one with a registration URL", () => {
    expect(one().registrationUrl).toBe("https://example.org/inscription");
    expect(one({ registrationUrl: null }).registrationUrl).toBeNull();
    expect(one({ registrationStatus: "complet" }).registrationUrl).toBeNull();
    expect(one({ registrationEvidence: null }).registrationUrl).toBeNull();
  });

  it("gives the announced date or period", () => {
    expect(statusLabel(one({ registrationStatus: "annonce", registrationOpenAt: "2027-03-01" }))).toBe("Ouverture le 01/03/2027");
    expect(statusLabel(one({ registrationStatus: "annonce", registrationOpenWindow: "décembre 2026" }))).toBe("Ouverture annoncée : décembre 2026");
    expect(statusLabel(one({ registrationStatus: "annonce" }))).toBe("Ouverture annoncée");
  });

  it("says which formats are full on a partly open race", () => {
    const race = one({ formatAvailability: [{ format: "L", status: "complet" }, { format: "M", status: "ouvert" }] });
    expect(statusLabel(race)).toBe("Ouvert en partie · L complet");
  });
});

describe("dates", () => {
  it("reads the day in Paris, not in UTC", () => {
    expect(parisDay(new Date("2027-05-14T22:30:00Z"))).toBe("2027-05-15");
    expect(parisDay(new Date("2027-01-14T22:30:00Z"))).toBe("2027-01-14");
  });

  it("keeps today's races, drops past ones and sorts by date", () => {
    const races = parse(entry({ id: "later", date: "2027-06-01" }), entry({ id: "past", date: "2027-05-14" }), entry({ id: "today" }));
    expect(upcomingRaces(races, "2027-05-15").map((r) => r.id)).toEqual(["today", "later"]);
  });
});

describe("filterRaces", () => {
  const races = parse(
    entry({ id: "a", name: "Triathlon d’Angers", town: "Angers" }),
    entry({ id: "b", name: "Bike & Run", town: "Saint-Sébastien", department: "85", kind: "Bike & Run", registrationStatus: "non_verifie" }),
  );
  const ids = (over: Partial<typeof NO_FILTERS>) => filterRaces(races, { ...NO_FILTERS, ...over }).map((r) => r.id);

  it("searches name and town without accents nor apostrophe style", () => {
    expect(ids({ query: "sebastien" })).toEqual(["b"]);
    expect(ids({ query: "d'angers" })).toEqual(["a"]);
  });

  it("combines department, discipline and status", () => {
    expect(ids({})).toEqual(["a", "b"]);
    expect(ids({ department: "85" })).toEqual(["b"]);
    expect(ids({ kind: "Triathlon" })).toEqual(["a"]);
    expect(ids({ status: "non_verifie" })).toEqual(["b"]);
    expect(ids({ status: "ouvert", department: "85" })).toEqual([]);
  });
});

describe("ics", () => {
  const ics = buildIcs(parse(entry({ name: "Swim; Run, de\\test", date: "2027-12-31", town: null })), new Date("2026-12-23T10:00:00Z"));

  it("writes all-day events with escaped text and a stable UID", () => {
    expect(ics).toContain("UID:r1@tcn-calendrier-2027\r\n");
    expect(ics).toContain("DTSTAMP:20261223T100000Z\r\n");
    expect(ics).toContain("DTSTART;VALUE=DATE:20271231\r\nDTEND;VALUE=DATE:20280101\r\n");
    expect(ics).toContain("SUMMARY:Swim\\; Run\\, de\\\\test\r\n");
    expect(ics).not.toContain("LOCATION");
    expect(ics.endsWith("END:VCALENDAR\r\n")).toBe(true);
  });

  it("marks a cancelled race as cancelled, and only that one", () => {
    const cancelled = entry({ id: "off", registrationStatus: "annule" });
    const exported = buildIcs(parse(cancelled, entry({ id: "on" })), new Date("2026-12-23T10:00:00Z"));
    const [, off, on] = exported.split("BEGIN:VEVENT");

    expect(off).toContain("\r\nSTATUS:CANCELLED\r\n");
    expect(on).not.toContain("STATUS:");
  });

  it("folds lines at 75 octets without splitting a character", () => {
    const folded = foldLine(`SUMMARY:${"é".repeat(100)}`);
    for (const line of folded.split("\r\n")) expect(new TextEncoder().encode(line).length).toBeLessThanOrEqual(75);
    expect(folded.replace(/\r\n /g, "")).toBe(`SUMMARY:${"é".repeat(100)}`);
  });
});

describe("raceEventType", () => {
  it.each([
    ["Triathlon", "XS Light Open et relais", "triathlon-xs"],
    ["Triathlon", "S support D3, S Open · ½ finale France D3", "triathlon-s"],
    ["Aquathlon", "S Open", "aquathlon-s"],
    ["Bike & Run", "S Open", "bike-run"],
    ["Triathlon", "S, M", null],
    ["Triathlon", "XS Open, Jeunes 1 et 2", null],
    ["Triathlon", "XXL", null],
    ["Triathlon", "", null],
    ["Endurathlon", "Enduro L", null],
    ["Swimrun", "XS", null],
  ])("reads %s « %s » as %s", (kind, formats, expected) => {
    expect(raceEventType({ kind, formats })).toBe(expected);
  });
});

describe("goalCandidates", () => {
  const now = new Date("2026-12-25T12:00:00Z");
  const found = (races: ReturnType<typeof parse>, query = "") => goalCandidates(races, query, now).map((r) => r.id);

  it("keeps the upcoming races of the current season that are not cancelled", () => {
    const races = parse(
      entry({ id: "last-day", date: "2027-08-31" }),
      entry({ id: "next-season", date: "2027-09-01" }),
      entry({ id: "past", date: "2026-12-24" }),
      entry({ id: "cancelled", registrationStatus: "annule" }),
    );
    expect(found(races)).toEqual(["last-day"]);
  });

  it("filters by name, accents aside", () => {
    const races = parse(entry({ id: "s", name: "Triathlon de Sablé" }), entry({ id: "a" }));
    expect(found(races, "sable")).toEqual(["s"]);
  });
});

describe("recentRaces", () => {
  const cancelled = { registrationStatus: "annule" };
  const ids = (today: string, ...entries: unknown[]) => recentRaces(parse(...entries), today).map((r) => r.id);

  it("keeps the fourteen days before today, newest first, without cancelled races", () => {
    expect(
      ids(
        "2027-03-30",
        entry({ id: "tooOld", date: "2027-03-15" }),
        entry({ id: "oldest", date: "2027-03-16" }),
        entry({ id: "yesterday", date: "2027-03-29" }),
        entry({ id: "today", date: "2027-03-30" }),
        entry({ id: "cancelled", date: "2027-03-28", ...cancelled }),
      ),
    ).toEqual(["yesterday", "oldest"]);
  });

  it("keeps six races at most", () => {
    const entries = [1, 2, 3, 4, 5, 6, 7].map((n) => entry({ id: `r${n}`, date: `2027-05-0${n}` }));
    expect(ids("2027-05-10", ...entries)).toEqual(["r7", "r6", "r5", "r4", "r3", "r2"]);
  });
});
