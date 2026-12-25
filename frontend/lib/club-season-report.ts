export interface ClubSeasonFigures {
  season: number;
  participations: number;
  events: number;
  athletes: number;
  /** `null` : aucune liste de licenciés pour la saison. */
  licensees_raced: number | null;
  podiums: number;
  by_type: Record<string, number>;
}

/** Bilan de saison imprimable (#1954). `podiums` ne porte que les podiums nommables. */
export interface ClubSeasonReport {
  current: ClubSeasonFigures;
  previous: ClubSeasonFigures;
  podiums: {
    event_name: string;
    event_date: string;
    rank: number;
    scope: "overall" | "category" | "gender";
    names: string[];
  }[];
  /** Slugs hors compteurs, tels que réglés en admin. */
  excluded_disciplines: string[];
}
