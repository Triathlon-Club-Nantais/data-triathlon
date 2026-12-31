import { describe, it, expect, vi, beforeAll, beforeEach, afterEach } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { configure, getConfig } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ImportProgressEvent } from "@/lib/types";

// Le titre d'issue est aussi annoncé (#2302) : les requêtes texte ne visent que l'affiché.
configure({ defaultIgnore: `${getConfig().defaultIgnore}, [data-testid="issue-import"] p.sr-only` });

const { importEventStream, push, refresh, toast, reportPendingProvider, captureEvent } = vi.hoisted(() => ({
  captureEvent: vi.fn(),
  importEventStream: vi.fn(),
  push: vi.fn(),
  refresh: vi.fn(),
  toast: { error: vi.fn(), success: vi.fn(), warning: vi.fn(), message: vi.fn(), dismiss: vi.fn() },
  reportPendingProvider: vi.fn(),
}));

vi.mock("@/lib/api/sse", () => ({ importEventStream }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, refresh }) }));
vi.mock("sonner", () => ({ toast }));
vi.mock("@/lib/posthog", () => ({ captureEvent }));
vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return {
    ...original,
    apiClient: {
      detectProvider: vi.fn().mockResolvedValue({ provider: "klikego", supported: true }),
      listProviders: vi.fn().mockResolvedValue(["klikego"]),
      reportPendingProvider,
    },
  };
});

import { ApiError, apiClient } from "@/lib/api/client";
import { ImportStreamProvider } from "./ImportStreamProvider";
import { TcnScrapeForm } from "./TcnScrapeForm";

const URL_KLIKEGO = "https://www.klikego.com/resultats/x/42";

/** Un flux SSE qui ne rend sa fin que sur `terminer(...)` ou `echouer(...)`. */
function fluxPilote() {
  let terminer!: (fin: ImportProgressEvent) => void;
  let echouer!: (erreur: Error) => void;
  const fin = new Promise<ImportProgressEvent>((resolve, reject) => {
    terminer = resolve;
    echouer = reject;
  });
  async function* flux(): AsyncGenerator<ImportProgressEvent> {
    yield { phase: "scraping", message: "Récupération des participants…" } as ImportProgressEvent;
    yield await fin;
  }
  return { flux, terminer, echouer };
}

function Page({ formulaire }: { formulaire: boolean }) {
  return formulaire ? <TcnScrapeForm /> : <p>ailleurs</p>;
}

function monter() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const arbre = (formulaire: boolean) => (
    <QueryClientProvider client={client}>
      <ImportStreamProvider>
        <Page formulaire={formulaire} />
      </ImportStreamProvider>
    </QueryClientProvider>
  );
  const rendu = render(arbre(true));
  return { naviguer: (formulaire: boolean) => rendu.rerender(arbre(formulaire)) };
}

async function lancer() {
  fireEvent.change(screen.getByRole("textbox", { name: /Adresse des résultats/ }), {
    target: { value: URL_KLIKEGO },
  });
  const bouton = screen.getByRole("button", { name: /Enregistrer les résultats/ });
  await waitFor(() => expect(bouton).toBeEnabled());
  fireEvent.click(bouton);
  await waitFor(() => expect(importEventStream).toHaveBeenCalledTimes(1));
}

/** Lance un import, quitte l'écran, et rend la main pour le terminer. */
async function lancerPuisQuitter() {
  const pilote = fluxPilote();
  importEventStream.mockReturnValue(pilote.flux());
  const { naviguer } = monter();
  await lancer();
  naviguer(false);
  return { ...pilote, naviguer };
}

const TRIATHLON = { id: 7, name: "Triathlon de Nantes", event_type: "triathlon-m", event_date: "2026-05-16" };
const FIN: Extract<ImportProgressEvent, { phase: "done" }> = {
  phase: "done",
  total: 120,
  imported: 118,
  updated: 2,
  skipped: 0,
  courses: [TRIATHLON],
};
const PARTIEL: ImportProgressEvent = {
  ...FIN,
  heats_enumerated: 12,
  heats_failed: 3,
  failures: ["a", "b", "c"].map((heat_slug) => ({ heat_slug, reason: "x" })),
};

/** Dernier appel d'un toast : [titre, options]. */
const dernier = (fn: ReturnType<typeof vi.fn>) => fn.mock.calls[fn.mock.calls.length - 1];

