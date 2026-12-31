// Pas de `"use client"` ici : ce module n'est importé que par `AppNav`, qui
// porte la directive. L'ajouter en ferait un **point d'entrée** client, dont
// Next exige des props sérialisables — or ce composant prend deux callbacks.
import Link from "next/link";
import { useCallback, useEffect, useId, useState, useSyncExternalStore } from "react";
import { AnnonceStatut, Avatar, Input, Modal } from "@/components/tcn";
import { EmptyState } from "@/components/ui/empty-state";
import { ApiError, apiClient } from "@/lib/api/client";
import { formatAttente, motCompte, plural } from "@/lib/utils/format";
import { serializeSeasons } from "@/lib/utils/season";
import { foldAccents } from "@/lib/utils/text";
import type { AthleteSearchResult } from "@/lib/types";

/**
 * Athlète retenu en session, mémorisé d'une visite à l'autre.
 *
 * `prenom` et `nom` restent **séparés**, comme l'API les donne. Les aplatir en
 * un seul libellé obligeait ses lecteurs à redécouper le prénom, et « Jean Gael »
 * y perdait sa seconde moitié quand « Jean-Gaël » passait entier (#264).
 */
export type PickedAthlete = { id: number; prenom: string; nom: string };

/** `search` navigue seulement ; `select` désigne « mon athlète » (#952). */
export type PickerMode = "search" | "select";

const STORE = "tcn-athlete";

/**
 * Émis sur `window` après toute écriture effective du stock, pour que
 * `AppNav` (ou tout autre abonné) se resynchronise sans rechargement de page
 * — notamment depuis le bouton de sélection de la page profil (#323). Pas de
 * payload : les abonnés relisent `readAthlete()`, seule source de vérité.
 */
export const ATHLETE_CHANGED_EVENT = "tcn-athlete-changed";

/**
 * Émis sur `window` pour demander l'ouverture de la palette de sélection
 * (#502, revue UI/UX item 11). L'abonné (`AppNav`, seul à porter l'état de la
 * modale) l'ouvre ; un `CustomEvent` peut porter en `detail` le texte de départ
 * de la recherche (#2297). Appelant : l'invitation de Mon espace, qui n'a par elle-même ni route ni état pour ouvrir la
 * palette quand l'athlète retenu a disparu ; #503 et #504 en auront besoin
 * aussi.
 */
export const OPEN_PICKER_EVENT = "tcn-athlete-open-picker";

/**
 * Demande la palette pour trouver sa fiche, préremplie du nom du compte (#2297). Un seul mot
 * est souvent un identifiant (GitHub), qui ne trouverait personne.
 */
export function openRecordSearch(displayName: string | null | undefined): void {
  const words = displayName?.trim().split(/\s+/) ?? [];
  window.dispatchEvent(new CustomEvent(OPEN_PICKER_EVENT, { detail: words.length >= 2 ? words.join(" ") : "" }));
}

/** Nom d'usage — `filter` couvre l'athlète dont un des deux champs est vide. */
export function nomComplet(athlete: { prenom: string; nom: string }): string {
  return [athlete.prenom, athlete.nom].filter(Boolean).join(" ");
}

/**
 * Le stock est éditable par l'utilisateur : une valeur JSON-valide mais de
 * mauvaise forme ferait planter l'affichage ou router vers
 * `/athletes/undefined`. On la traite comme une absence de choix — ce qui
 * couvre aussi les stocks écrits avant #264, de forme `{ id, name }` : leur
 * porteur re-sélectionne son athlète une fois.
 */
export function readAthlete(): PickedAthlete | null {
  try {
    const valeur: unknown = JSON.parse(window.localStorage.getItem(STORE) ?? "null");
    const candidat = valeur as PickedAthlete | null;
    return typeof candidat?.id === "number" &&
      typeof candidat?.prenom === "string" &&
      typeof candidat?.nom === "string"
      ? candidat
      : null;
  } catch {
    return null;
  }
}

