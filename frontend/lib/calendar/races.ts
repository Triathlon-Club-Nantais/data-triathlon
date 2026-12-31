import { EVENT_TYPE_OPTIONS } from "@/lib/constants";
import { formatDate } from "@/lib/utils/date";
import { currentSeason, seasonOf } from "@/lib/utils/season";
import { foldAccents } from "@/lib/utils/text";
import { z } from "@/lib/zod";

export const SOURCE_URL = "https://tcn-calendrier-2027.cldudouyt.workers.dev";

export const STATUS_LABELS = {
  ouvert: "Inscriptions ouvertes",
  annonce: "Ouverture annoncée",
  a_confirmer: "Sources contradictoires",
  complet: "Complet",
  ferme: "Inscriptions fermées",
  annule: "Épreuve annulée",
  non_verifie: "Inscriptions non vérifiées",
} as const;
export type RegistrationStatus = keyof typeof STATUS_LABELS;

const ACCESS_LABELS = {
  D: "Train direct",
  C: "Train avec changement",
  M: "Train puis bus ou vélo",
  B: "Car direct",
  L: "Tram, bus ou vélo",
  "?": "Accès à préciser",
} as const;

export const DEPARTMENT_NAMES: Record<string, string> = {
  "44": "Loire-Atlantique",
  "49": "Maine-et-Loire",
  "53": "Mayenne",
  "72": "Sarthe",
  "85": "Vendée",
};

const text = z.string().trim().min(1);
const optionalText = text.nullable().catch(null);
// Ces URL finissent dans un `href` : https explicite ou rien.
const httpsUrl = z.url({ protocol: /^https$/ }).startsWith("https://").nullable().catch(null);
const timestamp = z.union([z.iso.date(), z.iso.datetime({ offset: true })]).nullable().catch(null);

const entrySchema = z.object({
  id: text,
  date: z.iso.date(),
  name: text,
  department: text,
  kind: text,
  formats: z.string(),
  town: optionalText,
  transport: z.enum(["D", "C", "M", "B", "L", "?"]).catch("?"),
  journey: z.string().catch(""),
  lastMile: z.string().catch(""),
  registrationStatus: z
    .enum(["ouvert", "annonce", "a_confirmer", "complet", "ferme", "annule", "non_verifie"])
    .catch("non_verifie"),
  registrationOpenAt: timestamp,
  registrationOpenWindow: optionalText,
  registrationUrl: httpsUrl,
  officialUrl: httpsUrl,
  registrationEvidence: optionalText,
  lastCheckedAt: timestamp,
  formatAvailability: z.array(z.object({ format: text, status: z.string() })).catch([]),
  coords: z.tuple([z.number().min(-90).max(90), z.number().min(-180).max(180)]).nullable().catch(null),
});

/** Only what the screen uses: this is what reaches the browser. */
export type Race = {
  id: string;
  date: string;
  name: string;
  department: string;
  kind: string;
  formats: string;
  town: string | null;
  access: string;
  journey: string;
  lastMile: string;
  status: RegistrationStatus;
  openAt: string | null;
  openWindow: string | null;
  fullFormats: string[];
  lastCheckedAt: string | null;
  registrationUrl: string | null;
  pageUrl: string;
  /** [latitude, longitude] of the town centre. */
  coords: [number, number] | null;
};

function toRace(e: z.infer<typeof entrySchema>): Race {
  // Une affirmation n'est recevable qu'avec une preuve, une date de vérification et un lien https.
  const proven = Boolean(e.registrationEvidence && e.lastCheckedAt && (e.registrationUrl ?? e.officialUrl));
  const status = proven ? e.registrationStatus : "non_verifie";
  return {
    id: e.id,
    date: e.date,
    name: e.name,
    department: e.department,
    kind: e.kind,
    formats: e.formats,
    town: e.town,
    access: ACCESS_LABELS[e.transport],
    journey: e.journey,
    lastMile: e.lastMile,
    status,
    openAt: status === "annonce" ? e.registrationOpenAt : null,
    openWindow: status === "annonce" ? e.registrationOpenWindow : null,
    fullFormats:
      status === "ouvert" ? e.formatAvailability.filter((f) => f.status === "complet").map((f) => f.format) : [],
    lastCheckedAt: e.lastCheckedAt,
    registrationUrl: status === "ouvert" ? e.registrationUrl : null,
    pageUrl: `${SOURCE_URL}/epreuves/${encodeURIComponent(e.id)}/`,
    coords: e.coords,
  };
}

/** `null` when the payload is not a calendar, which is not the same as an empty one. */
export function parseFeed(payload: unknown): Race[] | null {
  const feed = z.object({ events: z.array(z.unknown()) }).safeParse(payload);
  if (!feed.success) return null;
  const races = new Map<string, Race>();
  for (const raw of feed.data.events) {
    const entry = entrySchema.safeParse(raw);
    if (entry.success) races.set(entry.data.id, toRace(entry.data));
  }
  return feed.data.events.length > 0 && races.size === 0 ? null : [...races.values()];
}

/** `YYYY-MM-DD` of an instant, seen from Paris. */
export function parisDay(instant: Date): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Paris" }).format(instant);
}

const frenchDay = (value: string) => formatDate(value.length === 10 ? value : parisDay(new Date(value)));

