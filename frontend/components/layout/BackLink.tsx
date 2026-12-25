"use client";
import Link from "next/link";
import type { MouseEvent } from "react";
import { ChevronLeft } from "lucide-react";
import { cn } from "@/lib/utils";

/** Dernière visite de `path` avant la page courante, ou `undefined` (arrivée directe, API absente). */
function lastVisit(path: string): NavigationHistoryEntry | undefined {
  const { navigation } = window;
  const current = navigation?.currentEntry;
  if (!current) return undefined;
  // `entries()` ne rend que des entrées de même origine.
  return navigation
    .entries()
    .slice(0, current.index)
    .findLast((entry) => entry.url && new URL(entry.url).pathname === path);
}

/**
 * Lien de remontée vers le parent hiérarchique, partagé avec les en-têtes composés à la main (#1085).
 *
 * La destination reste fixe (#488), mais un clic simple y retrouve la dernière visite,
 * filtres et défilement compris, au lieu d'ouvrir une page neuve.
 */
export function BackLink({ href, label, className }: { href: string; label: string; className?: string }) {
  function handleClick(event: MouseEvent) {
    // Déjà retenu en amont (saisie non enregistrée) : traverser l'historique passerait outre.
    if (event.defaultPrevented) return;
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const visit = lastVisit(href);
    if (!visit) return;
    event.preventDefault();
    const { committed, finished } = window.navigation.traverseTo(visit.key);
    // Une navigation plus récente annule celle-ci : ce n'est pas une erreur.
    committed?.catch(() => {});
    finished?.catch(() => {});
  }

  return (
    <Link
      href={href}
      onClick={handleClick}
      // `py-1 -my-1` : la cible passe de 20 à 28 px de haut (SC 2.5.8 en
      // demande 24) sans déplacer quoi que ce soit autour.
      className={cn(
        "-my-1 inline-flex items-center gap-1 py-1 max-sm:min-h-11 text-sm font-medium text-[var(--tcn-text-faint)] transition-colors hover:text-foreground print:hidden",
        className,
      )}
    >
      <ChevronLeft className="size-4" />
      {label}
    </Link>
  );
}
