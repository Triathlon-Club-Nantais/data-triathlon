import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";

// `next/font/google` normalise ses polices via un plugin de build (fetch des
// fichiers, génération de `variable`) absent de l'environnement de test.
// Options reçues à l'import du module, avant tout test : un `vi.fn` serait vidé
// par `clearMocks` avant d'être lu.
const { barlowOptions } = vi.hoisted(() => ({ barlowOptions: [] as unknown[] }));
vi.mock("next/font/google", () => {
  const police = () => ({ variable: "mock-font" });
  const barlow = (options: unknown) => {
    barlowOptions.push(options);
    return { variable: "mock-font" };
  };
  return { Anton: police, Barlow: barlow, Barlow_Semi_Condensed: police };
});

// RootLayout compose la coquille entière (nav, footer, toasts, bouton de
// retour) : sans rapport avec ce qui est testé ici (lien d'évitement + cible
// de `<main>`), et chacun a ses propres tests.
vi.mock("@/components/layout/AppNav", () => ({ AppNav: () => null }));
vi.mock("@/components/layout/VersionFooter", () => ({ VersionFooter: () => null }));
vi.mock("@/components/ui/sonner", () => ({ Toaster: () => null }));
vi.mock("@/components/tcn/FeedbackButton", () => ({ FeedbackButton: () => null }));
vi.mock("./providers", () => ({ Providers: ({ children }: { children: React.ReactNode }) => children }));

// `connection()` n'a de sens que dans une requête Next ; hors serveur il lève.
vi.mock("next/server", () => ({ connection: async () => {} }));

// `cookies()` lève hors d'une requête Next (#482, NAV-3) ; ce test ne porte
// pas sur la largeur du rail, donc un jar vide (comportement replié par défaut).
//
// `headers()` sert au nonce relu pour Base UI (#570) ; `POLITIQUE` est
// réaffectée par les tests qui portent dessus.
let POLITIQUE: string | null = null;
let NOM_EN_TETE = "content-security-policy";
vi.mock("next/headers", () => ({
  cookies: async () => ({ get: () => undefined }),
  headers: async () => ({
    get: (nom: string) => (nom === NOM_EN_TETE ? POLITIQUE : null),
  }),
}));

// `CSPProvider` n'est mocké que pour observer le nonce qu'il reçoit : c'est le
// seul effet du layout à vérifier ici, le reste appartient à Base UI.
let NONCE_RECU: string | undefined;
vi.mock("@base-ui/react/csp-provider", () => ({
  CSPProvider: ({ nonce, children }: { nonce?: string; children: React.ReactNode }) => {
    NONCE_RECU = nonce;
    return children;
  },
}));

import RootLayout, { metadata } from "./layout";

describe("RootLayout — titre de document (#1040)", () => {
  it("complète le titre de chaque écran par un gabarit", () => {
    expect(metadata.title).toEqual({ template: "%s · TCN", default: "TCN — Résultats triathlon" });
  });
});

describe("RootLayout — lien d'évitement (A11Y-1)", () => {
  it("propose un lien « Aller au contenu » qui cible le <main>", async () => {
    // RootLayout est un composant serveur `async` : on l'attend avant de rendre.
    render(await RootLayout({ children: <p>contenu de la page</p> }));

    const lien = screen.getByRole("link", { name: "Aller au contenu" });
    expect(lien).toHaveAttribute("href", "#contenu");

    const main = document.querySelector("main");
    expect(main).toHaveAttribute("id", "contenu");
  });
});

describe("RootLayout — skip link contrast (#933)", () => {
  it("puts its white text on `--tcn-orange-deep`, never on the brand orange", async () => {
    render(await RootLayout({ children: <p>contenu de la page</p> }));

    const classes = screen.getByRole("link", { name: "Aller au contenu" }).className.split(" ");
    expect(classes).toContain("focus:bg-[var(--tcn-orange-deep)]");
    expect(classes).not.toContain("focus:bg-[var(--tcn-orange)]");
  });
});