export function writeAthlete(a: PickedAthlete) {
  try {
    window.localStorage.setItem(STORE, JSON.stringify(a));
    window.dispatchEvent(new Event(ATHLETE_CHANGED_EVENT));
  } catch {
    /* mode privé, quota : le choix vaut alors pour la session en cours seule. */
  }
}

/** Relâche l'athlète retenu — bouton de la page profil (#323). */
export function clearAthlete() {
  try {
    window.localStorage.removeItem(STORE);
    window.dispatchEvent(new Event(ATHLETE_CHANGED_EVENT));
  } catch {
    /* mode privé, quota : rien à relâcher côté stock. */
  }
}

/** Abonnement au stock — référence stable, exigée par `useSyncExternalStore`. */
function subscribeAthlete(onChange: () => void): () => void {
  window.addEventListener(ATHLETE_CHANGED_EVENT, onChange);
  return () => window.removeEventListener(ATHLETE_CHANGED_EVENT, onChange);
}

/**
 * L'athlète affiché est-il l'athlète retenu ? Côté client uniquement.
 *
 * Le stock vit en `localStorage` : **aucun rendu serveur ne le connaît**.
 * L'arbitrage du cluster #467 est de le lire là où il vit plutôt que d'en
 * miroiter une copie en cookie — le détail du raisonnement est dans
 * `docs/frontend/athlete-retenu.md`. `useSyncExternalStore` porte exactement les deux
 * instantanés que cela demande : `false` au rendu serveur, la lecture réelle
 * dès l'hydratation, et une resynchronisation sur l'événement du stock sans
 * `useEffect` ni état local.
 *
 * Un booléen, pas l'athlète : `getSnapshot` doit rendre une valeur stable d'un
 * appel à l'autre, or `readAthlete()` reconstruit un objet à chaque lecture.
 */
export function useIsSelectedAthlete(id: number): boolean {
  return useSyncExternalStore(
    subscribeAthlete,
    useCallback(() => readAthlete()?.id === id, [id]),
    () => false,
  );
}

/**
 * Dernier instantané du stock, mémorisé au niveau du module.
 *
 * `useSyncExternalStore` compare le retour de `getSnapshot` au précédent avec
 * `Object.is` : rendre le résultat de `readAthlete()`, qui reconstruit un
 * objet à chaque lecture, ferait rendre React en boucle. On ne ré-analyse donc
 * que si la chaîne brute a changé — la clé de cache est le texte du stock,
 * seule chose qui change vraiment.
 */
let cachedRaw: string | null = null;
let cachedAthlete: PickedAthlete | null = null;

function snapshotAthlete(): PickedAthlete | null {
  let brut: string | null;
  try {
    brut = window.localStorage.getItem(STORE);
  } catch {
    // Mode privé, quota : pas de stock lisible, donc pas d'athlète retenu.
    return null;
  }
  if (brut !== cachedRaw) {
    cachedRaw = brut;
    cachedAthlete = readAthlete();
  }
  return cachedAthlete;
}

/**
 * L'athlète retenu lui-même, côté client uniquement — le pendant de
 * `useIsSelectedAthlete` pour les écrans qui ont besoin de son **nom** et non
 * d'un booléen : la pastille de `/resultats`, le saut
 * vers sa ligne dans un classement (#503) et l'invitation de Mon espace. Même arbitrage qu'en #467 : le stock se lit là où
 * il vit, jamais par un cookie miroir — `null` au rendu serveur, la lecture
 * réelle dès l'hydratation (`docs/frontend/athlete-retenu.md`).
 */
export function useSelectedAthlete(): PickedAthlete | null {
  return useSyncExternalStore(subscribeAthlete, snapshotAthlete, () => null);
}

/** Nombre d'athlètes affichés. Au-delà, la région de statut annonce « plus de
 *  12 » plutôt que d'en cacher silencieusement (défaut 4/5, #484). */
