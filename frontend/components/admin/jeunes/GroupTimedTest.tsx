"use client";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { PageHeader } from "@/components/layout/PageHeader";
import { EventField, UnderstoodDuration } from "@/components/admin/jeunes/ProfileMeasurements";
import { useUnsavedGuard } from "@/hooks/useUnsavedGuard";
import { estRefusDuSite, messageDeRefus } from "@/lib/api/refus";
import { useProfiles, useSendMeasurement, useTrainingSession } from "@/lib/queries/admin/youth";
import { useSession } from "@/lib/queries/auth";
import { formatDate } from "@/lib/utils/date";
import { formatDuration, parseDuration } from "@/lib/utils/duration";
import { motCompte, plural } from "@/lib/utils/format";
import { compareNames } from "@/lib/utils/text";

type Sent = Parameters<ReturnType<typeof useSendMeasurement>>[1];

interface Row {
  minutes: string;
  seconds: string;
  unreadable?: boolean;
  /** Envois restés sans réponse sûre : à relire avant tout renvoi. */
  doubts?: Sent[];
  saved?: Sent;
  failure?: string;
  /** Épreuve de l'envoi échoué : le champ a pu changer depuis. */
  failedEvent?: string;
}

const EMPTY: Row = { minutes: "", seconds: "" };

const isFilled = (row: Row) => row.minutes.trim() !== "" || row.seconds.trim() !== "";

/** Les deux champs rendus à la forme « min:s » que lit `parseDuration` (pas de « : » sur un clavier numérique). */
function typed({ minutes, seconds }: Row): string {
  const s = seconds.trim();
  if (!minutes.trim()) return s;
  return `${minutes.trim()}:${/^\d([.,]|$)/.test(s) ? "0" : ""}${s}`;
}

