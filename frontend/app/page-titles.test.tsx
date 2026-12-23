import { readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import type { Metadata } from "next";
import { describe, expect, it, vi } from "vitest";
import { ecran } from "@/components/layout/nav.config";

vi.mock("server-only", () => ({}));
// Vite ne résout pas `server-only` (fourni par Next) : le module serveur du calendrier est remplacé.
vi.mock("@/lib/calendar/fetch-races", () => ({ fetchRaces: vi.fn() }));

/**
 * Un titre de document par écran (#1040, WCAG 2.4.2). Le gabarit `%s · TCN`
 * du layout racine les complète. Chaque module qui porte le titre d'une route
 * (la page, ou le layout d'une page client) est listé ici.
 */
const TITRES: [string, () => Promise<{ metadata?: Metadata }>, string][] = [
  ["/", () => import("./(public_restricted)/(accueil)/page"), "Accueil"],
  ["/mon-espace", () => import("./(public_restricted)/mon-espace/page"), "Mon espace"],
  ["/resultats", () => import("./(public_restricted)/resultats/page"), "Résultats"],
  ["/calendrier", () => import("./(public_restricted)/calendrier/page"), "Calendrier"],
  ["/club", () => import("./(public_restricted)/club/page"), "Espace club"],
  ["/club/athletes", () => import("./(public_restricted)/club/athletes/page"), "Athlètes par saison"],
  ["/guide", () => import("./(public_restricted)/guide/page"), "Guide utilisateur"],
  ["/ajouter", () => import("./(public_restricted)/ajouter/page"), "Ajouter une épreuve"],
  ["/carte", () => import("./(public_restricted)/carte/layout"), "Carte des épreuves"],
  ["/benevolat", () => import("./(public_restricted)/benevolat/page"), "Bénévolat"],
  ["/courses/[id]", () => import("./(public_restricted)/courses/[id]/page"), "Épreuve"],
  ["/athletes/[id]", () => import("./(public_restricted)/athletes/[id]/page"), "Athlète"],
  [
    "/courses/[id]/participations/[participationId]",
    () => import("./(public_restricted)/courses/[id]/participations/[participationId]/page"),
    "Résultat individuel",
  ],
  ["/acces", () => import("./acces/page"), "Code d'accès"],
  ["/mentions-legales", () => import("./mentions-legales/page"), "Mentions légales"],
  ["/confidentialite", () => import("./confidentialite/page"), "Politique de confidentialité"],
  ["/cgu", () => import("./cgu/page"), "Conditions d'utilisation"],
  ["/login", () => import("./login/layout"), "Connexion"],
  ["/mon-compte", () => import("./mon-compte/page"), "Mon compte"],
  ["/benevoles", () => import("./benevoles/layout"), "Vérification des résultats"],
  ["404", () => import("./not-found"), "Page introuvable"],
  ["/admin", () => import("./admin/page"), "Back-office"],
  ["/admin/guide", () => import("./admin/guide/page"), "Guide d'administration"],
  ["/encadrement/jeunes/[id]", () => import("./encadrement/jeunes/[id]/page"), "Profil"],
  ["/encadrement/jeunes/appel/[id]", () => import("./encadrement/jeunes/appel/[id]/page"), "Appel"],
];

/** Écrans d'administration : le titre vient de `nav.config.ts`, source unique (#497). */
const ECRANS: [string, () => Promise<{ metadata?: Metadata }>][] = [
  ["/admin/acces", () => import("./admin/acces/page")],
  ["/admin/adresses-adherents", () => import("./admin/adresses-adherents/layout")],
  ["/admin/rattachements", () => import("./admin/rattachements/layout")],
  ["/admin/batches", () => import("./admin/batches/page")],
  ["/encadrement/benevolat", () => import("./encadrement/benevolat/page")],
  ["/admin/courses", () => import("./admin/courses/page")],
  ["/admin/doublons", () => import("./admin/doublons/page")],
  ["/admin/droits", () => import("./admin/droits/page")],
  ["/admin/fournisseurs", () => import("./admin/fournisseurs/page")],
  ["/admin/groupes", () => import("./admin/groupes/page")],
  ["/encadrement/jeunes", () => import("./encadrement/jeunes/page")],
  ["/encadrement/jeunes/calendrier", () => import("./encadrement/jeunes/calendrier/page")],
  ["/encadrement/jeunes/appel", () => import("./encadrement/jeunes/appel/(jour)/layout")],
  ["/encadrement/jeunes/groupes", () => import("./encadrement/jeunes/groupes/page")],
  ["/admin/journal", () => import("./admin/journal/page")],
  ["/admin/oppositions", () => import("./admin/oppositions/page")],
  ["/admin/maintenance", () => import("./admin/maintenance/layout")],
  ["/admin/membres", () => import("./admin/membres/layout")],
  ["/admin/portee-compteurs", () => import("./admin/portee-compteurs/layout")],
  ["/admin/quality", () => import("./admin/quality/page")],
  ["/admin/retours-utilisateurs", () => import("./admin/retours-utilisateurs/page")],
  ["/admin/utilisateurs", () => import("./admin/utilisateurs/page")],
  ["/admin/variantes-club", () => import("./admin/variantes-club/layout")],
];

describe("titres de document (#1040)", () => {
  it.each(TITRES)("%s porte son titre", async (_route, charger, titre) => {
    expect((await charger()).metadata?.title).toBe(titre);
  });

  it.each(ECRANS)("%s reprend le titre de son écran", async (route, charger) => {
    expect((await charger()).metadata?.title).toBe(ecran(route).title);
  });

  it("aucun layout titré ne coiffe une page qui pose son propre titre", async () => {
    // Un titre en chaîne dans un layout efface le gabarit `%s · TCN` pour
    // toutes les pages en dessous (résolution des métadonnées de Next).
    const racine = dirname(fileURLToPath(import.meta.url));
    const fichiers = readdirSync(racine, { recursive: true, encoding: "utf8" });
    const fautifs: string[] = [];
    for (const layout of fichiers.filter((f) => f.endsWith("/layout.tsx"))) {
      const dossier = layout.slice(0, -"layout.tsx".length);
      const source = readFileSync(join(racine, layout), "utf8");
      if (!/export const metadata[\s\S]*?title:/.test(source) || source.includes("template:")) continue;
      const pagesTitrees = fichiers.filter(
        (f) =>
          f.startsWith(dossier) &&
          f !== `${dossier}page.tsx` &&
          f.endsWith("/page.tsx") &&
          /export (const metadata|async function generateMetadata)/.test(
            readFileSync(join(racine, f), "utf8"),
          ),
      );
      if (pagesTitrees.length > 0) fautifs.push(`${layout} coiffe ${pagesTitrees.join(", ")}`);
    }
    expect(fautifs).toEqual([]);
  });

  it.each([
    "./(public_restricted)/courses/[id]/page.tsx",
    "./(public_restricted)/athletes/[id]/page.tsx",
    "./(public_restricted)/courses/[id]/participations/[participationId]/page.tsx",
  ])("%s ne nomme pas la ressource avant la garde d'accès", (chemin) => {
    // `generateMetadata` se résout indépendamment du layout qui garde l'accès
    // (#509) : un nom d'épreuve ou d'athlète y partirait vers un visiteur sans code.
    const source = readFileSync(fileURLToPath(new URL(chemin, import.meta.url)), "utf8");

    expect(source).not.toContain("generateMetadata");
  });
});