describe("RootLayout — espace réservé sous le contenu mobile (#482, NAV-4)", () => {
  it("réserve la hauteur de la barre basse mobile sous <main>, seulement sous md", async () => {
    render(await RootLayout({ children: <p>contenu de la page</p> }));

    const conteneur = document.querySelector("main")?.parentElement;
    expect(conteneur?.className).toContain("pb-[calc(var(--tcn-nav-bottom)+var(--tcn-consent-height,0px))]");
    expect(conteneur?.className).toContain("md:pb-[var(--tcn-consent-height,0px)]");
  });
});

describe("RootLayout — polices préchargées (#1081)", () => {
  it("ne charge que les graisses de Barlow réellement utilisées", () => {
    // `next/font` précharge chaque graisse déclarée ; la 900 n'est rendue nulle part.
    expect(barlowOptions).toEqual([
      expect.objectContaining({ weight: ["400", "500", "600", "700", "800"] }),
    ]);
  });
});

describe("RootLayout — nonce transmis à Base UI (#570)", () => {
  it("extrait le nonce de content-security-policy et le passe à CSPProvider", async () => {
    // Sans lui, le `<style>` que Base UI injecte au montage d'un popup
    // (`.base-ui-disable-scrollbar`) serait bloqué : barres de défilement
    // réapparues sous chaque sélecteur.
    NOM_EN_TETE = "content-security-policy";
    POLITIQUE = "default-src 'self'; script-src 'self' 'nonce-abc123' 'strict-dynamic'";

    render(await RootLayout({ children: <p>contenu de la page</p> }));

    expect(NONCE_RECU).toBe("abc123");
  });

  it("ignore content-security-policy-report-only", async () => {
    // `proxy.ts` ne pose plus que le nom bloquant (#1825) et efface les deux
    // noms venus du client : un `-report-only` ne peut pas porter le nonce.
    NOM_EN_TETE = "content-security-policy-report-only";
    POLITIQUE = "default-src 'self'; script-src 'self' 'nonce-abc123' 'strict-dynamic'";
    NONCE_RECU = "residu";

    render(await RootLayout({ children: <p>contenu de la page</p> }));

    expect(NONCE_RECU).toBeUndefined();
  });

  it("ne passe rien quand aucune politique n'est posée", async () => {
    // Le rendu ne doit pas dépendre de la CSP : sans en-tête, Base UI retombe
    // sur son comportement par défaut plutôt que de casser la page.
    POLITIQUE = null;
    NONCE_RECU = "residu";

    render(await RootLayout({ children: <p>contenu de la page</p> }));

    expect(NONCE_RECU).toBeUndefined();
  });
});

describe("RootLayout, shared link preview (#1916)", () => {
  const image = readFileSync(join(__dirname, "../public/og-tcn.png"));

  it("names the site and points to the club image on the production domain", () => {
    expect(String(metadata.metadataBase)).toBe("https://data.triathlon-club-nantais.com/");
    expect(metadata.openGraph).toMatchObject({
      siteName: "Triathlon Club Nantais",
      images: [{ url: "/og-tcn.png", width: 1200, height: 630, alt: "Logo du Triathlon Club Nantais" }],
    });
  });

  it("ships a PNG of the declared size, light enough for WhatsApp (300 KB)", () => {
    expect([image.readUInt32BE(16), image.readUInt32BE(20)]).toEqual([1200, 630]);
    expect(image.byteLength).toBeLessThan(300 * 1024);
  });

  // Next remplace tout l'objet `openGraph` d'un segment parent : image et siteName seraient perdus.
  it("is the only module declaring openGraph", () => {
    const declaring = readdirSync(__dirname, { recursive: true, encoding: "utf8" }).filter(
      (file) =>
        /(page|layout|not-found)\.tsx$/.test(file) &&
        /openGraph/.test(readFileSync(join(__dirname, file), "utf8")),
    );
    expect(declaring).toEqual(["layout.tsx"]);
  });
});
