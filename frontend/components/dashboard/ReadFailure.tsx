"use client";

import type { UseQueryResult } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { Button } from "@/components/tcn";
import { ApiError } from "@/lib/api/client";

type FailedQuery = Pick<UseQueryResult, "data" | "error" | "errorUpdateCount" | "fetchStatus" | "refetch">;

/** Une relance efface `error` tant qu'aucune donnée n'a été lue : le compteur, lui, garde la trace de l'échec. */
export function readFailed({ data, errorUpdateCount }: Pick<FailedQuery, "data" | "errorUpdateCount">) {
  return data === undefined && errorUpdateCount > 0;
}

/** Lecture en échec et sa relance (#2176). Un accès refusé n'a pas de bouton : réessayer n'y changerait rien. */
export function ReadFailure({
  query,
  message,
  pending = null,
  onRecovered,
}: {
  query: FailedQuery;
  message: (error: Error) => string;
  /** Rendu quand l'écran s'ouvre sur une relance déjà partie, dont l'erreur n'est plus lisible. */
  pending?: ReactNode;
  /** Relance réussie : le bouton quitte la page, à l'écran de placer le focus. */
  onRecovered?: () => void;
}) {
  const { error, fetchStatus, refetch } = query;
  // Hors ligne, la relance est suspendue (`paused`) : elle compte comme en cours.
  const retrying = fetchStatus !== "idle";
  // Le message et le bouton restent en place pendant la relance, sinon le focus se perdrait.
  const [lastError, setLastError] = useState(error);
  if (error && error !== lastError) setLastError(error);
  const shown = error ?? lastError;
  if (!shown) return pending;

  const refused = shown instanceof ApiError && (shown.status === 401 || shown.status === 403);
  return (
    <div className="flex flex-wrap items-center gap-3">
      <p role="alert">{message(shown)}</p>
      {!refused && (
        <Button
          variant="secondary"
          size="sm"
          aria-disabled={retrying || undefined}
          onClick={async (event) => {
            if (retrying) return;
            const button = event.currentTarget;
            const { isSuccess } = await refetch();
            // Un focus déplacé entre-temps reste où la personne l'a mis.
            if (isSuccess && [button, document.body].includes(document.activeElement as HTMLElement)) onRecovered?.();
          }}
        >
          {retrying ? "Nouvelle tentative…" : "Réessayer"}
        </Button>
      )}
    </div>
  );
}