export function statusLabel(race: Race): string {
  if (race.openAt) return `Ouverture le ${frenchDay(race.openAt)}`;
  if (race.openWindow) return `Ouverture annoncée : ${race.openWindow}`;
  const full = race.fullFormats;
  if (full.length) return `Ouvert en partie · ${full.join(", ")} complet${full.length > 1 ? "s" : ""}`;
  return STATUS_LABELS[race.status];
}

export const checkedLabel = (race: Race) => (race.lastCheckedAt ? `Vérifié le ${frenchDay(race.lastCheckedAt)}` : null);

export function upcomingRaces(races: Race[], today: string): Race[] {
  return races.filter((r) => r.date >= today).sort((a, b) => a.date.localeCompare(b.date) || a.name.localeCompare(b.name, "fr"));
}

/** `YYYY-MM-DD` moved by whole days. */
export function shiftDay(day: string, days: number): string {
  const date = new Date(`${day}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

/** Races of the last two weeks, newest first: six at most. */
export function recentRaces(races: Race[], today: string): Race[] {
  const from = shiftDay(today, -14);
  return races
    .filter((r) => r.date >= from && r.date < today && r.status !== "annule")
    .sort((a, b) => b.date.localeCompare(a.date) || a.name.localeCompare(b.name, "fr"))
    .slice(0, 6);
}

/** An empty string means « no filter ». */
export const NO_FILTERS = { query: "", department: "", kind: "", status: "" };
export type RaceFilters = typeof NO_FILTERS;

export const searchKey = (value: string) => foldAccents(value).replace(/’/g, "'");

export function filterRaces(races: Race[], { query, department, kind, status }: RaceFilters): Race[] {
  const words = searchKey(query).split(/\s+/).filter(Boolean);
  return races.filter((race) => {
    const haystack = searchKey(`${race.name} ${race.town ?? ""}`);
    return (
      words.every((word) => haystack.includes(word)) &&
      (!department || race.department === department) &&
      (!kind || race.kind === kind) &&
      (!status || race.status === status)
    );
  });
}

/** The site's discipline for a race, or `null` unless the feed names a single one. */
export function raceEventType({ kind, formats }: Pick<Race, "kind" | "formats">): string | null {
  const discipline = EVENT_TYPE_OPTIONS.find((o) => o.label.toLowerCase() === kind.toLowerCase())?.value;
  if (!discipline) return null;
  const sizes = EVENT_TYPE_OPTIONS.filter((o) => o.value.startsWith(`${discipline}-`)).map((o) => o.value);
  if (!sizes.length) return discipline;
  const found = formats.split(",").map((part) =>
    // Whole words only: `\b` would read a size in « Séniors ».
    part.split(/[^\p{L}\p{N}'’]+/u).filter((word) => /^(X*[SL]|M)$/.test(word)),
  );
  const named = new Set(found.flat());
  if (named.size !== 1 || found.some((words) => !words.length)) return null;
  const type = `${discipline}-${[...named][0].toLowerCase()}`;
  return sizes.includes(type) ? type : null;
}

/** Races a member can still aim for this season. */
export function goalCandidates(races: Race[], query: string, now: Date): Race[] {
  const season = currentSeason(now);
  const open = upcomingRaces(races, parisDay(now)).filter((r) => r.status !== "annule" && seasonOf(r.date) === season);
  return filterRaces(open, { ...NO_FILTERS, query });
}

const escapeText = (value: string) =>
  value.replace(/\\/g, "\\\\").replace(/;/g, "\\;").replace(/,/g, "\\,").replace(/\r\n|\r|\n/g, "\\n");

/** RFC 5545 folding: 75 octets per line at most, never inside a multi-byte character. */
export function foldLine(line: string): string {
  const encoder = new TextEncoder();
  let out = "";
  let size = 0;
  for (const char of line) {
    const bytes = encoder.encode(char).length;
    if (size + bytes > 75) {
      out += "\r\n ";
      size = 1;
    }
    out += char;
    size += bytes;
  }
  return out;
}

const icsDate = (day: string) => day.replace(/-/g, "");

/** All-day events: the source publishes no start time. UIDs match the source site's own export. */
export function buildIcs(races: Race[], stamp: Date): string {
  const dtstamp = stamp.toISOString().replace(/[-:]|\.\d{3}/g, "");
  const events = races.flatMap((race) => {
    return [
      "BEGIN:VEVENT",
      `UID:${escapeText(race.id)}@tcn-calendrier-2027`,
      `DTSTAMP:${dtstamp}`,
      `DTSTART;VALUE=DATE:${icsDate(race.date)}`,
      `DTEND;VALUE=DATE:${icsDate(shiftDay(race.date, 1))}`,
      `SUMMARY:${escapeText(race.name)}`,
      ...(race.town ? [`LOCATION:${escapeText(race.town)}`] : []),
      `DESCRIPTION:${escapeText(`${race.formats}\nDate à confirmer auprès de l’organisateur.\n${race.pageUrl}`)}`,
      `URL:${race.pageUrl}`,
      ...(race.status === "annule" ? ["STATUS:CANCELLED"] : []),
      "END:VEVENT",
    ];
  });
  const lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//TCN//Calendrier//FR", "CALSCALE:GREGORIAN", ...events, "END:VCALENDAR"];
  return `${lines.map(foldLine).join("\r\n")}\r\n`;
}
