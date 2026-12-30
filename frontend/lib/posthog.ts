import type { CaptureResult, PostHog } from "posthog-js";
import { readConsent } from "@/lib/analytics-consent";

/**
 * PostHog n'est initialisé qu'avec token **et** hôte : seule la production les
 * porte. Tout appel à PostHog passe par cette garde, sans quoi un réglage
 * partiel appellerait une instance jamais démarrée.
 */
export function isPostHogEnabled(): boolean {
  return Boolean(process.env.NEXT_PUBLIC_POSTHOG_PROJECT_TOKEN && process.env.NEXT_PUBLIC_POSTHOG_HOST);
}

// Écrans réservés (#1904) : un événement lié à un élément ($autocapture, $rageclick, $dead_click,
// $dead_swipe...) emporte son texte et ses attributs, dont des `aria-label` qui citent un nom ou une
// adresse ; une copie aussi. Le tri se fait sur la forme de l'événement, pas sur son nom, pour couvrir
// les événements qu'une version future de posthog-js ajoutera. Filtré au seul point de sortie : tout
// écran futur sous ces chemins est couvert, comme les dialogues en portail qu'un `ph-no-capture` ne
// couvrirait pas. Sur les écrans jeunes (#1307), une erreur est jetée aussi : son message peut citer
// le nom d'un mineur.
const STAFF_PATH = /^\/(admin|benevoles|encadrement)(\/|$)/;
const YOUTH_PATH = /^\/encadrement\/jeunes(\/|$)/;
// Une visite guidée (activable à distance) décrit l'élément visé sous ses propres clés, sans `$elements`.
const ELEMENT_KEY = /^\$(elements(_chain)?|el_text|product_tour_step_element_\w+)$/;

// posthog-js envoie un clic mort jusqu'à 3 s après le geste : la page a pu changer entre-temps. La
// page vue émise à chaque navigation passe ici et date la sortie de l'écran réservé.
let lastPathname = "";
let leftStaffAt = 0;

function leaksStaffData({ event, properties, timestamp }: CaptureResult): boolean {
  const { pathname } = window.location;
  if (STAFF_PATH.test(lastPathname) && !STAFF_PATH.test(pathname)) leftStaffAt = Date.now();
  lastPathname = pathname;
  const capturedOnStaffPath = STAFF_PATH.test(pathname) || (timestamp !== undefined && timestamp.getTime() < leftStaffAt);
  if (!capturedOnStaffPath) return false;
  if (event === "$exception") return YOUTH_PATH.test(pathname);
  return event === "$copy_autocapture" || Object.keys(properties ?? {}).some((key) => ELEMENT_KEY.test(key));
}

// Query string et fragment (#1530) : `ResultsFilters` y pousse `name=`, `RaceFinishers` `q=`. Tri
// sur le nom de la clé, à toute profondeur, pour couvrir `$current_url`, `$referrer`, leurs copies
// `$initial_*` et `$session_entry_*`, `$external_click_url`, et les `navigationURL` et
// `attribution.url` des web vitals, le `attr__href` d'un lien cliqué et les fichiers d'une trace
// d'exception. `$elements_chain` et les cartes de chaleur portent l'URL ailleurs que dans une valeur.
const URL_KEY = /(url|referrer|href|filename|abs_path)$/i;

