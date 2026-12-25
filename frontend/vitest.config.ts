import { configDefaults, defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import path from "node:path";

// Les seuls fichiers de test qui ont besoin d'un DOM : tous les `.test.tsx`,
// plus trois `.test.ts` nommés un par un. Tout le reste tourne sous `node`, 4x
// plus rapide sur cette tranche (8 s → 2 s sur 27 fichiers).
//
// Le défaut est `node` à cause du **mode de défaillance**, pas de la vitesse :
// un test à DOM qui atterrit là échoue tout de suite sur « document is not
// defined ». Avec jsdom par défaut, l'oubli inverse est silencieux — le test
// passe, et coûte une seconde par exécution, pour toujours.
const GLOBS_JSDOM = [
  "**/*.test.tsx",
  "hooks/useImportStream.test.ts",
  "hooks/useRescrapeStream.test.ts",
  "hooks/useSwitchSourceStream.test.ts",
  "instrumentation-client.test.ts",
  "lib/analytics-consent.test.ts",
  "lib/queries/admin.test.ts",
  "lib/queries/auth.test.ts",
];

// Les exclusions par défaut ne couvrent pas les dossiers en « . » : un
// worktree créé sous frontend/.claude/ ajoutait sa propre suite à la
// collecte (52 fichiers de plus, cf. #300). On reprend les défauts, sans
// quoi node_modules rentrerait. Les bacs à sable de Stryker sont des copies
// du front : laissés sur disque, ils doubleraient une exécution ciblée.
const EXCLUDE = [...configDefaults.exclude, "**/.claude/**", ".stryker-tmp/**"];

// Ne rien exporter d'autre que ce `default` : un export nommé fait émettre à
// rollup un avertissement MIXED_EXPORTS à chaque exécution de la suite.
export default defineConfig({
  plugins: [
    react(),
    {
      // `--coverage` se décide en ligne de commande : seule la config résolue
      // le sait. `test/setup.ts` le lit par `inject` pour élargir ses délais.
      name: "tcn-coverage-flag",
      configureVitest({ vitest, project }) {
        project.provide("coverage", vitest.config.coverage.enabled);
      },
    },
    {
      // Chaque fichier jsdom tourne dans un process neuf, qui recompilait jsdom et
      // React : V8 relit leur bytecode sur disque, l'isolation ne change pas.
      // Pas sous couverture, que ce cache rend moins précise (doc de Node).
      name: "tcn-compile-cache",
      configureVitest({ vitest }) {
        if (vitest.config.coverage.enabled) return;
        process.env.NODE_COMPILE_CACHE ??= path.resolve(
          __dirname,
          "node_modules/.cache/node-compile",
        );
      },
    },
  ],
  resolve: {
    alias: { "@": path.resolve(__dirname, ".") },
  },
  test: {
    globals: true,
    // Le fuseau du club, pas celui de la machine : sans lui, toute assertion
    // sur une date rendue ne passe qu'en Europe — verte ici, rouge sur un CI
    // en UTC ou sur un poste hors métropole.
    env: { TZ: "Europe/Paris" },
    // Chaque test part de mocks vidés et de globaux restaurés : sans eux, un
    // fichier ne passait que dans son ordre d'écriture (#1105).
    clearMocks: true,
    unstubGlobals: true,
    setupFiles: ["./test/setup.ts"],
    exclude: EXCLUDE,
    // En local, plusieurs worktrees lancent leur suite en même temps : au
    // défaut (cœurs - 1, soit 7 workers à ~555 Mi en jsdom), le swap sature.
    // La CI garde le défaut de vitest (#1797).
    maxWorkers: process.env.CI ? undefined : 3,
    // `environmentMatchGlobs` a été **supprimé** de vitest 4 (pas déprécié) :
    // `projects` est la seule route. `extends: true` fait hériter chaque projet
    // des `plugins`, du `resolve.alias` et des options `test` ci-dessus.
    projects: [
      {
        extends: true,
        test: {
          name: "jsdom",
          environment: "jsdom",
          include: GLOBS_JSDOM,
          exclude: EXCLUDE,
        },
      },
      {
        extends: true,
        test: {
          name: "node",
          environment: "node",
          // 3 à 5 fois plus rapide sur ce projet (#1797). Jamais sur `jsdom` :
          // ses `act()` se chevauchent d'un fichier à l'autre et la suite
          // s'enlise (sondage de #1713).
          isolate: false,
          // `node` prend le `include` par défaut de vitest **moins** les globs
          // jsdom. La partition est ainsi *structurelle* : tout fichier que
          // vitest collecte tombe dans exactement un projet. Deux listes
          // disjointes tenues à la main donneraient le même résultat aujourd'hui
          // et divergeraient au premier ajout — `test/environments.test.ts` est
          // là pour que cette divergence rougisse.
          include: configDefaults.include,
          exclude: [...EXCLUDE, ...GLOBS_JSDOM],
        },
      },
    ],
  },
});
