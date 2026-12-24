import Link from "next/link";
import type { CSSProperties, ReactNode } from "react";

/**
 * Taille de la valeur décidée dès le rendu serveur (#1874) : plafonnée par la largeur de la tuile
 * (`cqi`), pour que le mot le plus long tienne (#1540). Les poids sont les chasses d'Anton, en em.
 */
function fittedFontSize(base: number, value: ReactNode): number | string {
  if (typeof value !== "string" && typeof value !== "number") return base;
  // Coupure aux seules espaces sécables : « 12 345 » groupé par `formatCount` reste un mot.
  const ems = String(value)
    .split(" ")
    .map((word) => [...word].reduce((sum, char) => sum + (char === "M" || char === "W" ? 0.75 : 0.5), 0));
  return `max(24px, min(${base}px, ${Number((100 / Math.max(...ems, 0.5)).toFixed(1))}cqi))`;
}

/** Tuile KPI TCN. `hero` utilise le dégradé orange ; `hint` ajoute une sous-ligne, variant `default` uniquement (silencieusement ignoré en `hero`). */
export function StatCard({
  label,
  value,
  icon = null,
  accent = true,
  valueColor = "var(--tcn-ink)",
  delta = null,
  hint = null,
  variant = "default",
  style,
  valueFontSize,
  href,
  linkLabel,
}: {
  label?: ReactNode;
  value?: ReactNode;
  icon?: ReactNode;
  accent?: boolean;
  valueColor?: string;
  delta?: ReactNode;
  hint?: ReactNode;
  variant?: "default" | "hero";
  style?: CSSProperties;
  /** Override ciblé de la taille du `value` en variant `default` (voir `TuileResume.valueFontSize`). */
  valueFontSize?: number;
  /** Rend toute la tuile cliquable, variant `default` uniquement. */
  href?: string;
  /** Destination du lien, lue par les lecteurs d'écran après le contenu de la tuile. */
  linkLabel?: string;
}) {
  if (variant === "hero") {
    return (
      <div
        style={{
          position: "relative",
          overflow: "hidden",
          padding: "28px 26px",
          background: "var(--tcn-orange-grad)",
          borderRadius: "var(--tcn-radius-3xl)",
          boxShadow: "var(--tcn-shadow-orange-xl)",
          // La grille du tableau de bord (`app/(public_restricted)/mon-espace/page.tsx`)
          // peut faire de cette carte le voisin de colonnes plus hautes : sans
          // `flex`, le contenu restait empilé en haut du `block` et laissait un
          // vide en bas dès que la carte dépassait sa hauteur naturelle (#688).
          // `value` grandit pour occuper l'espace disponible et se centre
          // verticalement dedans ; le libellé reste ancré en haut, la pastille
          // en bas (`alignSelf: flex-start` l'empêche d'être étirée en largeur
          // par le `stretch` par défaut de l'axe transverse).
          display: "flex",
          flexDirection: "column",
          ...style,
        }}
      >
        <div
          style={{
            position: "absolute",
            right: -30,
            bottom: -30,
            width: 140,
            height: 140,
            borderRadius: 999,
            background: "rgba(255,255,255,.12)",
          }}
        />
        {/* Les trois textes sont en **blanc plein**, y compris le libellé qui
            n'était qu'à 85 % d'opacité : la hiérarchie passe à la taille et aux
            capitales, pas à l'opacité. C'est le dégradé qui a été assombri pour
            que le blanc tienne — 4,57:1 à l'extrémité claire, contre 3,68:1
            avant, alors que seul le nombre de 86px atteignait son seuil de grand
            texte (#299). La pastille assombrit son fond au lieu de l'éclaircir :
            un voile blanc à 20 % ne laissait que 3,42:1. */}
        <div style={{ fontWeight: 700, fontSize: 13, letterSpacing: ".04em", textTransform: "uppercase", color: "#fff" }}>
          {label}
        </div>
        <div
          className="tcn-stat-value"
          style={{
            fontFamily: "var(--tcn-font-display)",
            fontSize: 86,
            lineHeight: 0.95,
            color: "#fff",
            margin: "10px 0 8px",
            whiteSpace: "nowrap",
            flex: "1 1 auto",
            display: "flex",
            alignItems: "center",
          }}
        >
          {value}
        </div>
        {delta ? (
          <div style={{ display: "inline-flex", alignSelf: "flex-start", alignItems: "center", gap: 6, padding: "5px 12px", background: "rgba(0,0,0,.12)", color: "#fff", borderRadius: 999, fontSize: 13, fontWeight: 800 }}>
            {delta}
          </div>
        ) : null}
      </div>
    );
  }

  // `<a>` natif pour une ancre : le navigateur y déplace aussi le point de départ du focus.
  const Root = !href ? "div" : href.startsWith("#") ? "a" : Link;
  return (
    <Root
      href={href as string}
      className={href ? "group" : undefined}
      style={{ display: "block", padding: "26px 24px", background: "var(--tcn-surface)", border: "1px solid var(--tcn-border)", borderRadius: "var(--tcn-radius-3xl)", ...style }}
    >
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
        {/* `--tcn-text-muted` ne tenait que 3,97:1 sur ce fond blanc (#344) —
            `delta`/`hint` ci-dessous portent déjà `--tcn-text-faint` (4,5:1+),
            ce libellé les rejoint pour ne pas rester le seul écart du
            composant. Le reste de la rampe neutre (`--tcn-text-muted` en
            style inline ailleurs dans `components/tcn/`) reste l'objet ouvert
            de #299 — ce site-ci sort du lot parce qu'il crée une
            incohérence visible avec ses propres voisins immédiats. */}
        <div className={href ? "group-hover:underline" : undefined} style={{ fontWeight: 700, fontSize: 13, letterSpacing: ".04em", textTransform: "uppercase", color: "var(--tcn-text-faint)" }}>
          {label}
        </div>
        {href ? (
          <span aria-hidden style={{ fontSize: 18, lineHeight: 1, color: "var(--tcn-orange-deeper)" }}>→</span>
        ) : null}
        {icon ? (
          <div style={{ display: "flex", alignItems: "center", justifyContent: "center", width: 34, height: 34, borderRadius: "var(--tcn-radius-lg)", background: "var(--tcn-orange-10)" }}>
            {icon}
          </div>
        ) : null}
      </div>
      <div style={{ containerType: "inline-size" }}>
        <div className="tcn-stat-value" style={{ fontFamily: "var(--tcn-font-display)", fontSize: fittedFontSize(valueFontSize ?? 68, value), lineHeight: 1, color: valueColor, marginTop: 10 }}>
          {value}
        </div>
      </div>
      {accent ? (
        <div style={{ height: 4, width: 48, background: "var(--tcn-orange)", borderRadius: 999, marginTop: 8 }} />
      ) : null}
      {delta ? (
        <div style={{ fontSize: 13, fontWeight: 600, color: "var(--tcn-text-faint)", marginTop: 10 }}>
          {delta}
        </div>
      ) : null}
      {hint ? (
        <div data-testid="statcard-hint" style={{ marginTop: 8, fontSize: 13, fontWeight: 600, color: "var(--tcn-text-faint)" }}>
          {hint}
        </div>
      ) : null}
      {href && linkLabel ? <span className="sr-only">, {linkLabel}</span> : null}
    </Root>
  );
}
