import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * Placement des routes vis-à-vis de la garde d'accès au site (#509).
 *
 * Un test de **structure de dossiers**, et non de rendu : le piège que couvre
 * cette suite n'est pas un composant qui se trompe, c'est une route rangée du
 * mauvais côté de `app/(public_restricted)/` — une erreur invisible à la lecture d'un
 * fichier, et qui ferme le site à clé sans laisser la clé dedans.
 *
 * `login` en est le cas limite, relevé en revue de #513 : sur un déploiement
 * neuf (`site_access_config` vide), `require_site_access` est fail-closed, donc
 * la garde renvoie tout le groupe vers `/acces` — où aucun mot de passe
 * n'existe encore. Le seul chemin de sortie est le SSO d'un administrateur vers
 * `/admin/acces`, et il passe par `/login`. Rangé sous le groupe, ce chemin se
 * referme sur lui-même : `/admin` → `/login` → `/acces` → impasse.
 */
const APP = join(__dirname);
const GROUPE_RESTREINT = join(APP, "(public_restricted)");

function dossiers(chemin: string): string[] {
  return readdirSync(chemin, { withFileTypes: true })
    .filter((entree) => entree.isDirectory())
    .map((entree) => entree.name);
}

describe("Placement des routes vis-à-vis de la garde d'accès au site (#509)", () => {
  const racine = dossiers(APP);
  const restreintes = dossiers(GROUPE_RESTREINT);

  // `login` : sans lui, plus aucun administrateur ne peut se connecter sur un
  // déploiement neuf. `acces` : la cible de la garde. `benevoles` : population
  // potentiellement non-adhérente (#271). `admin` : pose le premier mot de passe. `encadrement` : même garde SSO/RBAC que `admin`.
  // Textes légaux (#333) : un non-adhérent n'a pas le code et doit pouvoir lire
  // ce que le club fait de ses résultats. `mon-compte` : supprimer son compte
  // ne dépend pas du code d'accès au site (#1663).
  it.each(["login", "acces", "benevoles", "admin", "encadrement", "mentions-legales", "confidentialite", "cgu", "mon-compte"])(
    "`%s` reste une route sœur, hors du groupe gardé",
    (route) => {
      expect(racine).toContain(route);
      expect(restreintes).not.toContain(route);
    },
  );

  it.each(["mon-espace","resultats", "athletes", "courses", "challenges", "club", "carte", "calendrier", "ajouter", "guide", "benevolat"])(
    "`%s` vit sous le groupe gardé",
    (route) => {
      expect(restreintes).toContain(route);
    },
  );
});

// #1915 : le layout ne retient pas la page dans le flux RSC, chacune se garde.
describe("Server pages and nested layouts of the guarded group wait for the access check (#1915)", () => {
  const files = readdirSync(GROUPE_RESTREINT, { recursive: true, encoding: "utf8" }).filter((f) =>
    /(^|\/)(page|layout)\.tsx$/.test(f),
  );
  // Le layout racine du groupe porte la garde ; celui de `carte` ne lit rien.
  const unguarded = ["layout.tsx", "carte/layout.tsx"];
  const read = (file: string) => readFileSync(join(GROUPE_RESTREINT, file), "utf8");

  it.each(files.filter((f) => !unguarded.includes(f)))("%s is guarded", (file) => {
    const source = read(file);
    // Un fichier client ne sérialise que sa référence : ses données passent par l'API gardée.
    if (source.startsWith('"use client"')) return;
    expect(source).toMatch(/^export default guardPage\(/m);
  });

  // `generateMetadata` s'exécute hors de la garde : ses lectures partiraient sans contrôle.
  it.each(files)("%s exports no generateMetadata", (file) => {
    expect(read(file)).not.toMatch(/^export\s.*\bgenerateMetadata\b/m);
  });
});
