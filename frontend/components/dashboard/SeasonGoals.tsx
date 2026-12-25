"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";
import { DangerConfirm } from "@/components/admin/DangerConfirm";
import { AnnonceStatut, Button, Card, Input, MetaPill } from "@/components/tcn";
import { useDebounce } from "@/hooks/useDebounce";
import { apiClient } from "@/lib/api/client";
import { goalCandidates, raceEventType, searchKey, type Race } from "@/lib/calendar/races";
import { EVENT_TYPE_OPTIONS, eventTypeLabel } from "@/lib/constants";
import { useCalendarRaces } from "@/lib/queries/calendar";
import { useDeleteSeasonGoal, useHydratedSession, useSaveSeasonGoal, useSeasonGoals } from "@/lib/queries/auth";
import type { CourseBrief, SeasonGoal, SeasonGoalWrite } from "@/lib/types";
import { currentSeason, seasonLabel } from "@/lib/utils/season";
import { formatDate } from "@/lib/utils/date";
import { hms, libelle, progression } from "@/lib/utils/season-goal";
import { secondsFromHms } from "@/lib/utils/time";
import { GoalRaceStatus } from "./GoalRaceStatus";
import { ReadFailure, readFailed } from "./ReadFailure";

const WRAP = { whiteSpace: "normal", textAlign: "left", height: "auto" } as const;
const CIBLE = { className: "tcn-cible-tactile", style: { display: "flex", alignItems: "center", gap: 8 } } as const;

/** Cadre de `tcn/Input` pour un `<select>` natif, que `.tcn-input` seule laisse nu. */
const CADRE_SELECT = {
  width: "100%",
  padding: "13px 16px",
  background: "var(--tcn-fill)",
  border: "1.5px solid var(--tcn-text-faint)",
  borderRadius: "var(--tcn-radius-xl)",
  color: "var(--tcn-text)",
  fontFamily: "var(--tcn-font-body)",
} as const;

/** Épreuve du calendrier à viser, posée par le lien « En faire mon objectif » de `/calendrier` (#2174). */
const EPREUVE_PARAM = "epreuve";
const DEJA_VISEE = "Cette épreuve est déjà dans vos objectifs.";
const NON_REPRISE = "Cette épreuve n'a pas pu être reprise du calendrier. Cherchez-la ou saisissez-la à la main.";

type EpreuveConnue =
  | { source: "course"; id: number; name: string }
  | { source: "calendar"; id: string; name: string; date: string };

function depuisCalendrier(race: Race): EpreuveConnue {
  return { source: "calendar", id: race.id, name: race.name, date: race.date };
}

function epreuveDe(goal: SeasonGoal | null): EpreuveConnue | null {
  if (!goal?.race_name) return null;
  if (goal.course_id) return { source: "course", id: goal.course_id, name: goal.race_name };
  if (goal.calendar_race_id && goal.race_date) {
    return { source: "calendar", id: goal.calendar_race_id, name: goal.race_name, date: goal.race_date };
  }
  return null;
}

/** Même motif que la saisie manuelle (`ManualResultForm`, `DUREE`). */
const DUREE = /^\d{1,3}:[0-5]\d:[0-5]\d$/;
const MESSAGE_DUREE = "Format attendu H:MM:SS (par exemple 2:30:00).";

/** Objectif sans identifiant du calendrier (saisi à la main ou épreuve importée) sur cette épreuve (#2203). */
const memeEpreuve = (goal: SeasonGoal, race: Race) =>
  !goal.calendar_race_id &&
  goal.race_date === race.date &&
  searchKey(goal.race_name ?? "").trim() === searchKey(race.name).trim();

/**
 * « Mes objectifs » de Mon espace (#1373) : privés, pour le seul compte rattaché
 * à sa fiche (#1325). La progression vient du serveur, sur les résultats validés
 * de la saison affichée : la saison choisie si elle est seule, sinon la saison en
 * cours. Une saison passée est en lecture seule (création bornée à la saison en cours).
 */
export function SeasonGoals({ seasons }: { seasons: number[] }) {
  const saison = seasons.length === 1 ? seasons[0] : currentSeason();
  // `key` : changer de saison referme tout formulaire ou confirmation ouverts.
  return <CarteObjectifs key={saison} saison={saison} plusieurs={seasons.length > 1} />;
}

