import type { Metadata } from "next";
import { cookies, headers } from "next/headers";
import { connection } from "next/server";
import { Anton, Barlow, Barlow_Semi_Condensed } from "next/font/google";
import "./globals.css";
import { Providers } from "./providers";
import { AnchorLink } from "@/components/layout/AnchorLink";
import { AppNav } from "@/components/layout/AppNav";
import { StableCSPProvider } from "@/components/layout/StableCSPProvider";
import { VersionFooter } from "@/components/layout/VersionFooter";
import { Toaster } from "@/components/ui/sonner";
import { FeedbackButton } from "@/components/tcn/FeedbackButton";
import { AnalyticsConsentBanner } from "@/components/analytics/AnalyticsConsent";
import { CLUB_NAME } from "@/lib/club";
import { NAV_WIDTH_COOKIE } from "@/lib/nav-cookies";

// TCN Design System — Anton (titres/chiffres), Barlow (UI/corps),
// Barlow Semi Condensed (eyebrows, temps, tabulaires).
const anton = Anton({
  variable: "--font-anton",
  subsets: ["latin"],
  weight: "400",
  display: "swap",
});

const barlow = Barlow({
  variable: "--font-barlow",
  subsets: ["latin"],
  weight: ["400", "500", "600", "700", "800"],
  display: "swap",
});

const barlowCond = Barlow_Semi_Condensed({
  variable: "--font-barlow-cond",
  subsets: ["latin"],
  weight: ["600", "700", "800"],
  display: "swap",
});

export const metadata: Metadata = {
  // Chaque écran porte son titre, complété ici (#1040, WCAG 2.4.2).
  title: { template: "%s · TCN", default: "TCN — Résultats triathlon" },
  description: `Résultats de compétition des membres du ${CLUB_NAME}`,
  // Domaine de production dans tous les environnements : preview et local annoncent aussi l'image de production.
  metadataBase: new URL("https://data.triathlon-club-nantais.com"),
  // Une page qui déclare son propre `openGraph` remplace tout cet objet : image et nom de site compris.
  openGraph: {
    type: "website",
    locale: "fr_FR",
    siteName: CLUB_NAME,
    images: [{ url: "/og-tcn.png", width: 1200, height: 630, alt: `Logo du ${CLUB_NAME}` }],
  },
};

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  // Rendu dynamique de **toutes** les routes (#448) : un nonce n'existe qu'à la
  // requête, donc une page générée au build livrerait des scripts sans nonce —
  // rapportés à tort en violation, et cassés le jour du mode bloquant. Le
  // layout racine s'appliquant à tout, cet unique `await` suffit.
  //
  // Pas `export const dynamic = "force-dynamic"` : la doc le décrit comme
  // équivalent à `{ cache: "no-store", next: { revalidate: 0 } }` sur **chaque**
  // `fetch`, ce qui annulerait le cache de #352. `connection()` n'attend que la
  // requête et ne touche pas au Data Cache.
  await connection();

  // Nonce relu pour Base UI (#570), voir `StableCSPProvider`. `proxy.ts` ne
  // pose plus que le nom bloquant.
  const enTetes = await headers();
  const politique = enTetes.get("content-security-policy") ?? "";
  const nonce = politique.match(/'nonce-([^']+)'/)?.[1];

  // Largeur du rail décidée avant la peinture (#482, NAV-3) : le cookie que
  // `AppNav` écrit au pliage/dépliage (`document.cookie`, jamais relayé à
  // l'API) est relu ici pour que le rendu serveur et la première passe
  // client partagent déjà la bonne largeur — plus de bascule 76 px → 288 px
  // après coup.
  const jar = await cookies();
  const initialExpanded = jar.get(NAV_WIDTH_COOKIE)?.value === "1";

  return (
    <html
      lang="fr"
      className={`${anton.variable} ${barlow.variable} ${barlowCond.variable}`}
    >
      <body
        className="min-h-screen text-foreground antialiased"
        style={{ background: "var(--tcn-paper)", fontFamily: "var(--tcn-font-body)" }}
      >
        <AnchorLink
          href="#contenu"
          className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-[var(--tcn-orange-deep)] focus:px-4 focus:py-2 focus:text-white"
        >
          Aller au contenu
        </AnchorLink>
        <StableCSPProvider nonce={nonce}>
          <Providers>
            {/* Colonne sous md (barre + contenu), rangée au-dessus (rail +
                contenu) : la nav prend la hauteur, le contenu prend le reste.
                `VersionFooter` vit sous le **contenu**, pas sous le rail. */}
            <div className="flex min-h-screen flex-col md:flex-row">
              <AppNav initialExpanded={initialExpanded} />
              <div className="flex min-w-0 flex-1 flex-col pb-[calc(var(--tcn-nav-bottom)+var(--tcn-consent-height,0px))] md:pb-[var(--tcn-consent-height,0px)] print:pb-0">
                <div className="print:hidden">
                  <AnalyticsConsentBanner />
                </div>
                <main id="contenu" tabIndex={-1} className="flex-1">
                  {children}
                </main>
                <div className="print:hidden">
                  <VersionFooter />
                </div>
              </div>
            </div>
            <div className="print:hidden">
              <Toaster richColors position="top-right" />
              <FeedbackButton />
            </div>
          </Providers>
        </StableCSPProvider>
      </body>
    </html>
  );
}