const PAGE_SIZE = 12;

/**
 * Ce que la palette dit d'une recherche qui n'a pas abouti (#953) : un échec
 * n'est jamais « aucun athlète trouvé », l'adhérent en conclurait qu'il n'est
 * pas dans la base.
 */
function echecRecherche(erreur: unknown): { titre: string; detail: string; accesManquant: boolean } {
  const status = erreur instanceof ApiError ? erreur.status : null;
  if (status === 401) {
    return {
      titre: "Accès au site requis",
      detail: "Votre accès au site a expiré ou n'est pas encore ouvert. Saisissez le code d'accès du club pour rechercher un athlète.",
      accesManquant: true,
    };
  }
  if (status === 429) {
    const attente = (erreur as ApiError).retryAfter;
    return {
      titre: "Trop de recherches d'affilée",
      detail: attente ? `Réessayez dans ${formatAttente(attente)}.` : "Réessayez dans un instant.",
      accesManquant: false,
    };
  }
  return {
    titre: "Recherche indisponible",
    detail: "Le service ne répond pas pour le moment. Réessayez dans un instant.",
    accesManquant: false,
  };
}

/** Un écran que la palette ⌘K peut ouvrir (#1246), déjà filtré par `estVisible`. */
export type ScreenLink = { label: string; href: string; context: string };

/**
 * Recherche d'un athlète du club. Interroge l'API à partir de **2 caractères**,
 * après 250 ms de silence, et plafonne à 12 résultats.
 *
 * En mode recherche, elle mène aussi aux écrans de la nav dont le libellé
 * contient la saisie (#1246) : filtrés sur place, sans requête, et en liens
 * plutôt qu'en options du combobox. Celui-ci porte les athlètes, puis la
 * recherche de la saisie dans les épreuves (#2052).
 */