// Coupe aussi les liens relatifs (`/resultats?name=…`) ; laisse "$direct" intact.
const withoutQuery = (value: string) => value.split(/[?#]/, 1)[0];

function stripUrls(value: unknown, key = ""): unknown {
  if (key === "$elements_chain" && typeof value === "string") {
    return value.replace(/href="([^"?#]*)[^"]*"/g, 'href="$1"');
  }
  if (typeof value === "string") return URL_KEY.test(key) ? withoutQuery(value) : value;
  if (Array.isArray(value)) return value.map((item) => stripUrls(item, key));
  // Objets simples seuls : un `Date` (timestamp) ne se parcourt pas, `undefined` non plus.
  if (value === null || typeof value !== "object" || Object.getPrototypeOf(value) !== Object.prototype) return value;
  if (key === "$heatmap_data") {
    const byUrl: Record<string, unknown[]> = {};
    for (const [url, points] of Object.entries(value as Record<string, unknown[]>)) {
      (byUrl[withoutQuery(url)] ??= []).push(...points);
    }
    return byUrl;
  }
  return Object.fromEntries(Object.entries(value as object).map(([k, v]) => [k, stripUrls(v, k)]));
}

function init(posthog: PostHog): void {
  const granted = readConsent() === "granted";
  posthog.init(process.env.NEXT_PUBLIC_POSTHOG_PROJECT_TOKEN!, {
    api_host: "/ingest",
    ui_host: process.env.NEXT_PUBLIC_POSTHOG_HOST,
    // Option requise par PostHog
    defaults: "2026-01-30",
    // Sans accord (#1159) : mesure sans cookie ni stockage, identité hachée côté PostHog, exemptée de
    // consentement par la CNIL. Exige le mode sans cookie activé dans les réglages du projet PostHog.
    cookieless_mode: "on_reject",
    opt_out_capturing_by_default: true,
    // L'autocapture des clics n'est ouverte qu'à l'accord ; un accord donné après l'init la
    // démarre au chargement suivant.
    autocapture: granted,
    // Fixés ici plutôt que laissés aux réglages distants du projet : sans accord, ni coordonnées de
    // clics ni clics morts ne partent.
    capture_heatmaps: granted,
    capture_dead_clicks: granted,
    before_send: (event) => (!event || leaksStaffData(event) ? null : (stripUrls(event) as CaptureResult)),
    disable_session_recording: true,
    // Core Web Vitals (LCP, INP, CLS) fixés ici plutôt que laissés aux réglages distants (#1318).
    // Envoyés aussi en mode sans cookie, sans identifiant de session client.
    // L'attribution nomme l'élément qui bouge (#1874), par un sélecteur CSS sans texte. La liste
    // remplace le défaut de posthog-js, d'où INP et LCP à côté de CLS.
    capture_performance: { web_vitals: true, web_vitals_attribution: ["CLS", "INP", "LCP"] },
    // Capture les exceptions non gérées (Error Tracking)
    capture_exceptions: true,
    // Debug activé en développement seulement
    debug: process.env.NODE_ENV === "development",
  });
  if (granted) {
    posthog.opt_in_capturing({ captureEventName: false });
  } else if (posthog.get_explicit_consent_status() === "granted") {
    // Accord PostHog que le choix du site ne couvre plus (six mois écoulés, stockage effacé).
    posthog.reset();
    posthog.opt_out_capturing();
  }
}

// posthog-js pèse ~100 Ko gzip : chargé à part, jamais dans le JS initial des pages (#1394).
let instance: PostHog | null = null;
let loading: Promise<PostHog> | null = null;
let markLoaded: (posthog: PostHog) => void;
const loaded = new Promise<PostHog>((resolve) => (markLoaded = resolve));

function load(): Promise<PostHog> {
  loading ??= import("posthog-js").then(({ default: posthog }) => {
    init(posthog);
    instance = posthog;
    markLoaded(posthog);
    return posthog;
  });
  return loading;
}

/**
 * Seul accès à PostHog. Sans variables, rien n'est téléchargé. Avant la fin du
 * chargement, l'appel attend l'init, dans l'ordre d'émission ; après, il est
 * synchrone, ce que `login_initiated` exige (sendBeacon avant la navigation).
 */
export function withPostHog(call: (posthog: PostHog) => void): void {
  if (!isPostHogEnabled()) return;
  if (instance) call(instance);
  // Un échec de chargement (réseau, bloqueur) coupe la mesure, jamais la page.
  else load().then(call, () => {});
}

/**
 * Comme `withPostHog`, sans déclencher le chargement : pour un geste qui concerne aussi les visiteurs
 * anonymes et peut attendre le repos du navigateur (#1394).
 */
export function whenPostHogLoaded(call: (posthog: PostHog) => void): void {
  if (instance) call(instance);
  // `loading` d'abord : un chargement en cours servirait sinon cet appel avant ceux de `withPostHog`.
  else void (loading ?? loaded).then(call, () => {});
}

/**
 * `posthog.capture()` sans `posthog.init()` loggue un `console.error` PostHog
 * interne à chaque appel : la garde de `withPostHog` l'évite à chacun des
 * sites d'appel.
 */
export function captureEvent(...args: Parameters<PostHog["capture"]>) {
  withPostHog((posthog) => posthog.capture(...args));
}