function CarteObjectifs({ saison, plusieurs }: { saison: number; plusieurs: boolean }) {
  const session = useHydratedSession();
  const rattache = Boolean(session.data?.athlete);
  const modifiable = saison === currentSeason();
  const goals = useSeasonGoals(rattache, saison);
  const [edition, setEdition] = useState<SeasonGoal | "nouveau" | null>(null);
  const [aSupprimer, setASupprimer] = useState<SeasonGoal | null>(null);
  const supprimer = useDeleteSeasonGoal();
  const [annonce, setAnnonce] = useState("");
  const titre = useRef<HTMLHeadingElement>(null);
  const supprime = useRef(false);

  const pathname = usePathname();
  const sp = useSearchParams();
  const [attendue, setAttendue] = useState(() => (modifiable ? sp.get(EPREUVE_PARAM) : null));
  const [arrivee, setArrivee] = useState<{ race: Race | null } | { goalId: number } | null>(null);
  const calendrier = useCalendarRaces(rattache && attendue !== null);
  // Réglé pendant le rendu, une seule fois : le formulaire naît prérempli, sans passer par un formulaire vide.
  // Pas sur des objectifs en cours de relecture : l'épreuve y manquerait peut-être, et serait visée deux fois.
  if (rattache && attendue !== null && goals.isSuccess && !goals.isFetching && !calendrier.isPending) {
    setAttendue(null);
    // Un formulaire ouvert pendant la lecture du calendrier est celui que l'adhérent remplit.
    if (edition === null) {
      const race = goalCandidates(calendrier.data ?? [], "", new Date()).find((r) => r.id === attendue) ?? null;
      const existant =
        goals.data.find((goal) => goal.calendar_race_id === attendue) ?? goals.data.find((goal) => race && memeEpreuve(goal, race));
      setArrivee(existant ? { goalId: existant.id } : { race });
      setAnnonce(existant ? DEJA_VISEE : race ? "" : NON_REPRISE);
      if (!existant) setEdition("nouveau");
    }
  }
  const arrive = rattache && attendue === null && sp.has(EPREUVE_PARAM);
  useEffect(() => {
    if (!arrive) return;
    const params = new URLSearchParams(sp.toString());
    params.delete(EPREUVE_PARAM);
    window.history.replaceState(null, "", `${pathname}?${params.toString()}`);
  }, [arrive, pathname, sp]);

  const dejaVisee = arrivee && "goalId" in arrivee ? arrivee.goalId : null;

  function ouvrir(cible: SeasonGoal | "nouveau") {
    setArrivee(null);
    setAnnonce("");
    setEdition(cible);
  }
  // Le formulaire quitte le DOM avec le focus : le titre le reprend, sinon il retomberait sur `<body>`.
  function fermer() {
    setEdition(null);
    titre.current?.focus();
  }

  if (!rattache) return null;

  return (
    <Card>
      <h2 ref={titre} tabIndex={-1} className="tcn-panel-titre" style={{ fontFamily: "var(--tcn-font-display)", fontSize: 22, fontWeight: 400, color: "var(--tcn-ink)", margin: 0, scrollMarginTop: 80 }}>
        Objectifs, {seasonLabel(saison)}
      </h2>
      <AnnonceStatut texte={annonce} />
      {plusieurs && (
        <p style={{ margin: "8px 0 0", fontSize: 13, color: "var(--tcn-text-muted)" }}>
          Plusieurs saisons sont sélectionnées : les objectifs affichés sont ceux de la saison en cours.
        </p>
      )}
      {(goals.error || readFailed(goals)) && (
        <div className="mt-3">
          <ReadFailure query={goals} message={(error) => error.message} onRecovered={() => titre.current?.focus()} />
        </div>
      )}
      {/* Une relecture en échec garde les objectifs déjà lus, et le formulaire en cours de saisie. */}
      {goals.data && (
        <>
          {goals.data.length === 0 && edition === null && (
            <p style={{ marginTop: 12, color: "var(--tcn-text-muted)" }}>
              {modifiable
                ? "Aucun objectif pour cette saison. Fixez un temps à battre, un nombre d'épreuves ou une épreuve cible."
                : "Aucun objectif sur cette saison. Les objectifs se fixent sur la saison en cours."}
              {modifiable && (
                <>
                  {" "}
                  <Link href="/calendrier" className="text-accent-ink underline underline-offset-2">Voir les épreuves à venir</Link>
                </>
              )}
            </p>
          )}
          {attendue !== null && !goals.error && <p style={{ margin: "12px 0 0", color: "var(--tcn-text-muted)" }}>Lecture du calendrier…</p>}
          {dejaVisee !== null && <p style={{ margin: "12px 0 0" }}>{DEJA_VISEE}</p>}
          <ul style={{ listStyle: "none", padding: 0, margin: "12px 0 0", display: "grid", gap: 12 }}>
            {goals.data.map((goal) => (
              <li key={goal.id} ref={goal.id === dejaVisee ? viser : undefined} tabIndex={goal.id === dejaVisee ? -1 : undefined} style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 10 }}>
                <div style={{ flex: "1 1 220px", minWidth: 0 }}>
                  <div style={{ fontWeight: 700 }}>{libelle(goal)}</div>
                  <div style={{ fontSize: 13, color: "var(--tcn-text-muted)" }}>{progression(goal)}</div>
                  <GoalRaceStatus goal={goal} />
                </div>
                {goal.major && <MetaPill accent>Majeur</MetaPill>}
                {goal.public && <MetaPill>Public</MetaPill>}
                {goal.shared_with_club && <MetaPill>Partage demandé</MetaPill>}
                {goal.reached && <MetaPill accent dot>Atteint</MetaPill>}
                {goal.outcome === "missed" && <MetaPill>Non atteint</MetaPill>}
                {modifiable && (
                  <>
                    <Button variant="secondary" size="sm" onClick={() => ouvrir(goal)}
                      aria-label={`Modifier l'objectif « ${libelle(goal)} »`}>
                      Modifier
                    </Button>
                    <Button variant="secondary" size="sm" onClick={() => { supprimer.reset(); supprime.current = false; setArrivee(null); setAnnonce(""); setASupprimer(goal); }}
                      aria-label={`Supprimer l'objectif « ${libelle(goal)} »`}>
                      Supprimer
                    </Button>
                  </>
                )}
              </li>
            ))}
          </ul>
          {!modifiable ? null : edition === null ? (
            <div style={{ marginTop: 16 }}>
              <Button variant="secondary" onClick={() => ouvrir("nouveau")}>Ajouter un objectif</Button>
            </div>
          ) : (
            <GoalForm
              key={edition === "nouveau" ? "nouveau" : edition.id}
              goal={edition === "nouveau" ? null : (goals.data.find((goal) => goal.id === edition.id) ?? edition)}
              arrivee={arrivee && "race" in arrivee ? arrivee : null}
              onCancel={fermer}
              onSaved={() => {
                setAnnonce("Objectif enregistré.");
                fermer();
              }}
            />
          )}
        </>
      )}
      <DangerConfirm
        open={aSupprimer !== null}
        onOpenChange={(ouvert) => !ouvert && setASupprimer(null)}
        titre="Supprimer cet objectif ?"
        description={aSupprimer ? <>« {libelle(aSupprimer)} » sera effacé.</> : null}
        libelleAction="Supprimer l'objectif"
        avertissement={supprimer.error?.message}
        enAttente={supprimer.isPending}
        // Le bouton d'origine part avec sa ligne : le titre reprend le focus. Sinon, restauration native.
        finalFocus={() => (supprime.current ? titre.current : true)}
        onConfirm={() => {
          if (!aSupprimer) return;
          supprimer.mutate(aSupprimer.id, {
            onSuccess: () => {
              supprime.current = true;
              setEdition((ouvert) => (ouvert !== "nouveau" && ouvert?.id === aSupprimer.id ? null : ouvert));
              setAnnonce("Objectif supprimé.");
              setASupprimer(null);
            },
          });
        }}
      />
    </Card>
  );
}