/** Un test chronométré pour les inscrits d'une séance (#2051) : une épreuve, une durée par jeune. */
export function GroupTimedTest({ sessionId }: { sessionId: number }) {
  const training = useTrainingSession(sessionId);
  const profiles = useProfiles();
  const session = useSession();
  const send = useSendMeasurement();
  const [event, setEvent] = useState("");
  const [eventMissing, setEventMissing] = useState(false);
  // Saisie en état local : une relecture du cache ne doit rien réécrire (#2087).
  const [rows, setRows] = useState<Record<number, Row>>({});
  const [sending, setSending] = useState(false);
  // Écran quitté pendant l'envoi : plus rien ne doit partir.
  const left = useRef(false);
  useEffect(() => {
    left.current = false;
    return () => {
      left.current = true;
    };
  }, []);

  useUnsavedGuard(
    sending || Object.values(rows).some(isFilled),
    sending
      ? "Envoi en cours : les durées déjà parties restent enregistrées, les autres ne seront pas envoyées."
      : "Les durées non enregistrées seront perdues.",
  );

  const update = (id: number, changes: Partial<Row>) =>
    setRows((current) => ({ ...current, [id]: { ...EMPTY, ...current[id], ...changes } }));

  // Dernière séance lue : supprimée pendant la saisie, les durées doivent rester lisibles.
  const [lastRead, setLastRead] = useState(training.data);
  if (training.data && training.data !== lastRead) setLastRead(training.data);
  const gone = training.data === null && Object.values(rows).some(isFilled);
  const data = gone ? lastRead : training.data;
  const byId = new Map((profiles.data ?? []).map((profile) => [profile.id, profile]));
  const presence = new Map(data?.participants.map((p) => [p.profile_id, p.present]));
  const nameOf = (id: number) => {
    const profile = byId.get(id);
    return profile ? `${profile.first_name} ${profile.last_name}` : `Jeune n° ${id}`;
  };
  // Un jeune désinscrit entre-temps garde sa ligne tant qu'elle porte une saisie.
  const ids = [
    ...new Set([...presence.keys(), ...Object.keys(rows).map(Number).filter((id) => isFilled(rows[id]))]),
  ].sort((a, b) => {
    const [x, y] = [byId.get(a), byId.get(b)];
    return (
      compareNames(x?.last_name ?? "", y?.last_name ?? "") || compareNames(x?.first_name ?? "", y?.first_name ?? "")
    );
  });
  const failed = ids.filter((id) => rows[id]?.failure);

  async function save(submit: React.SyntheticEvent) {
    submit.preventDefault();
    if (!data || sending) return;
    const filled = ids
      .filter((id) => rows[id] && isFilled(rows[id]))
      .map((id) => ({ id, row: rows[id], tenths: parseDuration(typed(rows[id])) }));
    setEventMissing(!event.trim());
    for (const { id, tenths } of filled) update(id, { unreadable: tenths === null });
    const unreadable = filled.find(({ tenths }) => tenths === null);
    if (!event.trim() || unreadable) {
      // Le champ en faute peut être hors de l'écran du téléphone.
      document.getElementById(event.trim() ? `minutes-${unreadable?.id}` : "test-epreuve")?.focus();
      return;
    }
    if (filled.length === 0) {
      toast.error("Saisissez au moins une durée.");
      return;
    }
    setSending(true);
    let saved = 0;
    // L'un après l'autre : le serveur est modeste et chaque échec se nomme.
    for (const { id, row, tenths } of filled) {
      if (left.current) break;
      const body: Sent = {
        measured_on: data.date,
        event: event.trim(),
        duration_tenths: tenths as number,
        training_session_id: sessionId,
      };
      const { onFile, doubts, error } = await send(id, body, row.doubts ?? []);
      if (error) {
        const state = doubts.length > 0 ? "Non confirmé" : "Non enregistré";
        update(id, { doubts, failure: `${state}. ${error.message}`, failedEvent: body.event });
        if (left.current) toast.error(`${nameOf(id)} : ${state.toLowerCase()}. ${error.message}`);
        continue;
      }
      // `onFile` est `body`, ou un envoi précédent resté sans réponse.
      const found = onFile as Sent;
      if (found.duration_tenths === body.duration_tenths && found.event === body.event) {
        saved += 1;
        update(id, { minutes: "", seconds: "", doubts, saved: found, failure: undefined });
      } else {
        update(id, {
          doubts,
          saved: found,
          failedEvent: body.event,
          failure:
            "Non enregistré. Un test précédent était déjà passé : videz la ligne, ou enregistrez à nouveau pour ajouter un second test.",
        });
      }
    }
    setSending(false);
    if (saved > 0) toast.success(`${motCompte(saved, "test")} ${plural(saved, "enregistré")}.`);
  }

  const refusal = (error: Error, subject: string, retry: () => unknown) => {
    const message = messageDeRefus(error, { sujet: subject, action: "saisir un test" });
    return (
      <EmptyState
        {...message}
        action={
          estRefusDuSite(error) ? (
            message.action
          ) : (
            <Button variant="outline" className="tcn-cible-tactile" onClick={() => void retry()}>
              Réessayer
            </Button>
          )
        }
      />
    );
  };

  let body: React.ReactNode;
  if (training.isPending || profiles.isPending || !session.isFetched) {
    body = <Skeleton className="h-40 w-full" />;
  } else if (training.error && !data) {
    body = refusal(training.error, "inscrits", training.refetch);
  } else if (!data) {
    body = <EmptyState title="Séance introuvable" description="Cette séance n'existe pas, ou n'existe plus." />;
  } else if (profiles.error && !profiles.data) {
    body = refusal(profiles.error, "jeunes", profiles.refetch);
  } else if (!session.data) {
    body = (
      <EmptyState
        title="Droits illisibles"
        description="La saisie est indisponible : vos droits n'ont pas pu être lus."
        action={
          <Button variant="outline" className="tcn-cible-tactile" onClick={() => void session.refetch()}>
            Réessayer
          </Button>
        }
      />
    );
  } else if (!session.data.permissions.includes("jeunes:write")) {
    body = (
      <EmptyState
        title="Saisie non autorisée"
        description="La saisie d'un test chronométré demande le pouvoir « Encadrer les jeunes »."
      />
    );
  } else if (ids.length === 0) {
    body = <EmptyState title="Aucun jeune inscrit" description="Inscrivez des jeunes depuis l'appel." />;
  } else {
    body = (
      <form onSubmit={save} className="space-y-4" noValidate>
        {gone && (
          <p role="alert" className="text-destructive text-sm font-medium">
            Cette séance n&apos;existe plus : ces durées ne peuvent plus y être enregistrées. Notez-les avant de quitter.
          </p>
        )}
        <EventField value={event} onChange={setEvent} missing={eventMissing} readOnly={sending} />
        <p className="text-[var(--tcn-text-faint)] text-sm">
          Secondes seules (42,3), ou minutes et secondes (7 min 42 s). Une ligne vide est ignorée.
        </p>
        <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {ids.map((id) => {
            const row = rows[id] ?? EMPTY;
            const name = nameOf(id);
            const field = (key: "minutes" | "seconds", label: string, unit: string, mode: "numeric" | "decimal") => (
              <span className="flex items-center gap-1">
                <Input
                  id={`${key}-${id}`}
                  aria-describedby={row.unreadable || row.failure ? `error-${id}` : undefined}
                  className="tcn-cible-tactile w-20"
                  inputMode={mode}
                  autoComplete="off"
                  aria-label={`${label} de ${name}`}
                  aria-invalid={row.unreadable}
                  readOnly={sending}
                  value={row[key]}
                  onChange={(e) => update(id, { [key]: e.target.value, unreadable: false, failure: undefined })}
                />
                <span aria-hidden className="text-sm">
                  {unit}
                </span>
              </span>
            );
            return (
              <li key={id}>
                <Card className="h-full gap-2 p-3">
                  <span className="font-medium">
                    {name}
                    {presence.get(id) === false && (
                      <span className="text-[var(--tcn-text-faint)] text-xs"> · Absent</span>
                    )}
                  </span>
                  <div className="flex flex-wrap items-center gap-3">
                    {field("minutes", "Minutes", "min", "numeric")}
                    {field("seconds", "Secondes", "s", "decimal")}
                    <UnderstoodDuration tenths={parseDuration(typed(row))} />
                  </div>
                  {row.unreadable && (
                    <p id={`error-${id}`} role="alert" className="text-destructive text-sm">
                      Durée illisible. Exemples : 42,3 en secondes, ou 7 min 42 s.
                    </p>
                  )}
                  {row.failure && !row.unreadable && (
                    <p id={`error-${id}`} className="text-destructive text-sm">
                      {row.failure}
                    </p>
                  )}
                  {row.saved && (
                    <p className="text-sm">
                      Enregistré : {row.saved.event}, {formatDuration(row.saved.duration_tenths)}
                    </p>
                  )}
                </Card>
              </li>
            );
          })}
        </ul>
        {failed.length > 0 && !sending && (
          <p role="alert" className="text-destructive text-sm font-medium">
            Non enregistré ou non confirmé :{" "}
            {failed
              .map((id) => {
                const tenths = parseDuration(typed(rows[id]));
                const duration = tenths === null ? "" : `${formatDuration(tenths)}, `;
                return `${nameOf(id)} (${duration}${rows[id].failedEvent})`;
              })
              .join(", ")}
            . La saisie est conservée.
          </p>
        )}
        <Button type="submit" className="tcn-cible-tactile w-full sm:w-fit" disabled={sending}>
          {sending ? "Enregistrement…" : "Enregistrer les tests"}
        </Button>
      </form>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Test chronométré"
        description={data ? `Séance du ${formatDate(data.date)}` : undefined}
        backHref={`/encadrement/jeunes/appel/${sessionId}`}
        backLabel="Retour à l'appel"
      />
      {body}
    </div>
  );
}
