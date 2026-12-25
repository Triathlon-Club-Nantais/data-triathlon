"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { AnchorLink } from "@/components/layout/AnchorLink";
import { useCallback } from "react";
import { Button } from "@/components/tcn/Button";
import { useHydrated } from "@/hooks/useHydrated";
import { saveConsent, useAnalyticsConsent } from "@/lib/analytics-consent";
import { isPostHogEnabled } from "@/lib/posthog";

/**
 * Publie la hauteur du bandeau, marge de 16px comprise, dans `--tcn-consent-height` : le bas de page,
 * le défilement au clavier et le bouton de signalement s'en écartent tant qu'il est affiché.
 */
function useReservedHeight() {
  return useCallback((banner: HTMLElement | null) => {
    if (!banner) return;
    const root = document.documentElement.style;
    const publish = () => root.setProperty("--tcn-consent-height", `${banner.offsetHeight + 16}px`);
    publish();
    const observer = new ResizeObserver(publish);
    observer.observe(banner);
    return () => {
      observer.disconnect();
      root.removeProperty("--tcn-consent-height");
    };
  }, []);
}

const MORE_LINK = "font-medium text-[var(--tcn-orange-deep)] underline underline-offset-2";

/**
 * Demande d'accord à la mesure d'audience détaillée (#1159). Refuser et accepter
 * ont le même poids (exigence CNIL) ; ignorer le bandeau laisse la mesure sans
 * cookie, seule active par défaut.
 */
export function AnalyticsConsentBanner() {
  const consent = useAnalyticsConsent();
  const hydrated = useHydrated();
  const reserve = useReservedHeight();
  const onPrivacyPage = usePathname() === "/confidentialite";
  if (!isPostHogEnabled() || !hydrated || consent !== "pending") return null;

  return (
    <section
      aria-label="Mesure d'audience"
      ref={reserve}
      // Fixe et non dans le flux : apparu après l'hydratation, il poussait toute la page (#1873).
      // Sa place avant `<main>` dans le DOM le garde premier au clavier.
      className="fixed inset-x-2 bottom-[calc(var(--tcn-nav-bottom)+8px)] z-40 max-h-[50dvh] overflow-y-auto md:bottom-4 md:left-auto md:right-4 md:max-w-xl"
      style={{
        background: "var(--tcn-surface)",
        border: "1px solid var(--tcn-border)",
        borderRadius: "var(--tcn-radius-2xl)",
        padding: "var(--tcn-space-5)",
        boxShadow: "var(--tcn-shadow-pop)",
      }}
    >
      <p className="text-sm text-foreground">
        Ce site mesure sa fréquentation sans cookie et sans vous suivre individuellement. Acceptez-vous une mesure
        détaillée (cookies, clics, et rattachement à votre compte si vous êtes connecté au back-office) pour aider
        les bénévoles à l&apos;améliorer ?{" "}
        {onPrivacyPage ? (
          <AnchorLink href="#cookies" className={MORE_LINK}>
            En savoir plus
          </AnchorLink>
        ) : (
          <Link href="/confidentialite#cookies" prefetch={false} className={MORE_LINK}>
            En savoir plus
          </Link>
        )}
      </p>
      <div className="mt-3 flex flex-wrap justify-end gap-2">
        <Button variant="secondary" size="sm" onClick={() => saveConsent("denied")}>
          Refuser
        </Button>
        <Button variant="secondary" size="sm" onClick={() => saveConsent("granted")}>
          Accepter
        </Button>
      </div>
    </section>
  );
}

const STATUS = {
  granted: "Vous avez accepté la mesure détaillée.",
  denied: "Vous avez refusé la mesure détaillée : seule la mesure sans cookie est active.",
  pending: "Vous n'avez pas encore fait de choix : seule la mesure sans cookie est active.",
} as const;

/** Retirer ou donner son accord à tout moment, depuis la politique de confidentialité. */
export function AnalyticsConsentSettings() {
  const consent = useAnalyticsConsent();
  const hydrated = useHydrated();
  if (!isPostHogEnabled()) {
    return <p>La mesure d&apos;audience n&apos;est pas active sur cette version du site.</p>;
  }
  return (
    <div className="space-y-2">
      {/* Vide avant l'hydratation : la région n'annonce que les changements de choix. */}
      <p aria-live="polite">{hydrated ? STATUS[consent] : ""}</p>
      <div className="flex flex-wrap gap-2">
        <Button
          variant="secondary"
          size="sm"
          aria-pressed={consent === "granted"}
          onClick={() => saveConsent("granted")}
        >
          Accepter la mesure détaillée
        </Button>
        <Button variant="secondary" size="sm" aria-pressed={consent === "denied"} onClick={() => saveConsent("denied")}>
          Refuser la mesure détaillée
        </Button>
      </div>
    </div>
  );
}