/** Stable, sinon chaque rendu reprendrait le focus. */
function viser(ligne: HTMLElement | null) {
  ligne?.focus();
}

/** `arrivee` : ouverture depuis `/calendrier`, `race` nulle quand l'épreuve n'a pas pu être reprise. */
function GoalForm({ goal, arrivee, onCancel, onSaved }: {
  goal: SeasonGoal | null;
  arrivee: { race: Race | null } | null;
  onCancel: () => void;
  onSaved: () => void;
}) {
  const reprise = arrivee?.race ?? null;
  const ids = useId();
  const enregistrer = useSaveSeasonGoal();
  const [kind, setKind] = useState<SeasonGoal["kind"]>(goal?.kind ?? (arrivee ? "race" : "time"));
  const [eventType, setEventType] = useState(goal?.event_type ?? (reprise && raceEventType(reprise)) ?? "");
  const [cible, setCible] = useState(goal?.target ? (goal.kind === "count" ? String(goal.target) : hms(goal.target)) : "");
  const [major, setMajor] = useState(goal?.major ?? false);
  const [publique, setPublique] = useState(goal?.public ?? false);
  const [sharedWithClub, setSharedWithClub] = useState(goal?.shared_with_club ?? false);
  const [initiale] = useState(() => epreuveDe(goal));
  const [choisie, setConnue] = useState(() => (reprise ? depuisCalendrier(reprise) : initiale));
  // Épreuve laissée telle quelle : sa date a pu être mise à jour depuis le calendrier, formulaire ouvert (#2173).
  const connue = choisie !== null && choisie === initiale ? epreuveDe(goal) : choisie;
  const [libre, setLibre] = useState(goal?.kind === "race" && !goal.course_id && !goal.calendar_race_id);
  const [nom, setNom] = useState(goal?.race_name ?? "");
  const [date, setDate] = useState(goal?.race_date ?? "");
  const [erreur, setErreur] = useState<{ texte: string; champ: string } | null>(null);
  const idErreur = `${ids}-erreur`;
  function echec(texte: string, champ: string) {
    setErreur({ texte, champ });
    document.getElementById(`${ids}-${champ}`)?.focus();
  }
  const invalide = (champ: string) =>
    erreur?.champ === champ ? { "aria-invalid": true as const, "aria-describedby": idErreur } : {};

  function soumettre(e: React.FormEvent) {
    e.preventDefault();
    let target: number | null = null;
    const saisie = cible.trim();
    if (kind === "count") {
      target = /^\d+$/.test(saisie) ? Number(saisie) : null;
      if (!target) return echec("Le nombre d'épreuves doit être un entier supérieur ou égal à 1.", "cible");
    } else if (kind === "time" || saisie) {
      if (!eventType) return echec("Choisissez la discipline et le format du temps à battre.", "type");
      target = DUREE.test(saisie) ? secondsFromHms(saisie) : null;
      if (!target) return echec(MESSAGE_DUREE, "cible");
    }
    const body: SeasonGoalWrite = { kind, event_type: eventType || null, target, major, public: publique };
    if (kind === "race") {
      body.shared_with_club = sharedWithClub;
      if (libre) {
        if (!nom.trim()) return echec("Indiquez le nom de l'épreuve.", "nom");
        if (!date) return echec("Indiquez la date de l'épreuve.", "date");
        body.race_name = nom.trim();
        body.race_date = date;
      } else {
        if (!connue) return echec("Choisissez votre épreuve dans la liste.", connue === null ? "recherche" : "type");
        if (connue.source === "course") {
          body.course_id = connue.id;
        } else {
          body.calendar_race_id = connue.id;
          body.race_name = connue.name;
          body.race_date = connue.date;
        }
      }
    }
    setErreur(null);
    enregistrer.mutate({ id: goal?.id ?? null, body }, { onSuccess: onSaved });
  }

  const message = erreur?.texte ?? enregistrer.error?.message;
  return (
    <form onSubmit={soumettre} style={{ marginTop: 16, display: "grid", gap: 12, maxWidth: 420 }}>
      {arrivee && !reprise && <p style={{ margin: 0 }}>{NON_REPRISE}</p>}
      <fieldset style={{ border: "none", padding: 0, margin: 0, display: "flex", gap: 16, flexWrap: "wrap" }}>
        <legend style={{ fontWeight: 700, marginBottom: 6 }}>Sorte d&apos;objectif</legend>
        <label {...CIBLE}>
          <input type="radio" name={`${ids}-kind`} checked={kind === "time"} autoFocus={kind === "time"} onChange={() => setKind("time")} />
          Un temps à battre
        </label>
        <label {...CIBLE}>
          <input type="radio" name={`${ids}-kind`} checked={kind === "count"} autoFocus={kind === "count"} onChange={() => setKind("count")} />
          Nombre d&apos;épreuves
        </label>
        <label {...CIBLE}>
          <input type="radio" name={`${ids}-kind`} checked={kind === "race"} autoFocus={kind === "race"} onChange={() => setKind("race")} />
          Une épreuve cible
        </label>
      </fieldset>
      {kind === "race" && (
        <ChoixEpreuve
          prefix={ids}
          invalide={invalide}
          connue={connue}
          onChoisir={(course) => {
            setConnue({ source: "course", id: course.id, name: course.name });
            if (course.event_type) setEventType(course.event_type);
          }}
          onChoisirCalendrier={(race) => {
            setConnue(depuisCalendrier(race));
            setEventType(raceEventType(race) ?? "");
          }}
          onChanger={() => {
            setConnue(null);
            setEventType("");
          }}
          libre={libre}
          onLibre={setLibre}
          nom={nom}
          onNom={setNom}
          date={date}
          onDate={setDate}
        />
      )}
      <label htmlFor={`${ids}-type`} style={{ fontWeight: 600 }}>Discipline</label>
      <select id={`${ids}-type`} className="tcn-input" style={CADRE_SELECT} value={eventType} disabled={kind === "race" && connue?.source === "course" && !libre} {...invalide("type")} onChange={(e) => setEventType(e.target.value)}>
        <option value="">{kind === "time" ? "Choisir…" : "Toutes disciplines"}</option>
        {EVENT_TYPE_OPTIONS.map((option) => (
          <option key={option.value} value={option.value}>{option.label}</option>
        ))}
      </select>
      <label htmlFor={`${ids}-cible`} style={{ fontWeight: 600 }}>
        {kind === "count" ? "Nombre d'épreuves visé" : kind === "race" ? "Temps visé (facultatif)" : "Temps cible"}
      </label>
      <Input
        id={`${ids}-cible`}
        inputMode={kind === "count" ? "numeric" : "text"}
        placeholder={kind === "count" ? "6" : "2:30:00"}
        value={cible}
        onChange={(e) => setCible(e.target.value)}
        {...invalide("cible")}
      />
      <label {...CIBLE}>
        <input type="checkbox" checked={major} onChange={(e) => setMajor(e.target.checked)} />
        Objectif majeur de la saison
      </label>
      <label {...CIBLE}>
        <input type="checkbox" checked={publique} onChange={(e) => setPublique(e.target.checked)} />
        Afficher sur ma fiche publique
      </label>
      {kind === "race" && (
        <div>
          <label {...CIBLE}>
            <input
              type="checkbox"
              checked={sharedWithClub}
              aria-describedby={`${ids}-club-aide`}
              onChange={(e) => setSharedWithClub(e.target.checked)}
            />
            Montrer au club que je prépare cette épreuve
          </label>
          <p id={`${ids}-club-aide`} style={{ margin: 0, fontSize: 13, color: "var(--tcn-text-muted)" }}>
            Votre nom et l&apos;épreuve s&apos;affichent sur la page Club jusqu&apos;à sa date. Réservé aux
            majeurs. Si votre date de naissance est inconnue, deux conditions : un résultat en catégorie adulte sur votre
            fiche, et aucun dans une épreuve ou une catégorie jeune, cadet ou junior, ni dans une catégorie inconnue du site.
          </p>
        </div>
      )}
      {message && <p id={idErreur} role="alert" style={{ margin: 0, color: "var(--tcn-danger)", fontSize: 13 }}>{message}</p>}
      <div style={{ display: "flex", gap: 10 }}>
        <Button type="submit" aria-disabled={enregistrer.isPending || undefined}>Enregistrer</Button>
        <Button type="button" variant="secondary" onClick={onCancel}>Annuler</Button>
      </div>
    </form>
  );
}

