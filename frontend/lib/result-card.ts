/**
 * Cartes à partager, rendues en PNG dans le navigateur : la seule ligne de
 * l'adhérent (#1371), ou sa saison (#1961).
 *
 * Trois temps séparés pour pouvoir passer le dessin côté serveur (`next/og`) si
 * les appareils des adhérents s'avèrent trop lents : le modèle (données pures),
 * le dessin (un contexte 2D quelconque), le téléchargement (navigateur seul).
 */
import { CLUB_NAME } from "@/lib/club";
import { eventTypeLabel } from "@/lib/constants";
import { participationStatusLabel } from "@/lib/labels";
import type { AthleteBrief, Participation } from "@/lib/types";
import { isPodium } from "@/lib/utils/club-aggregate";
import { ordinalFr, plural } from "@/lib/utils/format";
import { isNonFinisher } from "@/lib/utils/raceOrder";
import { seasonLabel } from "@/lib/utils/season";

export const CARD_WIDTH = 1080;
export const CARD_HEIGHT = 1350;

export interface ResultCardModel {
  club: string;
  event: string;
  date: string;
  discipline: string;
  athlete: string;
  /** Le temps, ou le statut d'un non-finisher (« Abandon »). */
  result: string;
  ranks: string[];
}

/** Ce que la carte dit : rien au delà de la ligne de l'adhérent, aucun tiers. */
export function resultCardModel(participation: Participation): ResultCardModel {
  const { athlete, course } = participation;
  const statut = (participation.status ?? "").toUpperCase();
  const abandon = isNonFinisher(statut);
  const ranks: string[] = [];
  if (!abandon && participation.rank_overall) ranks.push(`${ordinalFr(participation.rank_overall)} au scratch`);
  if (!abandon && participation.rank_category && participation.category) {
    ranks.push(`${ordinalFr(participation.rank_category)} en catégorie ${participation.category}`);
  }
  return {
    club: CLUB_NAME,
    event: course.name,
    date: longDate(course.event_date),
    discipline: eventTypeLabel(course.event_type),
    athlete: [athlete.prenom, athlete.nom].filter(Boolean).join(" "),
    result: abandon
      ? participationStatusLabel(statut as "DNF" | "DNS" | "DSQ")
      : participation.total_time ?? "",
    ranks,
  };
}

function longDate(iso: string | null): string {
  const m = iso?.match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (!m) return "";
  return new Date(+m[1], +m[2] - 1, +m[3]).toLocaleDateString("fr-FR", {
    day: "numeric",
    month: "long",
    year: "numeric",
  });
}

export interface CardFonts {
  display: string;
  body: string;
}

const MARGE = 96;

function drawBackground(ctx: CanvasRenderingContext2D): void {
  // `--tcn-orange-grad` : le dégradé de marque qui porte du texte blanc (#299).
  const fond = ctx.createLinearGradient(0, 0, CARD_WIDTH, CARD_HEIGHT);
  fond.addColorStop(0, "#d64000");
  fond.addColorStop(1, "#b83a00");
  ctx.fillStyle = fond;
  ctx.fillRect(0, 0, CARD_WIDTH, CARD_HEIGHT);
  ctx.fillStyle = "#ffffff";
  ctx.textBaseline = "alphabetic";
}

/** Dessine la carte sur `ctx`, supposé de `CARD_WIDTH` × `CARD_HEIGHT`. */
export function drawResultCard(ctx: CanvasRenderingContext2D, model: ResultCardModel, fonts: CardFonts): void {
  drawBackground(ctx);

  // Raccourci CSS : graisse, taille, puis famille ; un autre ordre est ignoré par le canvas.
  const ligne = (texte: string, taille: number, police: string, y: number, graisse = "") => {
    ctx.font = `${graisse ? `${graisse} ` : ""}${taille}px ${police}`;
    ctx.fillText(texte, MARGE, y, CARD_WIDTH - 2 * MARGE);
  };

  ligne(model.club.toUpperCase(), 40, fonts.body, 170, "600");
  ligne(model.event, 76, fonts.display, 330);
  ligne([model.discipline, model.date].filter(Boolean).join(" · "), 44, fonts.body, 410);
  ligne(model.athlete, 96, fonts.display, 700);
  ligne(model.result, 200, fonts.display, 940);
  model.ranks.forEach((rang, i) => ligne(rang, 56, fonts.body, 1090 + i * 80, "600"));
}

export interface SeasonCardModel {
  club: string;
  athlete: string;
  season: string;
  races: number;
  podiums: number;
  best: { rank: string; event: string; details: string } | null;
}

/**
 * Récap d'une saison (#1961), à partir des lignes validées de l'athlète. Ni
 * `team_name` ni `teammates` ne sont lus : l'image ne nomme aucun tiers.
 */
