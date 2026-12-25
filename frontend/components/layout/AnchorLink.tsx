"use client";
import Link from "next/link";
import type { ComponentProps, MouseEvent } from "react";

/**
 * Lien vers une ancre de la page (`#x`, ou `…?filtre#x` pour la page courante). `Link` et non
 * `<a href="#…">` : après une ancre native, Next ignore le bouton Retour. En contrepartie il ne
 * déplace pas le focus, d'où le `focus()`.
 */
export function AnchorLink({ href, ...props }: Omit<ComponentProps<"a">, "href" | "onClick"> & { href: string }) {
  function focusTarget(event: MouseEvent) {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    const url = new URL(href, location.href);
    const target = document.getElementById(url.hash.slice(1));
    if (!target) return;
    if (!target.hasAttribute("tabindex")) target.tabIndex = -1;
    target.focus({ preventScroll: true });
    // Next ne redéfile pas vers l'ancre qu'il croit déjà atteinte, même retirée de l'adresse depuis.
    if (url.pathname === location.pathname && url.search === location.search) {
      if (url.hash === location.hash) event.preventDefault();
      target.scrollIntoView?.();
    }
  }

  return <Link href={href} onClick={focusTarget} {...props} />;
}
