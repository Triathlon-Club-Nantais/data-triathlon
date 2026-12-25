"use client";

import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ReadFailure, readFailed } from "@/components/dashboard/ReadFailure";
import { AnnonceStatut, Card, FormatChip, LigneCarte, SegmentedControl } from "@/components/tcn";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { apiClient } from "@/lib/api/client";
import { eventTypeLabel } from "@/lib/constants";
import { SEGMENTS, type CleSegment } from "@/lib/mon-espace";
import { chezLesSexe, type Gender } from "@/lib/scope";
import type { ClubBestTime } from "@/lib/types";
import { formatDate } from "@/lib/utils/date";
import { disciplineOf, formatToken } from "@/lib/utils/format";
import { seasonLabel } from "@/lib/utils/season";

const GENDER_LABELS: Record<string, string> = { F: "Femmes", M: "Hommes" };

const OPTIONS = [
  { value: "total", label: "Total" },
  ...SEGMENTS.map(({ cle, libelle }) => ({ value: cle, label: libelle })),
];

const message = { margin: 0, padding: "12px 26px 20px", fontSize: 14, color: "var(--tcn-text-faint)" } as const;

/**
 * Meilleur temps du club par discipline, format calibré et genre (#1588),
 * calculé côté serveur (`GET /club/best-times`). Un meilleur temps, jamais un
 * record : deux M n'ont pas forcément le même parcours (#1361).
 *
 * Le total part avec la page ; un segment (#1960) se charge à son premier choix.
 */
export function ClubBestTimesCard({
  seasonLines,
  allLines,
  season,
  federalOnly,
  gender,
}: {
  seasonLines: ClubBestTime[];
  allLines: ClubBestTime[];
  season: number;
  federalOnly?: boolean;
  gender?: Gender;
}) {
  const title = useRef<HTMLHeadingElement>(null);
  const [segment, setSegment] = useState<CleSegment | "total">("total");
  const [touched, setTouched] = useState(false);
  const segmentLines = useQuery({
    queryKey: ["club", "best-times", segment, season, federalOnly],
    queryFn: () => {
      const opts = { segment: segment as CleSegment, federal_only: federalOnly };
      return Promise.all([apiClient.getClubBestTimes({ ...opts, season }), apiClient.getClubBestTimes(opts)]);
    },
    enabled: segment !== "total",
    retry: false,
  });

  // `/club/best-times` renvoie une ligne par genre : le filtre se fait ici.
  const ofGender = (lines: ClubBestTime[]) => (gender ? lines.filter((l) => l.gender === gender) : lines);
  if (ofGender(allLines).length === 0 && ofGender(seasonLines).length === 0) {
    if (!gender) return null;
    return (
      <p style={{ margin: 0, fontSize: 14, color: "var(--tcn-text-faint)" }}>
        Aucun meilleur temps {chezLesSexe(gender)}.
      </p>
    );
  }
  const loaded = segment === "total" ? [seasonLines, allLines] : segmentLines.data;
  const [shownSeason, shownAll] = (loaded ?? [[], []]).map(ofGender);
  const skeleton = <Skeleton className="h-16 w-full" />;
  const failed = !loaded && readFailed(segmentLines);
  const pending = !loaded && (
    <div style={{ padding: "12px 26px 20px", fontSize: 14 }}>
      {failed ? (
        <ReadFailure
          key={segment}
          query={segmentLines}
          message={() => "Les meilleurs temps de ce segment n'ont pas pu être chargés."}
          pending={skeleton}
          onRecovered={() => title.current?.focus()}
        />
      ) : (
        skeleton
      )}
    </div>
  );
  const segmentName = SEGMENTS.find(({ cle }) => cle === segment)?.libelle ?? "Total";
  // Muet tant que rien n'a été choisi ; l'échec a sa propre alerte.
  const announcement = !touched || failed
    ? ""
    : `${segmentName} : ${!loaded ? "chargement" : shownAll.length > 0 ? "meilleurs temps affichés" : "aucun temps comparable"}`;

  return (
    <Card padding={0} style={{ overflow: "hidden" }}>
      <div style={{ padding: "20px 26px 12px" }}>
        <h2
          ref={title}
          tabIndex={-1}
          style={{
            fontFamily: "var(--tcn-font-display)",
            fontSize: 22,
            fontWeight: 400,
            color: "var(--tcn-ink)",
            margin: 0,
          }}
        >
          Meilleurs temps du club
        </h2>
        <p style={{ margin: "6px 0 12px", fontSize: 13, color: "var(--tcn-text-faint)" }}>
          {segment === "total"
            ? "Un temps par discipline, par format et par genre. Deux épreuves d'un même format n'ont pas toujours le même parcours."
            : "Triathlons seulement. Les distances varient d'une épreuve à l'autre, même sur un même format. Les épreuves au parcours visiblement raccourci sont écartées."}
        </p>
        <div role="group" aria-label="Temps comparé">
          <SegmentedControl
            options={OPTIONS}
            value={segment}
            onChange={(next) => {
              setTouched(true);
              setSegment(next as CleSegment | "total");
            }}
          />
        </div>
        <AnnonceStatut texte={announcement} busy={!loaded && !failed} />
      </div>
      <Tabs defaultValue={ofGender(seasonLines).length > 0 ? "season" : "all"}>
        <TabsList className="mx-[26px] h-11">
          <TabsTrigger value="season">{seasonLabel(season)}</TabsTrigger>
          <TabsTrigger value="all">Toutes les saisons</TabsTrigger>
        </TabsList>
        <TabsContent value="season">
          {pending || (shownSeason.length > 0 ? (
            <Lines lines={shownSeason} />
          ) : (
            <p style={message}>
              Aucun temps comparable sur cette saison.
              {shownAll.length > 0 && " Les meilleurs temps des saisons précédentes sont sous « Toutes les saisons »."}
            </p>
          ))}
        </TabsContent>
        <TabsContent value="all">
          {pending || (shownAll.length > 0 ? (
            <Lines lines={shownAll} />
          ) : (
            <p style={message}>Aucun temps comparable.</p>
          ))}
        </TabsContent>
      </Tabs>
    </Card>
  );
}

function Lines({ lines }: { lines: ClubBestTime[] }) {
  return lines.map((line) => {
    const format = formatToken(line.event_type);
    return (
      <LigneCarte
        key={`${line.event_type}|${line.gender}`}
        href={`/courses/${line.course_id}/participations/${line.participation_id}`}
        // Le format est déjà dit par le préfixe masqué de la valeur.
        marqueur={
          <span aria-hidden="true">
            <FormatChip>{format}</FormatChip>
          </span>
        }
        titre={`${eventTypeLabel(disciplineOf(line.event_type))}, ${GENDER_LABELS[line.gender] ?? line.gender}`}
        meta={[line.athlete_name, line.event_name, formatDate(line.event_date)].filter(Boolean).join(", ")}
        valeur={
          <>
            <span className="sr-only">meilleur temps sur {format} : </span>
            {line.segment_time ?? line.total_time}
          </>
        }
      />
    );
  });
}