export function seasonCardModel(athlete: AthleteBrief, season: number, results: Participation[]): SeasonCardModel {
  return {
    club: CLUB_NAME,
    athlete: [athlete.prenom, athlete.nom].filter(Boolean).join(" "),
    season: seasonLabel(season),
    races: results.length,
    podiums: results.filter((p) => isPodium(p)).length,
    best: bestResult(results),
  };
}

/** La plus petite place, tous classements confondus ; à égalité, scratch, sexe puis catégorie. */
function bestResult(results: Participation[]): SeasonCardModel["best"] {
  const places = results
    .filter((p) => !isNonFinisher((p.status ?? "").toUpperCase()))
    .flatMap((p) => [
      { p, place: p.rank_overall, ordre: 0, classement: "au scratch" },
      { p, place: p.rank_gender, ordre: 1, classement: "au classement par sexe" },
      { p, place: p.category ? p.rank_category : null, ordre: 2, classement: `en catégorie ${p.category}` },
    ])
    .flatMap(({ place, ...reste }) => (place ? [{ place, ...reste }] : []))
    .sort((a, b) => a.place - b.place || a.ordre - b.ordre);
  if (places.length === 0) return null;
  const { p, place, classement } = places[0];
  return {
    rank: `${ordinalFr(place)} ${classement}`,
    event: p.course.name,
    details: [eventTypeLabel(p.course.event_type), longDate(p.course.event_date)].filter(Boolean).join(" · "),
  };
}

/** Comme `drawResultCard` ; un texte trop large réduit sa taille au lieu d'être écrasé. */
export function drawSeasonCard(ctx: CanvasRenderingContext2D, model: SeasonCardModel, fonts: CardFonts): void {
  drawBackground(ctx);
  const largeur = CARD_WIDTH - 2 * MARGE;
  const ligne = (texte: string, taille: number, police: string, y: number, graisse = "", x = MARGE, place = largeur) => {
    const police_css = (px: number) => `${graisse ? `${graisse} ` : ""}${px}px ${police}`;
    ctx.font = police_css(taille);
    const mesure = ctx.measureText(texte).width;
    if (mesure > place) ctx.font = police_css(Math.floor((taille * place) / mesure));
    ctx.fillText(texte, x, y, place);
  };

  ligne(model.club.toUpperCase(), 40, fonts.body, 170, "600");
  ligne(model.athlete, 96, fonts.display, 330);
  ligne(model.season, 48, fonts.body, 410);
  const chiffre = (n: number, mot: string, x: number) => {
    ligne(String(n), 200, fonts.display, 700, "", x, largeur / 2);
    ligne(plural(n, mot), 48, fonts.body, 775, "600", x, largeur / 2);
  };
  chiffre(model.races, "épreuve", MARGE);
  chiffre(model.podiums, "podium", CARD_WIDTH / 2);
  if (!model.best) return;
  ligne("MEILLEUR RÉSULTAT", 40, fonts.body, 950, "600");
  ligne(model.best.rank, 80, fonts.display, 1060);
  ligne(model.best.event, 56, fonts.body, 1150, "600");
  ligne(model.best.details, 44, fonts.body, 1220);
}

/** Rend la carte dans un canvas hors DOM et la télécharge en PNG. */
export function downloadResultCard(model: ResultCardModel, fileName: string): Promise<void> {
  return downloadCard((ctx, fonts) => drawResultCard(ctx, model, fonts), fileName);
}

export function downloadSeasonCard(model: SeasonCardModel, fileName: string): Promise<void> {
  return downloadCard((ctx, fonts) => drawSeasonCard(ctx, model, fonts), fileName);
}

async function downloadCard(
  draw: (ctx: CanvasRenderingContext2D, fonts: CardFonts) => void,
  fileName: string,
): Promise<void> {
  const canvas = document.createElement("canvas");
  canvas.width = CARD_WIDTH;
  canvas.height = CARD_HEIGHT;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("Le navigateur ne sait pas dessiner l'image.");
  // Les polices de la page (`next/font`), chargées avant de dessiner.
  const style = getComputedStyle(document.body);
  const fonts = {
    display: style.getPropertyValue("--font-anton").trim() || "sans-serif",
    body: style.getPropertyValue("--font-barlow").trim() || "sans-serif",
  };
  // `ready` n'attend que les polices déjà demandées par la page : charger celles de la carte.
  await Promise.all([`96px ${fonts.display}`, `600 56px ${fonts.body}`, `44px ${fonts.body}`]
    .map((font) => document.fonts?.load(font).catch(() => [])));
  draw(ctx, fonts);
  const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/png"));
  if (!blob) throw new Error("L'image n'a pas pu être produite.");
  const url = URL.createObjectURL(blob);
  const lien = document.createElement("a");
  lien.href = url;
  lien.download = fileName;
  lien.click();
  // Révoquée au tour suivant : Safari perd le téléchargement si l'URL tombe dans le même tour.
  setTimeout(() => URL.revokeObjectURL(url), 0);
}