// TcnScrapeForm loads ManualResultForm lazily (#1395): warm its module graph outside
// any case timeout (#1389).
beforeAll(async () => {
  await import("./ManualResultForm");
}, 30_000);

beforeEach(() => {
  vi.clearAllMocks();
  reportPendingProvider.mockResolvedValue({});
});

afterEach(() => {
  vi.restoreAllMocks();
});

// #1062 : quitter `/ajouter` pendant un import ne le coupe plus ; sa fin
// s'annonce par un toast global, et la même URL ne se relance pas.
describe("ImportStreamProvider — l'import survit à la navigation", () => {
  it("annonce un succès en nommant l'épreuve, avec « Voir les résultats » et les mots du bilan", async () => {
    const { terminer } = await lancerPuisQuitter();
    await act(async () => terminer(FIN));

    await waitFor(() => expect(toast.success).toHaveBeenCalledTimes(1));
    const [titre, options] = dernier(toast.success);
    expect(titre).toBe("Résultats enregistrés : « Triathlon de Nantes »");
    expect(options.description).toBe("118 résultats ajoutés · 2 mis à jour · 0 déjà présent");
    expect(options.duration).toBeGreaterThan(4000);
    expect(options.action.label).toBe("Voir les résultats");
    options.action.onClick();
    expect(push).toHaveBeenCalledWith("/courses/7");
    expect(refresh).toHaveBeenCalled();
  });

  it("annonce plusieurs épreuves sans en choisir une, et mène à l'écran d'import", async () => {
    const { terminer } = await lancerPuisQuitter();
    await act(async () =>
      terminer({ ...FIN, courses: [TRIATHLON, { ...TRIATHLON, id: 8, name: "Duathlon" }] } as ImportProgressEvent),
    );

    await waitFor(() => expect(toast.success).toHaveBeenCalledTimes(1));
    const [titre, options] = dernier(toast.success);
    expect(titre).toBe("Résultats enregistrés : 2 épreuves");
    expect(options.action.label).toBe("Voir les épreuves");
    options.action.onClick();
    expect(push).toHaveBeenCalledWith("/ajouter");
  });

  it("n'annonce pas en vert un import déjà enregistré", async () => {
    const { terminer } = await lancerPuisQuitter();
    await act(async () => terminer({ ...FIN, imported: 0, updated: 0, skipped: 120, cached: true } as ImportProgressEvent));

    await waitFor(() => expect(toast.message).toHaveBeenCalledTimes(1));
    expect(dernier(toast.message)[0]).toBe("Résultats déjà enregistrés");
    expect(toast.success).not.toHaveBeenCalled();
  });

  it("annonce déjà enregistré un import qui ne change rien, comme l'écran (#2280)", async () => {
    const { terminer } = await lancerPuisQuitter();
    await act(async () => terminer({ ...FIN, imported: 0, updated: 0, skipped: 0 } as ImportProgressEvent));

    await waitFor(() => expect(toast.message).toHaveBeenCalledTimes(1));
    expect(dernier(toast.message)[0]).toBe("Résultats déjà enregistrés");
    expect(toast.success).not.toHaveBeenCalled();
  });

  it("annonce un import partiel qui reste affiché, et le bilan survit au retour sur l'écran", async () => {
    const { terminer, naviguer } = await lancerPuisQuitter();
    await act(async () => terminer(PARTIEL));

    await waitFor(() => expect(toast.warning).toHaveBeenCalledTimes(1));
    const [titre, options] = dernier(toast.warning);
    expect(titre).toBe("Import partiel : « Triathlon de Nantes »");
    expect(options.description).toMatch(/^3 séries sur 12 manquent\./);
    expect(options.duration).toBe(Infinity);
    expect(options.closeButton).toBe(true);

    naviguer(true);
    expect(screen.getByText(/Import partiel : 3 séries sur 12 manquent/)).toBeInTheDocument();
    expect(screen.getByText(/Série « a »/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Relancer l'import" })).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: /Adresse des résultats/ })).toHaveValue(URL_KLIKEGO);
    // Le bilan est à l'écran : le toast n'a plus de raison d'y rester.
    expect(toast.dismiss).toHaveBeenCalled();
  });

  it("épreuve déjà en cours : le toast ne propose pas la saisie manuelle", async () => {
    const { terminer } = await lancerPuisQuitter();
    await act(async () => terminer({ phase: "error", message: "Déjà en cours.", error_kind: "already_running" } as ImportProgressEvent));

    await waitFor(() => expect(toast.warning).toHaveBeenCalledTimes(1));
    const [titre, options] = dernier(toast.warning);
    expect(titre).toBe("Import déjà en cours");
    expect(options.action.label).toBe("Relancer l'import");
    expect(toast.error).not.toHaveBeenCalled();
    expect(reportPendingProvider).not.toHaveBeenCalled();
  });

  it("page illisible : signale le fournisseur et propose la saisie manuelle", async () => {
    const { terminer, naviguer } = await lancerPuisQuitter();
    await act(async () => terminer({ phase: "error", message: "Page illisible", error_kind: "unsupported_provider" } as ImportProgressEvent));

    await waitFor(() => expect(toast.error).toHaveBeenCalledTimes(1));
    const [titre, options] = dernier(toast.error);
    expect(titre).toBe("Impossible d'importer automatiquement");
    expect(options.duration).toBe(Infinity);
    expect(options.closeButton).toBe(true);
    expect(options.action.label).toBe("Saisir à la main");
    expect(reportPendingProvider).toHaveBeenCalledTimes(1);
    expect(reportPendingProvider).toHaveBeenCalledWith(URL_KLIKEGO);

    options.action.onClick();
    expect(push).toHaveBeenCalledWith("/ajouter");
    naviguer(true);
    expect(await screen.findByRole("button", { name: "Enregistrer votre participation" })).toBeInTheDocument();
    // Déjà signalé par le provider : le formulaire remonté ne le refait pas.
    expect(reportPendingProvider).toHaveBeenCalledTimes(1);
  });

  it("service muet : jamais le message anglais du navigateur, et « Relancer l'import » garde l'URL", async () => {
    const pilote = fluxPilote();
    importEventStream.mockReturnValue(pilote.flux());
    const { naviguer } = monter();
    fireEvent.change(screen.getByRole("textbox", { name: /Adresse des résultats/ }), {
      target: { value: URL_KLIKEGO },
    });
    await screen.findByText("Chronométreur reconnu : Klikego");
    await lancer();
    naviguer(false);
    const { echouer } = pilote;
    await act(async () => echouer(new TypeError("Failed to fetch")));

    await waitFor(() => expect(toast.error).toHaveBeenCalledTimes(1));
    const [titre, options] = dernier(toast.error);
    expect(titre).toBe("Le service n'a pas répondu");
    expect(options.description).not.toMatch(/Failed to fetch/);
    expect(options.action.label).toBe("Relancer l'import");
    expect(reportPendingProvider).not.toHaveBeenCalled();

    importEventStream.mockReturnValue(fluxPilote().flux());
    vi.mocked(captureEvent).mockClear();
    options.action.onClick();
    expect(captureEvent).toHaveBeenCalledWith("results_import_started", { provider: "klikego" });
    expect(importEventStream).toHaveBeenCalledTimes(2);
    expect(importEventStream.mock.calls[1][0]).toBe(URL_KLIKEGO);
    expect(push).toHaveBeenCalledWith("/ajouter");
  });

  it("plafond de débit : dit le délai d'attente, sans signaler le fournisseur", async () => {
    const { echouer } = await lancerPuisQuitter();
    await act(async () => echouer(new ApiError(429, "Trop de demandes", 180)));

    await waitFor(() => expect(toast.warning).toHaveBeenCalledTimes(1));
    const [titre, options] = dernier(toast.warning);
    expect(titre).toBe("Trop d'imports dans l'heure");
    expect(options.description).toBe("Réessayez dans 3 minutes.");
    expect(toast.error).not.toHaveBeenCalled();
    expect(reportPendingProvider).not.toHaveBeenCalled();
  });

  it("remonte le formulaire sur l'import en cours et n'en relance pas un second", async () => {
    const { terminer, naviguer } = await lancerPuisQuitter();
    naviguer(true);

    expect(screen.getByRole("textbox", { name: /Adresse des résultats/ })).toHaveValue(URL_KLIKEGO);
    expect(screen.getByRole("button", { name: /Annuler l'import/ })).toBeInTheDocument();
    fireEvent.keyDown(screen.getByRole("textbox", { name: /Adresse des résultats/ }), { key: "Enter" });
    expect(importEventStream).toHaveBeenCalledTimes(1);

    // Revenu sur l'écran, c'est lui qui rend le bilan : pas de toast global.
    await act(async () => terminer(FIN));
    await waitFor(() => expect(refresh).toHaveBeenCalled());
    expect(toast.success).not.toHaveBeenCalled();
  });

  it("garde l'horloge de l'import au retour sur l'écran, sans repartir de zéro", async () => {
    const { terminer, naviguer } = await lancerPuisQuitter();
    const apresLancement = Date.now();

    vi.spyOn(Date, "now").mockReturnValue(apresLancement + 65_000);
    naviguer(true);

    expect(screen.getByText(/Import en cours depuis 1 min 5 s/)).toBeInTheDocument();
    await act(async () => terminer(FIN));
  });

  it("prévient avant de fermer l'onglet tant que l'import tourne, formulaire démonté compris", async () => {
    const { flux, terminer } = fluxPilote();
    importEventStream.mockReturnValue(flux());
    const { naviguer } = monter();
    const avant = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(avant);
    expect(avant.defaultPrevented).toBe(false);

    await lancer();
    naviguer(false);
    const pendant = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(pendant);
    expect(pendant.defaultPrevented).toBe(true);

    await act(async () => terminer(FIN));
    const apres = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(apres);
    expect(apres.defaultPrevented).toBe(false);
  });

  it("ne coupe pas le flux au démontage du formulaire", async () => {
    const { flux, terminer } = fluxPilote();
    let signal: AbortSignal | undefined;
    importEventStream.mockImplementation((_url: string, s: AbortSignal) => {
      signal = s;
      return flux();
    });
    const { naviguer } = monter();
    await lancer();

    naviguer(false);

    expect(signal?.aborted).toBe(false);
    await act(async () => terminer(FIN));
  });
});

// #1367 : un import qui échoue se compte une fois, que l'écran soit monté ou non.
describe("ImportStreamProvider — télémétrie d'échec", () => {
  const echecs = () => captureEvent.mock.calls.filter(([nom]) => nom === "results_import_failed");

  it.each([
    ["page illisible", "lecture", (p: ReturnType<typeof fluxPilote>) => p.terminer({ phase: "error", message: "x" } as ImportProgressEvent)],
    ["service muet", "service", (p: ReturnType<typeof fluxPilote>) => p.echouer(new TypeError("Failed to fetch"))],
    ["plafond", "plafond", (p: ReturnType<typeof fluxPilote>) => p.echouer(new ApiError(429, "Trop de demandes", 180))],
  ])("écran monté, %s : un seul results_import_failed", async (_cas, reason, finir) => {
    const pilote = fluxPilote();
    importEventStream.mockReturnValue(pilote.flux());
    monter();
    await lancer();

    await act(async () => finir(pilote));

    await waitFor(() => expect(echecs()).toHaveLength(1));
    await act(async () => {});
    expect(echecs()).toHaveLength(1);
    // #1528 : une cause fermée, jamais le message (qui peut citer une URL ou un nom).
    expect(echecs()[0][1]).toEqual({ reason });
  });

  it.each([
    ["deferred", "results_import_deferred"],
    ["deferral_failed", "results_import_failed"],
  ])("épreuve trop grande, %s : compté une fois, sous %s", async (errorKind, evenement) => {
    const pilote = fluxPilote();
    importEventStream.mockReturnValue(pilote.flux());
    monter();
    await lancer();

    await act(async () => pilote.terminer({ phase: "error", message: "x", error_kind: errorKind } as ImportProgressEvent));

    await waitFor(() => expect(captureEvent.mock.calls.filter(([nom]) => nom === evenement)).toHaveLength(1));
    expect(echecs()).toHaveLength(evenement === "results_import_failed" ? 1 : 0);
  });

  it("écran quitté puis rouvert : un seul results_import_failed", async () => {
    const pilote = await lancerPuisQuitter();
    await act(async () => pilote.echouer(new TypeError("Failed to fetch")));
    await waitFor(() => expect(echecs()).toHaveLength(1));

    pilote.naviguer(true);
    await act(async () => {});

    expect(echecs()).toHaveLength(1);
  });

  it("écran quitté pendant l'import puis rouvert avant l'échec : un seul results_import_failed", async () => {
    const pilote = await lancerPuisQuitter();
    pilote.naviguer(true);

    await act(async () => pilote.echouer(new TypeError("Failed to fetch")));

    await waitFor(() => expect(echecs()).toHaveLength(1));
    await act(async () => {});
    expect(echecs()).toHaveLength(1);
  });
});

// #1868 : un import abouti se compte une fois, avec la même forme, écran monté ou non.
describe("ImportStreamProvider — télémétrie de fin", () => {
  const fins = () => captureEvent.mock.calls.filter(([nom]) => nom === "results_import_completed");
  const DOUBLON = { ...FIN, imported: 0, updated: 0, skipped: 120, cached: true };
  const IGNORE = {
    ...FIN, imported: 0, updated: 0, skipped: 0,
    passive_sources: [{ url: URL_KLIKEGO, message: "Adresse non enregistrée." }],
  };

  describe.each([["écran monté", false], ["écran quitté", true]])("%s", (_nom, quitter) => {
    it.each([
      ["import", FIN, false],
      ["doublon", DOUBLON, true],
      ["import ignoré", IGNORE, false],
    ])("%s : un seul results_import_completed", async (_cas, fin, cached) => {
      const pilote = fluxPilote();
      importEventStream.mockReturnValue(pilote.flux());
      const { naviguer } = monter();
      await lancer();
      if (quitter) naviguer(false);

      await act(async () => pilote.terminer(fin as ImportProgressEvent));
      await waitFor(() => expect(fins()).toHaveLength(1));
      naviguer(true);
      await act(async () => {});

      expect(fins()).toEqual([[
        "results_import_completed",
        { imported_count: fin.imported, skipped_count: fin.skipped, course_count: 1, cached },
      ]]);
    });
  });
});

// #1869 : on ne signale un fournisseur que quand c'est lui, ou l'adresse, qui manque.
describe("ImportStreamProvider — signalement du fournisseur", () => {
  it.each([
    ["unsupported_provider", 1],
    ["unsupported_url", 1],
    ["results_unavailable", 0],
    ["scraper", 0],
  ])("écran quitté, %s : %i signalement", async (error_kind, appels) => {
    const { terminer } = await lancerPuisQuitter();
    await act(async () => terminer({ phase: "error", message: "x", error_kind } as ImportProgressEvent));

    await waitFor(() => expect(toast.error).toHaveBeenCalledTimes(1));
    expect(reportPendingProvider).toHaveBeenCalledTimes(appels);
  });
});

const NOTICE = {
  url: URL_KLIKEGO,
  course_name: "Triathlon de Nantes",
  message: "Des résultats appartiennent à une épreuve absorbée : ils n'ont pas été enregistrés.",
};

describe("ImportStreamProvider — un lien qui n'enregistre rien (#2293)", () => {
  it("toast et écran disent la même chose, sans succès", async () => {
    const { terminer, naviguer } = await lancerPuisQuitter();
    await act(async () => terminer({ ...FIN, total: 0, imported: 0, updated: 0, skipped: 0, courses: [] }));

    await waitFor(() => expect(toast.warning).toHaveBeenCalledTimes(1));
    const [titre, options] = dernier(toast.warning);
    expect(titre).toBe("Aucun résultat à enregistrer");
    expect(options.description).toBe("Vérifiez que la page affiche un classement, ou saisissez votre résultat à la main.");
    expect(toast.success).not.toHaveBeenCalled();

    naviguer(true);
    expect(screen.getByText("Aucun résultat à enregistrer")).toBeInTheDocument();
    expect(screen.getByText(options.description)).toBeInTheDocument();
  });
});

describe("ImportStreamProvider — import ignoré (#2018)", () => {
  it("toast et écran disent le message du serveur, jamais « déjà enregistrés »", async () => {
    const { terminer, naviguer } = await lancerPuisQuitter();
    await act(async () =>
      terminer({ ...FIN, imported: 0, updated: 0, skipped: 120, courses: [], passive_sources: [NOTICE] }),
    );

    await waitFor(() => expect(toast.warning).toHaveBeenCalledTimes(1));
    const [titre, options] = dernier(toast.warning);
    expect(titre).toBe("Aucun résultat enregistré");
    expect(options.description).toBe(NOTICE.message);
    expect(toast.message).not.toHaveBeenCalled();
    expect(refresh).not.toHaveBeenCalled();

    naviguer(true);
    expect(screen.getByText("Aucun résultat enregistré")).toBeInTheDocument();
    expect(screen.getByText(NOTICE.message)).toBeInTheDocument();
    expect(screen.queryByText("Résultats déjà enregistrés")).not.toBeInTheDocument();
  });

  it("ajoute le message au bilan quand des résultats sont importés", async () => {
    const { terminer } = await lancerPuisQuitter();
    await act(async () => terminer({ ...FIN, passive_sources: [NOTICE] }));

    await waitFor(() => expect(toast.success).toHaveBeenCalledTimes(1));
    const [, options] = dernier(toast.success);
    expect(options.description).toContain("118 résultats ajoutés");
    expect(options.description).toContain(NOTICE.message);
  });
});

describe("ImportStreamProvider — plusieurs explications", () => {
  const passive_sources = [NOTICE, { ...NOTICE, message: "Autre explication." }];

  it.each([
    ["ignoré", { imported: 0, updated: 0, skipped: 120 }, "warning"],
    ["abouti", {}, "success"],
  ] as const)("toast d'un import %s : un compte, et « Voir le bilan »", async (_cas, chiffres, ton) => {
    const { terminer } = await lancerPuisQuitter();
    await act(async () => terminer({ ...FIN, ...chiffres, passive_sources }));

    await waitFor(() => expect(toast[ton]).toHaveBeenCalledTimes(1));
    const [, options] = dernier(toast[ton]);
    expect(options.description).toContain("2 explications à lire dans le bilan.");
    expect(options.description).not.toContain(NOTICE.message);
    expect(options.action.label).toBe("Voir le bilan");
  });
});

describe("ImportStreamProvider — portée d'un import repris (#1902)", () => {
  it("réaffiche la portée choisie et relance avec elle", async () => {
    vi.mocked(apiClient.detectProvider).mockResolvedValue({
      provider: "klikego", supported: true, fanout: true, default_single_heat: true,
    });
    const pilote = fluxPilote();
    importEventStream.mockReturnValueOnce(pilote.flux()).mockReturnValue(fluxPilote().flux());
    const { naviguer } = monter();
    fireEvent.change(screen.getByRole("textbox", { name: /Adresse des résultats/ }), {
      target: { value: URL_KLIKEGO },
    });
    fireEvent.click(await screen.findByRole("radio", { name: /tout l'événement/ }));
    fireEvent.click(screen.getByRole("button", { name: /Enregistrer les résultats/ }));
    naviguer(false);
    await act(async () => pilote.terminer(PARTIEL));
    naviguer(true);

    expect(await screen.findByRole("radio", { name: /tout l'événement/ })).toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Relancer l'import" }));

    await waitFor(() => expect(importEventStream).toHaveBeenCalledTimes(2));
    expect(importEventStream.mock.calls[1][2]).toBe(false);
  });
});

describe("ImportStreamProvider — flux coupé après son ouverture (#2230)", () => {
  it("le toast dit que l'import a pu continuer et propose de renvoyer l'adresse", async () => {
    let fermer!: () => void;
    const coupure = new Promise<void>((resolve) => {
      fermer = resolve;
    });
    importEventStream.mockReturnValue(
      (async function* () {
        yield { phase: "scraping" } as ImportProgressEvent;
        await coupure;
      })(),
    );
    const { naviguer } = monter();
    await lancer();
    naviguer(false);

    await act(async () => fermer());

    await waitFor(() => expect(toast.warning).toHaveBeenCalledTimes(1));
    const [titre, options] = dernier(toast.warning);
    expect(titre).toBe("Connexion coupée avant la fin");
    expect(options.description).toContain("l'import a pu continuer");
    expect(options.description).toContain("sans risque");
    expect(options.action.label).toBe("Renvoyer l'adresse");
    expect(toast.error).not.toHaveBeenCalled();
    expect(captureEvent).toHaveBeenCalledWith("results_import_failed", { reason: "coupure" });
  });
});