/** Épreuve cible : recherche parmi les épreuves à venir du calendrier et les importées de la saison en cours, sinon saisie libre. */
function ChoixEpreuve(props: {
  prefix: string;
  invalide: (champ: string) => object;
  connue: EpreuveConnue | null;
  onChoisir: (course: CourseBrief) => void;
  onChoisirCalendrier: (race: Race) => void;
  onChanger: () => void;
  libre: boolean;
  onLibre: (libre: boolean) => void;
  nom: string;
  onNom: (nom: string) => void;
  date: string;
  onDate: (date: string) => void;
}) {
  const ids = props.prefix;
  const [saisie, setSaisie] = useState("");
  const recherche = useDebounce(saisie.trim(), 300);
  const debut = currentSeason();
  // Le focus ne suit qu'un geste : à l'ouverture de la sorte, il reste sur la case radio.
  const [focuser, setFocuser] = useState(false);
  const resultats = useQuery({
    queryKey: ["season-goal-course-search", recherche, debut],
    queryFn: () =>
      apiClient.listCourses({
        name: recherche,
        date_from: `${debut}-09-01`,
        date_to: `${debut + 1}-08-31`,
        page_size: 8,
      }),
    enabled: !props.libre && !props.connue && recherche.length > 0,
  });

  const visibles = (resultats.data ?? []).filter((course) => !course.is_relay && course.is_reliable !== false);
  const calendrier = useCalendarRaces(!props.libre && !props.connue);
  const candidates = recherche ? goalCandidates(calendrier.data ?? [], recherche, new Date()) : [];
  const aVenir = candidates.slice(0, 8);
  const total = aVenir.length + visibles.length;

  function annonce(): string {
    if (!recherche) return "";
    if (resultats.isFetching) return "Recherche en cours…";
    if (total > 0) {
      const trouvees = `${total} ${total > 1 ? "épreuves trouvées" : "épreuve trouvée"}`;
      return candidates.length > aVenir.length ? `${trouvees}. Précisez le nom pour voir les autres.` : trouvees;
    }
    // « Aucune » is only true once the calendar has answered or failed.
    if (calendrier.isPending) return calendrier.isFetching ? "Recherche en cours…" : "";
    return resultats.data ? "Aucune épreuve de la saison ne correspond." : "";
  }

  if (props.libre) {
    return (
      <>
        <label htmlFor={`${ids}-nom`} style={{ fontWeight: 600 }}>Nom de l&apos;épreuve</label>
        <Input key="nom" id={`${ids}-nom`} maxLength={200} autoFocus={focuser} value={props.nom} {...props.invalide("nom")}
          onChange={(e) => props.onNom(e.target.value)} />
        <label htmlFor={`${ids}-date`} style={{ fontWeight: 600 }}>Date de l&apos;épreuve</label>
        <Input id={`${ids}-date`} type="date" value={props.date} {...props.invalide("date")}
          min={`${debut}-09-01`} max={`${debut + 1}-08-31`} onChange={(e) => props.onDate(e.target.value)} />
        <Button type="button" variant="secondary" size="sm" onClick={() => { setFocuser(true); props.onLibre(false); }}>
          Revenir à la recherche
        </Button>
      </>
    );
  }
  if (props.connue) {
    return (
      <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 10 }}>
        <strong>
          {props.connue.name}
          {props.connue.source === "calendar" ? `, ${formatDate(props.connue.date)}` : ""}
        </strong>
        <Button type="button" variant="secondary" size="sm" autoFocus={focuser} onClick={() => { setFocuser(true); props.onChanger(); }}>Changer d&apos;épreuve</Button>
      </div>
    );
  }
  return (
    <>
      <label htmlFor={`${ids}-recherche`} style={{ fontWeight: 600 }}>Rechercher une épreuve</label>
      <span id={`${ids}-aide`} style={{ fontSize: 13, color: "var(--tcn-text-muted)" }}>Saisissez une partie du nom</span>
      <Input key="recherche" id={`${ids}-recherche`} autoFocus={focuser} value={saisie} aria-describedby={`${ids}-aide`} {...props.invalide("recherche")} onChange={(e) => setSaisie(e.target.value)} />
      <p aria-live="polite" style={{ margin: 0, fontSize: 13, color: "var(--tcn-text-muted)" }}>{annonce()}</p>
      <p aria-live="polite" style={{ margin: 0, fontSize: 13, color: "var(--tcn-text-muted)" }}>
        {calendrier.isError ? "Le calendrier est indisponible : seules les épreuves importées sont proposées." : ""}
      </p>
      {resultats.error && (
        <p role="alert" style={{ margin: 0, color: "var(--tcn-danger)", fontSize: 13 }}>{resultats.error.message}</p>
      )}
      <ul style={{ listStyle: "none", padding: 0, margin: 0, display: "grid", gap: 6 }}>
        {aVenir.map((race) => (
          <li key={race.id} style={{ minWidth: 0 }}>
            <Button type="button" variant="secondary" size="sm" style={WRAP} onClick={() => { setFocuser(true); props.onChoisirCalendrier(race); }}>
              {race.name}, {formatDate(race.date)} (à venir{race.formats ? `, ${race.formats}` : ""})
            </Button>
          </li>
        ))}
        {visibles.map((course) => (
          <li key={course.id} style={{ minWidth: 0 }}>
            <Button type="button" variant="secondary" size="sm" style={WRAP} onClick={() => { setFocuser(true); props.onChoisir(course); }}>
              {course.name}{course.event_date ? `, ${formatDate(course.event_date)}` : ""} (importée{course.event_type ? `, ${eventTypeLabel(course.event_type)}` : ""})
            </Button>
          </li>
        ))}
      </ul>
      <Button type="button" variant="secondary" size="sm" style={WRAP} onClick={() => { setFocuser(true); props.onLibre(true); }}>
        Saisir l&apos;épreuve à la main
      </Button>
    </>
  );
}
