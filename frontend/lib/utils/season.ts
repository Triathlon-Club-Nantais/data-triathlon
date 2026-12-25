// Miroir des helpers backend `app/core/season.py`. Saison = 1ᵉʳ sept Y → 31 août Y+1.
// Duplication assumée (le front ne partage pas de code Python) ; couverte par tests de bornes.

/** Année de début de la saison contenant la date ISO « YYYY-MM-DD ». */
export function seasonOf(iso: string): number {
  const year = Number(iso.slice(0, 4));
  const month = Number(iso.slice(5, 7));
  return month >= 9 ? year : year - 1;
}

/** Premier jour où un profil dont l'adhésion a pris fin à `iso` est purgé (#1158) :
 *  gardé jusqu'à la fin de la saison qui suit, miroir de `retention_service.youth_profile_cutoff`. */
export function profilePurgeDate(iso: string): string {
  return `${seasonOf(iso) + 2}-09-01`;
}

/** Saison en cours (bascule au 1ᵉʳ septembre). `now` injectable pour les tests.
 *  Getters UTC pour rester miroir du backend (`utcnow()`) et éviter tout
 *  mismatch SSR/hydratation autour du 1ᵉʳ septembre selon le fuseau local. */
export function currentSeason(now: Date = new Date()): number {
  const year = now.getUTCFullYear();
  const month = now.getUTCMonth() + 1;
  return month >= 9 ? year : year - 1;
}

/** Libellé d'affichage « Saison Y — Y+1 ». */
export function seasonLabel(startYear: number): string {
  return `Saison ${startYear} — ${startYear + 1}`;
}

// Miroir de `parse_seasons` côté backend : hors de ces bornes, il ignore la valeur et rend toutes les épreuves.
const SEASON_MIN = 1;
const SEASON_MAX = 9998;

/** Parse un CSV d'années (« 2025,2023 ») : tolère espaces, ignore non entiers et hors bornes, dédoublonne. */
export function parseSeasonsParam(raw?: string | null): number[] {
  if (!raw) return [];
  const out: number[] = [];
  for (const token of raw.split(",")) {
    const trimmed = token.trim();
    if (!trimmed) continue;
    const year = Number(trimmed);
    if (!Number.isInteger(year) || year < SEASON_MIN || year > SEASON_MAX) continue;
    if (!out.includes(year)) out.push(year);
  }
  return out;
}

/** Sélection `?seasons=` lue telle quelle, ou la saison en cours à défaut. */
export function selectedSeasonsOrCurrent(raw?: string | null): number[] {
  const parsed = parseSeasonsParam(raw);
  return parsed.length > 0 ? parsed : [currentSeason()];
}

/** Sérialise une liste d'années en CSV. */
export function serializeSeasons(years: number[]): string {
  return years.join(",");
}

/** Ajoute/retire une saison de la sélection (toggle). */
export function toggleSeason(selected: number[], year: number): number[] {
  return selected.includes(year)
    ? selected.filter((y) => y !== year)
    : [...selected, year];
}

/** Libellé de l'en-tête : 1 saison → libellé complet ; plusieurs → décompte. */
export function seasonSelectionLabel(years: number[]): string {
  if (years.length === 0) return seasonLabel(currentSeason());
  if (years.length === 1) return seasonLabel(years[0]);
  return `${years.length} saisons sélectionnées`;
}

/** « cette saison » pour la seule saison en cours, sinon « sur la saison X — Y » / « sur les N saisons sélectionnées ». */
export function seasonPeriodLabel(years: number[]): string {
  if (years.length === 1 && years[0] === currentSeason()) return "cette saison";
  return `sur ${seasonAbsenceLabel(years)}`;
}

/** Formulation « la saison X — Y » (singulier) ou « les N saisons
 *  sélectionnées » (pluriel), pour l'état vide du dashboard (#483, NAV-6).
 *  Contrairement à `seasonSelectionLabel`, la phrase porte son article et sa
 *  minuscule : elle s'insère dans "Aucun résultat enregistré pour …", pas
 *  dans un <h1>. */
export function seasonAbsenceLabel(years: number[]): string {
  if (years.length <= 1) {
    return `la ${seasonLabel(years[0] ?? currentSeason()).toLowerCase()}`;
  }
  return `les ${years.length} saisons sélectionnées`;
}

/** Année de fin de la saison FFTri en cours (1er novembre au 31 octobre), miroir de
 *  `backend/app/services/fftri_category.py`. */
export function currentFftriSeason(now: Date = new Date()): number {
  return now.getUTCFullYear() + (now.getUTCMonth() + 1 >= 11 ? 1 : 0);
}