export function AthletePicker({
  mode,
  onClose,
  onPick,
  screens = [],
  initialQuery = "",
}: {
  mode: PickerMode;
  onClose: () => void;
  onPick: (athlete: PickedAthlete) => void;
  screens?: ScreenLink[];
  /** Posé sélectionné dans le champ, donc remplacé dès la frappe (#2297). */
  initialQuery?: string;
}) {
  const [query, setQuery] = useState(initialQuery);
  const [rows, setRows] = useState<AthleteSearchResult[]>([]);
  // Vrai d'emblée avec un texte de départ, sinon « aucun résultat » clignote avant la requête.
  const [loading, setLoading] = useState(initialQuery.length >= 2);
  const [erreur, setErreur] = useState<unknown>(null);
  const [tentative, setTentative] = useState(0);
  // Un 429 donne son délai : « Réessayer » reste inerte tant qu'il court, le
  // texte à côté demande d'attendre.
  const [attenteEnCours, setAttenteEnCours] = useState(false);
  const [actif, setActif] = useState(-1);
  const [rowsVues, setRowsVues] = useState(rows);
  if (rows !== rowsVues) {
    setRowsVues(rows);
    setActif(-1);
  }
  const listboxId = useId();
  const optionId = (id: number) => `${listboxId}-${id}`;
  const visibles = rows.slice(0, PAGE_SIZE);
  const designation = mode === "select";

  // `/resultats` n'a pas de valeur « toutes saisons » : sans `seasons`, il s'en tient à la saison en cours.
  const [seasons, setSeasons] = useState<number[]>([]);
  useEffect(() => {
    if (designation) return;
    let cancelled = false;
    apiClient
      .listSeasons()
      .then((found) => {
        if (!cancelled) setSeasons(found.map((s) => s.start_year));
      })
      // Sans la liste, pas de ligne : un lien limité à la saison en cours tromperait.
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [designation]);

  useEffect(() => {
    const q = query.trim();
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setErreur(null);
    if (q.length < 2) {
      setRows([]);
      return;
    }
    let cancelled = false;
    setLoading(true);
    const t = setTimeout(async () => {
      try {
        const found = await apiClient.searchAthletes(q, PAGE_SIZE + 1);
        if (!cancelled) setRows(found);
      } catch (e) {
        if (!cancelled) {
          setRows([]);
          setErreur(e);
          setAttenteEnCours(e instanceof ApiError && e.status === 429 && !!e.retryAfter);
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }, 250);
    return () => {
      cancelled = true;
      clearTimeout(t);
    };
  }, [query, tentative]);

  useEffect(() => {
    if (!attenteEnCours || !(erreur instanceof ApiError) || !erreur.retryAfter) return;
    const t = setTimeout(() => setAttenteEnCours(false), erreur.retryAfter * 1000);
    return () => clearTimeout(t);
  }, [attenteEnCours, erreur]);

  const choisir = (a: AthleteSearchResult) => onPick({ id: a.id, prenom: a.prenom, nom: a.nom });

  const q = query.trim();
  const nothingForInitialQuery = initialQuery !== "" && query === initialQuery;
  const withScreens = !designation && screens.length > 0;
  const matchedScreens = !withScreens || q.length < 2 ? [] : screens.filter((e) => foldAccents(e.label).includes(foldAccents(q)));
  const eventHref =
    !designation && q.length >= 2 && seasons.length > 0
      ? `/resultats?${new URLSearchParams({ event_name: q, seasons: serializeSeasons(seasons) })}`
      : null;
  const eventOptionId = `${listboxId}-events`;
  const optionIds = [...visibles.map((a) => optionId(a.id)), ...(eventHref ? [eventOptionId] : [])];
  // Un seul résultat à l'écran est actif d'office, pour qu'Entrée soit prévisible. Pas pendant un
  // chargement, où il répond encore à la saisie précédente.
  const onlyResult =
    (rows.length === 1 || (rows.length === 0 && eventHref !== null && erreur === null)) && matchedScreens.length === 0 && !loading;
  const activeIndex = actif >= 0 ? actif : onlyResult ? 0 : -1;
  const actifId: string | undefined = optionIds[activeIndex];
  useEffect(() => {
    if (actifId) document.getElementById(actifId)?.scrollIntoView?.({ block: "nearest" });
  }, [actifId]);
  const echec = q.length >= 2 && !loading && erreur !== null ? echecRecherche(erreur) : null;
  // Les écrans trouvés se comptent en tête : « Aucun athlète trouvé » seul
  // contredirait la liste d'écrans affichée juste dessous.
  const screensFound =
    matchedScreens.length > 0 ? `${motCompte(matchedScreens.length, "écran")}, ` : "";
  const statut =
    q.length < 2
      ? "Saisissez au moins 2 lettres"
      : loading
        ? "Recherche…"
        : echec
          ? echec.titre
          : visibles.length === 0
          ? nothingForInitialQuery
            ? "Aucune fiche à ce nom"
            : (screensFound ? `${screensFound}aucun athlète` : "Aucun athlète trouvé") +
              (eventHref ? ", recherche dans les épreuves proposée" : "")
          : screensFound + (rows.length > PAGE_SIZE
            ? `${screensFound ? "plus" : "Plus"} de ${PAGE_SIZE} athlètes trouvés, précisez la recherche`
            : `${motCompte(visibles.length, "athlète")} ${plural(visibles.length, "trouvé")}`);

  return (
    <Modal
      eyebrow={designation ? "Mon athlète" : "Athlètes"}
      title={designation ? "Sélectionnez votre nom" : "Rechercher un athlète"}
      onClose={onClose}
      width={520}
      footer={
        designation ? (
          <div style={{ fontSize: 13, color: "var(--tcn-text-faint)", textAlign: "center" }}>
            Vous pourrez ensuite faire le lien avec « C&apos;est moi ».
          </div>
        ) : null
      }
    >
      <Input
        icon={<span>⌕</span>}
        value={query}
        autoFocus
        onFocus={(e) => {
          if (query === initialQuery) e.target.select();
        }}
        onChange={(e) => setQuery(e.target.value)}
        role="combobox"
        aria-label={withScreens ? "Rechercher un nom ou un écran" : "Rechercher un athlète"}
        aria-autocomplete="list"
        aria-expanded={optionIds.length > 0}
        aria-controls={optionIds.length > 0 ? listboxId : undefined}
        aria-activedescendant={actifId}
        onKeyDown={(e) => {
          if (optionIds.length === 0) return;
          if (e.key === "ArrowDown") {
            e.preventDefault();
            setActif(Math.min(activeIndex + 1, optionIds.length - 1));
          } else if (e.key === "ArrowUp") {
            e.preventDefault();
            setActif(Math.max(activeIndex - 1, 0));
          } else if (e.key === "Enter" && actifId) {
            e.preventDefault();
            const choix = visibles[activeIndex];
            if (choix) choisir(choix);
            else document.getElementById(eventOptionId)?.click();
          }
        }}
        placeholder={withScreens ? "Rechercher un nom ou un écran…" : "Rechercher un nom…"}
      />
      <AnnonceStatut texte={statut} busy={loading} />
      <div style={{ marginTop: 8 }}>
        {matchedScreens.length > 0 && (
          <ul aria-label="Écrans" style={{ listStyle: "none", margin: "0 0 8px", padding: 0 }}>
            {matchedScreens.map((e) => (
              <li key={e.href}>
                <Link
                  href={e.href}
                  onClick={onClose}
                  className="hover:bg-[var(--tcn-fill)] focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-[var(--tcn-orange)]"
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 14,
                    minHeight: 44,
                    padding: "8px 14px",
                    borderRadius: 12,
                    textDecoration: "none",
                  }}
                >
                  <div style={{ flex: 1 }}>
                    <div style={{ fontWeight: 700, color: "var(--tcn-ink)", fontSize: 15 }}>{e.label}</div>
                    <div style={{ fontSize: 13, color: "var(--tcn-text-muted)" }}>{e.context}</div>
                  </div>
                  <span aria-hidden="true" style={{ color: "var(--tcn-text-disabled)", fontSize: 18 }}>→</span>
                </Link>
              </li>
            ))}
          </ul>
        )}
        {optionIds.length > 0 && (
          <div role="listbox" id={listboxId} aria-label={eventHref ? "Athlètes et épreuves" : "Athlètes trouvés"}>
            {visibles.map((a, i) => {
              const fullName = nomComplet(a);
              const club = a.club ?? "Sans club";
              const epreuves = motCompte(a.participation_count, "épreuve");
              return (
                <div
                  key={a.id}
                  id={optionId(a.id)}
                  role="option"
                  aria-selected={i === activeIndex}
                  aria-label={`${designation ? "Choisir" : "Ouvrir la fiche de"} ${fullName}, ${club}, ${epreuves}`}
                  onClick={() => choisir(a)}
                  onMouseEnter={() => setActif(i)}
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 14,
                    padding: "11px 14px",
                    borderRadius: 12,
                    cursor: "pointer",
                    background: i === activeIndex ? "var(--tcn-fill)" : "transparent",
                    // Le fond seul est à 1,11:1 : l'option active doit rester visible au clavier.
                    outline: i === activeIndex ? "2px solid var(--tcn-orange)" : undefined,
                    outlineOffset: -2,
                  }}
                >
                  <Avatar name={fullName} size={40} />
                  <div style={{ flex: 1 }}>
                    <div style={{ fontWeight: 700, color: "var(--tcn-ink)", fontSize: 15 }}>{fullName}</div>
                    <div style={{ fontSize: 13, color: "var(--tcn-text-muted)" }}>
                      {club} · {epreuves}
                    </div>
                  </div>
                  <span style={{ color: "var(--tcn-text-disabled)", fontSize: 18 }}>→</span>
                </div>
              );
            })}
            {eventHref && (
              <Link
                href={eventHref}
                id={eventOptionId}
                role="option"
                aria-selected={activeIndex === visibles.length}
                // Atteinte aux flèches, comme les autres options.
                tabIndex={-1}
                onClick={onClose}
                onMouseEnter={() => setActif(visibles.length)}
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 14,
                  minHeight: 44,
                  padding: "11px 14px",
                  borderRadius: 12,
                  textDecoration: "none",
                  background: activeIndex === visibles.length ? "var(--tcn-fill)" : "transparent",
                  outline: activeIndex === visibles.length ? "2px solid var(--tcn-orange)" : undefined,
                  outlineOffset: -2,
                }}
              >
                <span style={{ flex: 1, minWidth: 0, overflowWrap: "anywhere", fontWeight: 700, color: "var(--tcn-ink)", fontSize: 15 }}>
                  Chercher « {q} » dans les épreuves
                </span>
                <span aria-hidden="true" style={{ color: "var(--tcn-text-disabled)", fontSize: 18 }}>→</span>
              </Link>
            )}
          </div>
        )}
        {!loading && rows.length > PAGE_SIZE && (
          <p style={{ margin: "8px 14px 0", fontSize: 13, color: "var(--tcn-text-muted)" }}>
            {statut}
          </p>
        )}
        {echec && (
          <EmptyState
            bare
            title={echec.titre}
            description={echec.detail}
            action={
              <div style={{ display: "flex", gap: 16, justifyContent: "center", flexWrap: "wrap" }}>
                {echec.accesManquant && (
                  <a href="/acces" className="tcn-lien-action tcn-lien-action--tactile">
                    Saisir le code d&apos;accès
                  </a>
                )}
                {/* Sur un 401, relancer la même requête sans code d'accès n'y changerait rien. */}
                {!echec.accesManquant && (
                  <button
                    type="button"
                    className="tcn-lien-action tcn-lien-action--tactile"
                    aria-disabled={attenteEnCours || undefined}
                    onClick={() => {
                      if (!attenteEnCours) setTentative((n) => n + 1);
                    }}
                  >
                    Réessayer
                  </button>
                )}
              </div>
            }
          />
        )}
        {query.trim().length >= 2 && !loading && !echec && rows.length === 0 && matchedScreens.length === 0 && (
          <EmptyState
            bare
            title={nothingForInitialQuery ? "Aucune fiche à ce nom" : "Aucun athlète trouvé"}
            description={
              nothingForInitialQuery
                ? "Essayez votre nom de famille seul. Sans résultat publié, votre fiche n'existe pas encore."
                : designation
                  ? "Votre fiche apparaîtra avec votre premier résultat publié."
                  : undefined
            }
            action={
              <div style={{ display: "flex", gap: 16, justifyContent: "center", alignItems: "center", flexWrap: "wrap" }}>
                {designation && (
                  <Link href="/ajouter" onClick={onClose} className="tcn-lien-action tcn-lien-action--tactile">
                    Ajouter une épreuve
                  </Link>
                )}
                <button
                  type="button"
                  onClick={() => setQuery("")}
                  className="tcn-cible-tactile"
                  style={{ background: "none", border: "none", padding: 0, font: "inherit", fontWeight: 700, color: "var(--tcn-ink)", cursor: "pointer" }}
                >
                  Effacer la recherche
                </button>
              </div>
            }
          />
        )}
        {query.trim().length < 2 && (
          <div style={{ padding: 30, textAlign: "center", color: "var(--tcn-text-faint)", fontSize: 14 }}>
            {designation
              ? "Saisissez au moins 2 lettres de votre nom."
              : withScreens
                ? "Saisissez au moins 2 lettres d'un nom, d'un écran ou d'une épreuve."
                : "Saisissez au moins 2 lettres d'un nom ou d'une épreuve."}
          </div>
        )}
      </div>
    </Modal>
  );
}
