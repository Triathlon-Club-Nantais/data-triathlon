"use client";

import type { UseQueryResult } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { Button } from "@/components/tcn";
import { ApiError } from "@/lib/api/client";

type FailedQuery = Pick<UseQueryResult, "data" | "error" | "errorUpdateCount" | "isFetching" | "refetch">;

/** Une relance efface `error` tant qu'aucune donnée n'a été lue : le compteur, lui, garde la trace de l'échec. */
export function readFailed({ data, errorUpdateCount }: Pick<FailedQuery, "data" | "errorUpdateCount">) {
  return data === undefined && errorUpdateCount > 0;
}

/** Lecture en échec et sa relance (#2176). Un accès refusé n'a pas de bouton : réessayer n'y changerait rien. */
export function ReadFailure({
  query,
  message,
  pending = null,
}: {
  query: FailedQuery;
  message: (error: Error) => string;
  /** Rendu quand l'écran s'ouvre sur une relance déjà partie, dont l'erreur n'est plus lisible. */
  pending?: ReactNode;
}) {
  const { error, isFetching, refetch } = query;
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
          aria-disabled={isFetching || undefined}
          onClick={() => {
            if (!isFetching) void refetch();
          }}
        >
          {isFetching ? "Nouvelle tentative…" : "Réessayer"}
        </Button>
      )}
    </div>
  );
}
