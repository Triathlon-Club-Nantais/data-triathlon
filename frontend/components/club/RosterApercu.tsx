"use client";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Avatar, VousChip } from "@/components/tcn";
import { useSelectedAthlete } from "@/components/layout/AthletePicker";
import { useDestinationVisible } from "@/components/layout/LienDestination";
import { useClubRosterRank } from "@/lib/queries/club";
import { selectedSeasonsOrCurrent, serializeSeasons } from "@/lib/utils/season";
import { SEXE_PARAM, SPORTS_PARAM, federalOnlyFromParam, genderFromSexeParam, sexeQuerySuffix } from "@/lib/scope";
import { PODIUM_SCOPE_META } from "@/lib/podium-scope";
import type { PodiumScope } from "@/lib/podium-scope";
import type { ClubRosterEntry } from "@/lib/types";
import { motCompte } from "@/lib/utils/format";

/**
 * Aperçu du roster (#487) et sa mise en avant (#504) : bloc client monté
 * au-dessus du reste, purement serveur, de `ClubDashboard` — même raison que
 * `ClubPodiumKpi`/`PodiumsList`, qui recalculent déjà en mémoire à partir de
 * props sérialisées plutôt que de re-fetcher.
 *
 * `roster` arrive déjà plafonné à 12 côté SQL (#581,
 * `athlete_repository.club_roster`) : rien ici ne permet de calculer un rang
 * exact au-delà de l'aperçu **sans requête** — contrairement à
 * `AthleteSeasonList` (#274, liste complète d'une saison). `useClubRosterRank`
 * (#641) le demande donc à la demande, seulement quand l'athlète retenu en
 * sort ; tant qu'il n'a pas répondu (ou si l'athlète est hors roster — `null`,
 * un état normal), le rappel reste générique, sans numéro de rang.
 */
export function RosterApercu({ roster }: { roster: ClubRosterEntry[] }) {
  const athleteRetenu = useSelectedAthlete();
  const horsApercu = athleteRetenu != null && !roster.some((r) => r.athlete_id === athleteRetenu.id);
  const sp = useSearchParams();
  const seasons = selectedSeasonsOrCurrent(sp.get("seasons"));
  const federalOnly = federalOnlyFromParam(sp.get(SPORTS_PARAM)) ?? false;
  const gender = genderFromSexeParam(sp.get(SEXE_PARAM));
  const { data: classement } = useClubRosterRank(athleteRetenu?.id ?? 0, {
    federalOnly,
    gender,
    seasons,
    enabled: horsApercu,
  });

  const listeVisible = useDestinationVisible("/club/athletes");
  const rappelClassName = "inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-semibold";
  const rappelStyle = {
    background: "var(--tcn-orange-08)",
    border: "1px solid rgba(233,83,14,.25)",
    color: "var(--tcn-orange-deeper)",
  };
  const rappel = classement
    ? `Vous : ${classement.rank}ᵉ des ${classement.total} ${gender ? (gender === "M" ? "hommes" : "femmes") : "athlètes"} du club`
    : `Vous n'êtes pas parmi les ${roster.length} athlètes les plus actifs`;

  return (
    <>
      <div className="min-h-11">
        {/* Sous filtre, un rang nul veut dire « pas parmi ce sexe » : le rappel
            générique mentirait pour un athlète de l'autre sexe. */}
        {horsApercu &&
          (!gender || classement) &&
          (listeVisible ? (
            <Link
              href={`/club/athletes?seasons=${serializeSeasons(seasons)}${sexeQuerySuffix(gender)}#athlete-${athleteRetenu.id}`}
              className={rappelClassName}
              style={rappelStyle}
            >
              {rappel} — Voir tous les athlètes →
            </Link>
          ) : (
            // Sans `pages:preview` (#925), le rang reste dit mais sans mener
            // à une liste que ce visiteur ne peut pas ouvrir.
            <p className={rappelClassName} style={rappelStyle}>
              {rappel}
            </p>
          ))}
      </div>
      {roster.some((r) => r.podiums > 0) && (
        <p className="text-sm text-[var(--tcn-text-faint)]">
          Les podiums comptés ici cumulent le général, le genre et la catégorie, hors relais.
        </p>
      )}
      {/* `grid-cols-1` borne la colonne : sans lui, un nom long élargit toute la page. */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {roster.map((r) => {
          const name = `${r.prenom} ${r.nom}`;
          const moi = athleteRetenu?.id === r.athlete_id;
          return (
            <Link
              key={r.athlete_id}
              href={`/athletes/${r.athlete_id}`}
              className={
                moi
                  ? "flex items-center gap-3 rounded-xl p-3 ring-1 ring-foreground/10 transition-colors tcn-roster-card--moi"
                  : "flex items-center gap-3 rounded-xl bg-card p-3 ring-1 ring-foreground/10 transition-colors hover:bg-muted/50"
              }
            >
              <Avatar name={name} size={40} />
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2 truncate font-semibold">
                  <span className="truncate">{name}</span>
                  {moi && <VousChip />}
                </div>
                <div className="text-xs text-[var(--tcn-text-faint)]">
                  {motCompte(r.count, "épreuve")}
                  {r.podiums > 0 && ` · ${motCompte(r.podiums, "podium")}`}
                </div>
              </div>
              {r.podiums > 0 && (
                <RosterPodiumBadges
                  overall={r.podiums_overall}
                  gender={r.podiums_gender}
                  category={r.podiums_category}
                />
              )}
            </Link>
          );
        })}
      </div>
    </>
  );
}

/**
 * Podiums d'un athlète du roster, ventilés par scope (#128). Une icône +
 * décompte par scope non nul, chacun avec le tooltip natif partagé — permet
 * de distinguer « 3 podiums scratch » de « 3 podiums de catégorie » là où
 * l'ancien `🏅3` amalgamait tout.
 */
function RosterPodiumBadges({
  overall,
  gender,
  category,
}: {
  overall: number;
  gender: number;
  category: number;
}) {
  const values: Record<PodiumScope, number> = { overall, gender, category };
  const scopes: PodiumScope[] = ["overall", "gender", "category"];
  return (
    <span className="flex shrink-0 items-center gap-1.5">
      {scopes.map((scope) => {
        const n = values[scope];
        if (n === 0) return null;
        const { Icon, label, title } = PODIUM_SCOPE_META[scope];
        return (
          <span
            key={scope}
            className="num inline-flex items-center gap-0.5 text-sm font-bold text-accent-ink"
            title={`${n} ${title.toLowerCase()}`}
            aria-label={`${n} ${label.toLowerCase()}`}
          >
            <Icon size={14} strokeWidth={2.5} aria-hidden="true" />
            {n}
          </span>
        );
      })}
    </span>
  );
}
