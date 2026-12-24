// Rapprochement d'un résultat avec l'édition précédente (#1956). Sans série d'épreuves
// en base, seul un nom identique fait foi : au moindre doute, rien n'est rapproché.
import type { Participation } from "@/lib/types";
import { countsAsPerformance } from "@/lib/utils/best-times";
import { formatToken } from "@/lib/utils/format";
import { foldAccents } from "@/lib/utils/text";

const ROMAN = "(?!vie\\b)(?=[ivx])x{0,3}(?:ix|iv|v?i{0,3})";
const ORDINAL = `(?:\\d{1,3} ?(?:eme|ere|er|re|nde|nd|e)|${ROMAN}(?:eme|er|e))`;
const NUMBER = `(?:${ORDINAL}|\\d{1,3}|${ROMAN})`;
const MONTH = "(?:janvier|fevrier|mars|avril|mai|juin|juillet|aout|septembre|octobre|novembre|decembre)";

// Un ordinal suivi d'un de ces mots numérote une manche, pas une édition.
const SERIES = "(?:manche|etape|course|round|tour|journee|acte|epreuve|jour)s?";

/**
 * Nom d'épreuve sans son année ni son numéro d'édition, `null` s'il n'en reste rien.
 * Seule l'année de l'épreuve est retirée, et un ordinal isolé ne l'est qu'en tête
 * ou détaché en fin : « 10 km », « 70.3 » ou « 13e arrondissement » font partie du nom.
 */
export function editionKey(name: string, eventDate: string): string | null {
  const year = eventDate.slice(0, 4);
  const stripped = foldAccents(name)
    .replace(/[–—]/g, "-")
    .replace(/\s+/g, " ")
    .trim()
    .replace(new RegExp(`\\b${year}\\b(?! ?k?m\\b)`, "g"), " ")
    .replace(new RegExp(`\\b(?:${ORDINAL}|${ROMAN}) ?edition\\b`, "g"), " ")
    .replace(new RegExp(`\\bedition ?(?:n° ?|# ?)?${NUMBER}\\b(?! ?k?m\\b)`, "g"), " ")
    .replace(/\bedition\b/g, " ")
    .trim()
    .replace(new RegExp(`^(?:(?:le|la|les) )?${ORDINAL}\\b(?! ?(?:${MONTH}|${SERIES})\\b)`), " ")
    .replace(new RegExp(`(?<!\\b${SERIES} *)(?: -|\\() ?${ORDINAL} ?\\)? *$`), " ");
  const key = stripped
    .replace(/[^a-z0-9.]+|(?<!\d)\.|\.(?!\d)/g, " ")
    .trim()
    .replace(/^(?:du|des|de la|de l|de) /, "")
    .replace(/ +/g, " ");
  return key || null;
}

// Mêmes formats nommés que les meilleurs temps : « trail » ou « CAP » seuls ne disent rien.
const NAMED_FORMAT = /^(XS|S|M|L|XL|\d+km)$/;

function sameFormat(a: Participation["course"], b: Participation["course"]): boolean {
  const format = formatToken(a.event_type, a.distance_km);
  return (
    NAMED_FORMAT.test(format) &&
    a.event_type === b.event_type &&
    format === formatToken(b.event_type, b.distance_km) &&
    (a.distance_km ?? null) === (b.distance_km ?? null) &&
    foldAccents(a.format_label ?? "") === foldAccents(b.format_label ?? "")
  );
}

/**
 * Le résultat du même athlète à l'édition précédente. Rien si l'épreuve revient dans
 * l'année (une série numérotée n'est pas une édition) ou si deux candidats se valent.
 */
export function previousEdition<T extends Participation>(current: Participation, history: T[]): T | null {
  const date = current.course.event_date;
  if (!date || !countsAsPerformance(current)) return null;
  const key = editionKey(current.course.name, date);
  if (!key) return null;
  const year = date.slice(0, 4);
  const matches = history.filter(
    ({ course }) =>
      course.id !== current.course.id &&
      course.event_date != null &&
      course.event_date.slice(0, 4) <= year &&
      sameFormat(current.course, course) &&
      editionKey(course.name, course.event_date) === key,
  );
  if (matches.some((p) => p.course.event_date!.startsWith(year))) return null;
  const latest = matches.map((p) => p.course.event_date!.slice(0, 4)).sort().at(-1);
  const editions = matches.filter((p) => p.course.event_date!.startsWith(latest ?? "-"));
  return editions.length === 1 && countsAsPerformance(editions[0]) ? editions[0] : null;
}
