import { describe, it, expect, vi, beforeAll, beforeEach } from "vitest";
import { act, render, screen, waitFor, fireEvent, within } from "@testing-library/react";
import { configure, getConfig } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { HeatFailure, ImportedCourse } from "@/lib/types";

// Le titre d'issue est aussi annoncé (#2302) : les requêtes texte ne visent que l'affiché.
configure({ defaultIgnore: `${getConfig().defaultIgnore}, [data-testid="issue-import"] p.sr-only` });

// Ces tests contrôlent l'état du hook d'import de bout en bout pour n'observer
// que le rendu — l'objectif est de câbler la phase `done` sur /courses/{id} (#135)
// et le rafraîchissement RSC (#201). Le repli « échec → saisie manuelle », lui,
// vivait dans `ScrapeForm.test` : ce fichier a été supprimé avec le composant
// qu'il testait, le repli est resté, son test l'a suivi ici.
const importMock = vi.hoisted(() => {
  let state = {
    running: false,
    phase: "idle" as string,
    message: "",
    total: 0,
    progress: 0,
    imported: 0,
    updated: 0,
    skipped: 0,
    cached: false,
    courses: [] as ImportedCourse[],
    heatsEnumerated: 0,
    heatsImported: 0,
    heatsCached: 0,
    heatsFailed: 0,
    failures: [] as HeatFailure[],
    passiveSources: [] as { url: string; course_name: string; message: string }[],
    error: null as string | null,
    errorStatus: null as number | null,
    errorKind: null as string | null,
    retryAfter: null as number | null,
    heatIndex: 0,
    heatsScrapingTotal: 0,
    heatLabel: "",
    detailDone: 0,
    detailTotal: 0,
    startedAt: 0,
    endedAt: 0,
  };
  return {
    start: vi.fn(),
    attach: () => () => {},
    cancel: vi.fn(),
    reset: vi.fn(),
    get: () => state,
    set: (patch: Partial<typeof state>) => {
      state = { ...state, ...patch };
    },
  };
});

vi.mock("@/hooks/useImportStream", () => ({
  useImportStream: () => ({
    state: importMock.get(),
    url: "",
    start: importMock.start,
    cancel: importMock.cancel,
    reset: importMock.reset,
    attach: importMock.attach,
  }),
}));

const refreshMock = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: refreshMock, push: vi.fn() }),
}));

vi.mock("@/lib/api/client", () => ({
  apiClient: {
    detectProvider: vi.fn().mockResolvedValue({ provider: "klikego", supported: true }),
    listProviders: vi.fn().mockResolvedValue(["klikego", "wiclax"]),
    reportPendingProvider: vi.fn().mockResolvedValue({}),
    saveParticipation: vi.fn().mockResolvedValue({}),
  },
}));

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn(), message: vi.fn(), warning: vi.fn() } }));

const { captureEvent } = vi.hoisted(() => ({ captureEvent: vi.fn() }));
vi.mock("@/lib/posthog", () => ({ captureEvent }));

import { TcnScrapeForm } from "./TcnScrapeForm";
import { apiClient } from "@/lib/api/client";
import { toast } from "sonner";

/** La région d'annonce de l'issue d'import (#2302). */
const annonceIssue = () => screen.getByTestId("issue-import").querySelector('[role="status"]');

/** Le champ URL, désigné par son nom accessible — le placeholder n'en est pas
 *  un, et il disparaît dès que « Coller » remplit le champ. */
const champUrl = () => screen.getByRole("textbox", { name: /Adresse des résultats/ });

function renderForm() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const utils = render(
    <QueryClientProvider client={qc}>
      <TcnScrapeForm />
    </QueryClientProvider>,
  );
  return {
    ...utils,
    rerenderForm: () =>
      utils.rerender(
        <QueryClientProvider client={qc}>
          <TcnScrapeForm />
        </QueryClientProvider>,
      ),
  };
}

// ManualResultForm loads lazily (#1395): warm its module graph outside any case
// timeout (#1389).
beforeAll(async () => {
  await import("./ManualResultForm");
}, 30_000);

beforeEach(() => {
  vi.clearAllMocks();
  // `clearAllMocks` efface les appels enregistrés, pas l'implémentation posée
  // par un `mockResolvedValue` d'un test précédent : sans ce repli, un test qui
  // détourne `detectProvider` fait fuir sa réponse vers les suivants.
  vi.mocked(apiClient.detectProvider).mockResolvedValue({ provider: "klikego", supported: true });
  importMock.set({
    running: false,
    phase: "idle",
    imported: 0,
    updated: 0,
    skipped: 0,
    cached: false,
    courses: [],
    heatsEnumerated: 0,
    heatsImported: 0,
    heatsCached: 0,
    heatsFailed: 0,
    failures: [],
    passiveSources: [],
    error: null,
    errorStatus: null,
    errorKind: null,
    retryAfter: null,
    heatIndex: 0,
    heatsScrapingTotal: 0,
    heatLabel: "",
    detailDone: 0,
    detailTotal: 0,
    startedAt: 0,
    endedAt: 0,
  });
});

describe("TcnScrapeForm — navigation vers les courses importées (#135)", () => {
  it("solo : rend un bouton primary qui file vers /courses/{id}", () => {
    importMock.set({
      phase: "done",
      imported: 12,
      skipped: 0,
      courses: [
        { id: 42, name: "Triathlon de Nantes 2026", event_type: "triathlon-m" },
      ],
    });
    renderForm();
    const link = screen.getByRole("link", { name: "Voir les résultats" });
    expect(link.getAttribute("href")).toBe("/courses/42");
    // #2277 : le nom est dans le bandeau, pas dans le bouton, qui ne se coupe pas.
    expect(screen.getByText("Épreuve : Triathlon de Nantes 2026")).toBeInTheDocument();
  });

  it("multi : rend un sélecteur, avec la 1re course pré-sélectionnée", () => {
    importMock.set({
      phase: "done",
      imported: 300,
      skipped: 0,
      courses: [
        { id: 1, name: "Triathlon S", event_type: "triathlon-s" },
        { id: 2, name: "Triathlon M", event_type: "triathlon-m" },
        { id: 3, name: "Triathlon L", event_type: "triathlon-l" },
      ],
    });
    renderForm();
    // Le titre du sélecteur annonce le nombre d'épreuves (compteur unique —
    // le reste du texte est en fragments donc pas testé littéralement).
    // « épreuve », jamais « course », dans un libellé (revue de code #478).
    expect(screen.getByText(/3 épreuves importées/)).toBeInTheDocument();
    // #1402 : surtitre en orange profond (contraste AA), pas en orange de marque.
    expect(screen.getByText(/3 épreuves importées/).style.color).toBe("var(--tcn-orange-deeper)");
    // Le bouton file vers la première course par défaut, sans interaction.
    const link = screen.getByRole("link", { name: /Voir les résultats/ });
    expect(link.getAttribute("href")).toBe("/courses/1");
  });

  it("multi : le sélecteur tient dans le bandeau à 360 px et borde le champ à 3:1 (#1608, #1609)", () => {
    importMock.set({
      phase: "done",
      imported: 300,
      skipped: 0,
      courses: [
        { id: 1, name: "Triathlon S", event_type: "triathlon-s" },
        { id: 2, name: "Triathlon M", event_type: "triathlon-m" },
      ],
    });
    renderForm();
    const field = screen.getByRole("combobox", { name: /Choisir l'épreuve/ }).closest("label")!;
    expect(field.style.minWidth).toBe("0px");
    expect(field.getAttribute("style")).toContain("1.5px solid var(--tcn-text-faint)");
    fireEvent.focus(screen.getByRole("combobox", { name: /Choisir l'épreuve/ }));
    expect(field.style.outline).toBe("2px solid var(--tcn-orange)");
  });

  it("multi : sélectionner une autre course met à jour la cible du bouton", async () => {
    importMock.set({
      phase: "done",
      imported: 300,
      skipped: 0,
      courses: [
        { id: 1, name: "Triathlon S", event_type: "triathlon-s" },
        { id: 2, name: "Triathlon M", event_type: "triathlon-m" },
      ],
    });
    renderForm();
    // Le sélecteur est un `<select>` natif restylé (label accessible via aria-label).
    const select = screen.getByRole("combobox", { name: /Choisir l'épreuve/ });
    await userEvent.selectOptions(select, "2");
    expect(
      screen.getByRole("link", { name: /Voir les résultats/ }).getAttribute("href"),
    ).toBe("/courses/2");
  });

  it("propose aussi la navigation sur le doublon (résultats déjà en base)", () => {
    // Chemin cache TTL frais : imported=0, skipped>0, cached=true.
    importMock.set({
      phase: "done",
      cached: true,
      imported: 0,
      skipped: 250,
      courses: [
        { id: 7, name: "Duathlon de La Baule 2026", event_type: "duathlon-s" },
      ],
    });
    renderForm();
    // L'alerte doublon (title « Résultats déjà enregistrés ») doit exister ET
    // porter le lien : c'est le point de l'issue #135 pour ce cas.
    expect(screen.getByText(/Résultats déjà enregistrés/)).toBeInTheDocument();
    const link = screen.getByRole("link", { name: "Voir les résultats" });
    expect(link.getAttribute("href")).toBe("/courses/7");
    expect(screen.getByText("Épreuve : Duathlon de La Baule 2026")).toBeInTheDocument();
  });

  it("ne rend rien si le backend n'a remonté aucune course (import vide)", () => {
    importMock.set({
      phase: "done",
      imported: 0,
      skipped: 0,
      courses: [],
    });
    renderForm();
    expect(screen.queryByRole("link", { name: /Voir les résultats/ })).not.toBeInTheDocument();
  });
});

describe("TcnScrapeForm — validation de l'URL avant appel backend (#249)", () => {
  it("bouton désactivé et pas d'appel `start` sur entrée non-URL", async () => {
    renderForm();
    const bouton = screen.getByRole("button", { name: /Enregistrer les résultats/ });
    // À vide, le bouton est déjà désactivé (rien à envoyer).
    expect(bouton).toBeDisabled();

    const input = champUrl();
    await userEvent.type(input, "pas une url");
    expect(bouton).toBeDisabled();
    // Message d'erreur affiché en français.
    expect(screen.getByRole("alert")).toHaveTextContent(/URL valide/i);

    // Un clic quand-même ne doit rien envoyer au backend.
    await userEvent.click(bouton);
    expect(importMock.start).not.toHaveBeenCalled();
  });

  it("touche Entrée n'envoie rien sur entrée invalide", async () => {
    renderForm();
    const input = champUrl();
    await userEvent.type(input, "javascript:alert(1){enter}");
    expect(importMock.start).not.toHaveBeenCalled();
    // Champ marqué invalide pour les lecteurs d'écran.
    expect(input).toHaveAttribute("aria-invalid", "true");
  });

  it("URL http(s) valide : bouton actif, pas d'erreur, `start` appelé", async () => {
    renderForm();
    const input = champUrl();
    await userEvent.type(input, "https://www.klikego.com/resultats/x");
    const bouton = screen.getByRole("button", { name: /Enregistrer les résultats/ });
    expect(bouton).not.toBeDisabled();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    await userEvent.click(bouton);
    expect(importMock.start).toHaveBeenCalledWith("https://www.klikego.com/resultats/x", true, null);
  });
});

describe("TcnScrapeForm — rafraîchissement de la liste après import (#201)", () => {
  it("appelle router.refresh() quand le SSE émet phase=done avec un import réel", () => {
    const { rerenderForm } = renderForm();
    importMock.set({
      phase: "done",
      cached: false,
      imported: 12,
      skipped: 0,
      courses: [{ id: 42, name: "Triathlon de Nantes 2026", event_type: "triathlon-m" }],
    });
    rerenderForm();
    expect(refreshMock).toHaveBeenCalledTimes(1);
  });

  // #1062 : monté sur un import déjà terminé, l'écran montre le bilan que le
  // provider a déjà traité (rafraîchissement, signalement, toast) sans le rejouer.
  it("ne rejoue pas la fin d'un import terminé avant son montage", () => {
    importMock.set({
      phase: "done",
      imported: 12,
      courses: [{ id: 42, name: "Triathlon de Nantes 2026", event_type: "triathlon-m" }],
    });
    renderForm();
    expect(refreshMock).not.toHaveBeenCalled();
    expect(screen.getByText("Résultats enregistrés avec succès !")).toBeInTheDocument();
  });

  it("n'appelle pas router.refresh() sur un doublon (cache TTL frais)", () => {
    importMock.set({
      phase: "done",
      cached: true,
      imported: 0,
      skipped: 250,
      courses: [{ id: 7, name: "Duathlon de La Baule 2026", event_type: "duathlon-s" }],
    });
    renderForm();
    expect(refreshMock).not.toHaveBeenCalled();
  });

  it("n'appelle pas router.refresh() tant que la phase n'est pas `done`", () => {
    importMock.set({
      phase: "scraping",
      imported: 0,
      skipped: 0,
      courses: [],
    });
    renderForm();
    expect(refreshMock).not.toHaveBeenCalled();
  });
});

describe("TcnScrapeForm — un seul verdict avant d'essayer (#492, ACT-6)", () => {
  it("annonce l'adresse non reconnue une seule fois, et nulle part ailleurs", async () => {
    vi.mocked(apiClient.detectProvider).mockResolvedValue({ provider: "", supported: false });
    renderForm();
    await userEvent.type(champUrl(), "https://chronopuce.test/x");

    expect(
      await screen.findByText("Aucun chronométreur ne reconnaît cette adresse."),
    ).toBeInTheDocument();
    // Le badge rouge et l'alerte jaune disaient le même verdict au même
    // moment : trois formulations font douter qu'il s'agisse du même.
    expect(screen.queryByText("Non supporté — saisie manuelle")).not.toBeInTheDocument();
    expect(screen.queryByText("Impossible d'importer automatiquement")).not.toBeInTheDocument();
    expect(importMock.start).not.toHaveBeenCalled();
  });

  it("désactive le bouton principal quand aucun chronométreur ne reconnaît l'adresse", async () => {
    vi.mocked(apiClient.detectProvider).mockResolvedValue({ provider: "", supported: false });
    renderForm();
    await userEvent.type(champUrl(), "https://chronopuce.test/x");

    // Il restait actif et promettait le contraire du verdict affiché juste
    // au-dessus : `disabled` ne testait que `running || !urlIsValid`.
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Enregistrer les résultats/ })).toBeDisabled(),
    );
  });

  it("rattache le bouton principal au verdict qui le désactive", async () => {
    // Le bouton se désactivait en silence : sans `aria-describedby`, la raison
    // du blocage n'est nulle part pour qui l'atteint au clavier (WCAG 4.1.3).
    vi.mocked(apiClient.detectProvider).mockResolvedValue({ provider: "", supported: false });
    renderForm();
    await userEvent.type(champUrl(), "https://chronopuce.test/x");

    const verdict = await screen.findByText(/Aucun chronométreur ne reconnaît/).then((n) => n.closest<HTMLElement>("[role=status]")!);
    expect(screen.getByRole("button", { name: /Enregistrer les résultats/ })).toHaveAttribute(
      "aria-describedby",
      verdict.id,
    );
  });

  it("n'ouvre pas la saisie manuelle par-dessus un import qui tourne", async () => {
    // L'ancienne alerte anticipée portait un `phase === "idle"` : éditer le
    // champ pendant un import affichait sinon la sortie manuelle à côté de la
    // barre de progression, et ouvrait un formulaire sous un import en cours.
    vi.mocked(apiClient.detectProvider).mockResolvedValue({ provider: "", supported: false });
    importMock.set({ phase: "scraping", running: true });
    renderForm();
    await userEvent.type(champUrl(), "https://chronopuce.test/x");

    await screen.findByText(/Aucun chronométreur ne reconnaît/);
    expect(screen.queryByRole("button", { name: "Saisir à la main" })).not.toBeInTheDocument();
  });

  it("la touche Entrée ne contourne pas le bouton désactivé", async () => {
    vi.mocked(apiClient.detectProvider).mockResolvedValue({ provider: "", supported: false });
    renderForm();
    await userEvent.type(champUrl(), "https://chronopuce.test/x");
    await screen.findByText("Aucun chronométreur ne reconnaît cette adresse.");

    await userEvent.type(champUrl(), "{enter}");

    expect(importMock.start).not.toHaveBeenCalled();
  });

  it("laisse le bouton actif quand le chronométreur est reconnu, et le dit", async () => {
    renderForm();
    await userEvent.type(champUrl(), "https://www.klikego.com/resultats/x");

    expect(await screen.findByText("Chronométreur reconnu : Klikego")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Enregistrer les résultats/ })).not.toBeDisabled();
  });

  it("au repos, nomme les chronométreurs pris en charge avant tout collage", async () => {
    renderForm();

    expect(await screen.findByText("Klikego")).toBeInTheDocument();
    expect(screen.getByText("Wiclax")).toBeInTheDocument();
  });

  it("« Saisir à la main » depuis le verdict ouvre le formulaire", async () => {
    vi.mocked(apiClient.detectProvider).mockResolvedValue({ provider: "", supported: false });
    renderForm();
    await userEvent.type(champUrl(), "https://chronopuce.test/x");

    await userEvent.click(await screen.findByRole("button", { name: "Saisir à la main" }));

    expect(
      await screen.findByRole("button", { name: "Enregistrer votre participation" }),
    ).toBeInTheDocument();
  });
});

describe("TcnScrapeForm — portée de l'import (#698)", () => {
  it("n'affiche pas le contrôle pour un provider sans fanout", async () => {
    vi.mocked(apiClient.detectProvider).mockResolvedValue({
      provider: "timepulse", supported: true, fanout: false, default_single_heat: true,
    });
    renderForm();
    await userEvent.type(champUrl(), "https://timepulse.fr/x");
    // Le verdict d'abord : `toHaveBeenCalled` ne prouve que l'**appel**, et
    // l'absence était donc constatée avant même que la réponse résolue ait été
    // rendue — un négatif qui serait passé quoi qu'affiche le composant.
    await screen.findByText(/Chronométreur reconnu/);
    expect(screen.queryByRole("group", { name: /Portée de l'import/ })).not.toBeInTheDocument();
  });

  it("nomme le groupe d'options à l'écran, pas seulement aux lecteurs d'écran", async () => {
    // `aria-label` sur un `role="radiogroup"` est invisible aux yeux : les deux
    // options s'affichaient sans que rien ne dise de quoi elles sont les deux
    // faces. `<fieldset>`/`<legend>` nomme le groupe pour tout le monde.
    vi.mocked(apiClient.detectProvider).mockResolvedValue({
      provider: "klikego", supported: true, fanout: true, default_single_heat: true,
    });
    renderForm();
    await userEvent.type(champUrl(), "https://www.klikego.com/resultats/foo/1?heat=x");

    const groupe = await screen.findByRole("group", { name: /Portée de l'import/ });
    expect(within(groupe).getByText("Portée de l'import")).toBeVisible();
  });

  it("affiche le contrôle et pré-coche « import unique » quand le serveur le recommande", async () => {
    // Klikego sur une URL portant `?heat=` : depuis la revue finale de #698,
    // c'est le seul genre de réponse où le backend recommande vraiment
    // « import unique » — un fan-out sans sélecteur d'URL rend `false`.
    vi.mocked(apiClient.detectProvider).mockResolvedValue({
      provider: "klikego", supported: true, fanout: true, default_single_heat: true,
    });
    renderForm();
    await userEvent.type(champUrl(), "https://www.klikego.com/resultats/foo/1?heat=triathlon-s");
    await waitFor(() =>
      expect(screen.getByRole("radio", { name: /uniquement cette page/ })).toBeChecked(),
    );
    expect(screen.getByRole("radio", { name: /tout l.événement/ })).not.toBeChecked();
  });

  it("pré-coche « fanout complet » quand le serveur le recommande (Klikego sans sélecteur)", async () => {
    vi.mocked(apiClient.detectProvider).mockResolvedValue({
      provider: "klikego", supported: true, fanout: true, default_single_heat: false,
    });
    renderForm();
    await userEvent.type(champUrl(), "https://www.klikego.com/resultats/foo/1");
    await waitFor(() =>
      expect(screen.getByRole("radio", { name: /tout l.événement/ })).toBeChecked(),
    );
    await userEvent.click(screen.getByRole("button", { name: /Enregistrer les résultats/ }));
    expect(importMock.start).toHaveBeenCalledWith(
      "https://www.klikego.com/resultats/foo/1", false, "klikego",
    );
  });

  it("permet de basculer vers le fanout complet, et `start` reçoit `false`", async () => {
    const url = "https://www.klikego.com/resultats/foo/1?heat=triathlon-s";
    vi.mocked(apiClient.detectProvider).mockResolvedValue({
      provider: "klikego", supported: true, fanout: true, default_single_heat: true,
    });
    renderForm();
    await userEvent.type(champUrl(), url);
    await waitFor(() =>
      expect(screen.getByRole("radio", { name: /tout l.événement/ })).toBeInTheDocument(),
    );
    await userEvent.click(screen.getByRole("radio", { name: /tout l.événement/ }));
    await userEvent.click(screen.getByRole("button", { name: /Enregistrer les résultats/ }));
    expect(importMock.start).toHaveBeenCalledWith(url, false, "klikego");
  });
});

describe("TcnScrapeForm — le champ URL au doigt (#492, ACT-5)", () => {
  it("déclare le clavier que ce champ attend", async () => {
    renderForm();
    const champ = champUrl();

    // Une URL n'est ni capitalisée, ni corrigée, et la touche d'action du
    // clavier mobile doit lancer l'import plutôt qu'insérer un retour ligne.
    expect(champ).toHaveAttribute("autocapitalize", "none");
    expect(champ).toHaveAttribute("spellcheck", "false");
    expect(champ).toHaveAttribute("enterkeyhint", "go");
    expect(champ).toHaveAttribute("inputmode", "url");
  });

  it("« Coller » remplit le champ depuis le presse-papiers", async () => {
    const readText = vi.fn().mockResolvedValue("https://www.klikego.com/resultats/x");
    Object.assign(navigator, { clipboard: { readText } });
    renderForm();

    await userEvent.click(screen.getByRole("button", { name: "Coller l'adresse" }));

    await waitFor(() =>
      expect(champUrl()).toHaveValue("https://www.klikego.com/resultats/x"),
    );
  });

  it("« Effacer » vide le champ, et n'apparaît que s'il y a quelque chose à effacer", async () => {
    renderForm();
    expect(screen.queryByRole("button", { name: "Effacer l'adresse" })).not.toBeInTheDocument();

    await userEvent.type(champUrl(), "https://www.klikego.com/resultats/x");
    await userEvent.click(screen.getByRole("button", { name: "Effacer l'adresse" }));

    expect(champUrl()).toHaveValue("");
  });
});

describe("TcnScrapeForm — repli sur échec d'import", () => {
  it("signale le fournisseur et bascule en saisie manuelle", async () => {
    const { rerenderForm } = renderForm();
    await userEvent.type(
      champUrl(),
      "http://x.test/ev",
    );
    await userEvent.click(screen.getByRole("button", { name: /Enregistrer les résultats/ }));
    importMock.set({ phase: "error", error: "boom", errorKind: "unsupported_provider" });
    rerenderForm();

    await waitFor(() =>
      expect(apiClient.reportPendingProvider).toHaveBeenCalledWith("http://x.test/ev"),
    );
    expect(
      await screen.findByRole("button", { name: "Enregistrer votre participation" }),
    ).toBeInTheDocument();
  });
});

describe("TcnScrapeForm — trois échecs, trois écrans (#491, ACT-2)", () => {
  it("plafond de débit : annonce l'attente, sans saisie manuelle ni signalement", async () => {
    const { rerenderForm } = renderForm();
    await userEvent.type(
      champUrl(),
      "https://www.klikego.com/resultats/x",
    );
    importMock.set({ phase: "error", error: "Trop de demandes", errorStatus: 429, retryAfter: 180 });
    rerenderForm();

    expect(screen.getByText("Trop d'imports dans l'heure")).toBeInTheDocument();
    expect(screen.getByText(/Réessayez dans 3 minutes/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Saisir à la main" })).not.toBeInTheDocument();
    await waitFor(() => expect(apiClient.detectProvider).toHaveBeenCalled());
    expect(apiClient.reportPendingProvider).not.toHaveBeenCalled();
  });

  it("service muet : propose de réessayer, sans signaler le fournisseur", async () => {
    const { rerenderForm } = renderForm();
    await userEvent.type(
      champUrl(),
      "https://www.klikego.com/resultats/x",
    );
    importMock.set({ phase: "error", error: "Boum", errorStatus: 500 });
    rerenderForm();

    expect(screen.getByText("Le service n'a pas répondu")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Saisir à la main" })).not.toBeInTheDocument();
    expect(apiClient.reportPendingProvider).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole("button", { name: "Réessayer" }));
    expect(importMock.start).toHaveBeenCalledWith("https://www.klikego.com/resultats/x", true, null);
  });

  it("coupure réseau : même écran que le service muet", async () => {
    const { rerenderForm } = renderForm();
    await userEvent.type(
      champUrl(),
      "https://www.klikego.com/resultats/x",
    );
    importMock.set({ phase: "error", error: "Failed to fetch", errorStatus: 0 });
    rerenderForm();

    expect(screen.getByText("Le service n'a pas répondu")).toBeInTheDocument();
    // L'annonce dit la cause, jamais le texte anglais du navigateur (#1062).
    expect(annonceIssue()).toHaveTextContent("Le service n'a pas répondu");
    expect(apiClient.reportPendingProvider).not.toHaveBeenCalled();
  });
});

describe("TcnScrapeForm — flux coupé après son ouverture (#2230)", () => {
  it("dit que l'import a pu continuer et permet de renvoyer l'adresse", async () => {
    const { rerenderForm } = renderForm();
    await userEvent.type(champUrl(), "https://www.klikego.com/resultats/x");
    importMock.set({ phase: "error", error: "coupé", errorStatus: 0, errorKind: "stream_cut" });
    rerenderForm();

    expect(screen.getByText("Connexion coupée avant la fin")).toBeInTheDocument();
    expect(screen.getByText(/l'import a pu continuer/)).toHaveTextContent("sans risque");
    expect(screen.queryByText("Le service n'a pas répondu")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Saisir à la main" })).not.toBeInTheDocument();
    expect(apiClient.reportPendingProvider).not.toHaveBeenCalled();
    expect(annonceIssue()).toHaveTextContent("Connexion coupée avant la fin");

    await userEvent.click(screen.getByRole("button", { name: "Renvoyer l'adresse" }));
    expect(importMock.start).toHaveBeenCalledWith("https://www.klikego.com/resultats/x", true, null);
  });
});

describe("TcnScrapeForm — épreuve déjà en cours d'import (#2000)", () => {
  it("ne propose ni saisie manuelle ni signalement", async () => {
    const { rerenderForm } = renderForm();
    await userEvent.type(champUrl(), "https://www.klikego.com/resultats/x{Enter}");
    const message = "Un import de cette épreuve est déjà en cours. Réessayez dans quelques minutes.";
    importMock.set({ phase: "error", error: message, errorKind: "already_running" });
    rerenderForm();

    expect(screen.getByText("Import déjà en cours")).toBeInTheDocument();
    expect(annonceIssue()).toHaveTextContent("Import déjà en cours");
    expect(screen.queryByRole("button", { name: "Saisir à la main" })).not.toBeInTheDocument();
    expect(screen.queryByText("Saisie manuelle de votre participation")).not.toBeInTheDocument();
    expect(apiClient.reportPendingProvider).not.toHaveBeenCalled();
  });
});

describe("TcnScrapeForm — le bilan dit toute la vérité (#491, ACT-3)", () => {
  it("rend les cinq chiffres, mises à jour comprises", () => {
    importMock.set({
      phase: "done",
      imported: 12,
      updated: 5,
      skipped: 3,
      courses: [{ id: 42, name: "Triathlon de Nantes 2026", event_type: "triathlon-m" }],
    });
    renderForm();

    expect(screen.getByText(/12 résultats ajoutés/)).toBeInTheDocument();
    expect(screen.getByText(/5 mis à jour/)).toBeInTheDocument();
    expect(screen.getByText(/3 déjà présents/)).toBeInTheDocument();
  });

  it("un import qui n'a fait que mettre à jour ne s'annonce pas comme vide", () => {
    importMock.set({ phase: "done", imported: 0, updated: 40, skipped: 0, courses: [] });
    renderForm();

    expect(screen.getByText(/40 mis à jour/)).toBeInTheDocument();
    expect(screen.queryByText("Résultats déjà enregistrés")).not.toBeInTheDocument();
  });

  it("séries en échec : statut dégradé, chiffres des séries et cause de chaque échec", () => {
    importMock.set({
      phase: "done",
      imported: 120,
      updated: 0,
      skipped: 0,
      heatsEnumerated: 12,
      heatsImported: 9,
      heatsCached: 0,
      heatsFailed: 3,
      // Ce que le backend met réellement dans `reason` : `str(exc)`, anglais
      // et technique (`import_service`/`klikego.py`). L'écran ne doit pas le
      // rendre verbatim (Principe I).
      failures: [
        { heat_slug: "relais-h", reason: "Server error '502 Bad Gateway' for url 'https://x'" },
        { heat_slug: "jeunes", reason: "ReadTimeout: timed out" },
        { heat_slug: "decouverte", reason: "list index out of range" },
      ],
      courses: [{ id: 42, name: "Triathlon de Nantes 2026", event_type: "triathlon-m" }],
    });
    renderForm();

    expect(screen.getByText("Import partiel : 3 séries sur 12 manquent")).toBeInTheDocument();
    expect(screen.getByText(/Série « relais-h » : le chronométreur était indisponible/)).toBeInTheDocument();
    expect(screen.getByText(/Série « jeunes » : le chronométreur n'a pas répondu à temps/)).toBeInTheDocument();
    expect(screen.getByText(/Série « decouverte » : la page n'a pas pu être lue/)).toBeInTheDocument();
    expect(screen.queryByText(/Bad Gateway/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Relancer l'import" })).toBeInTheDocument();
  });

  it("aucune série en échec : le succès reste un succès", () => {
    importMock.set({
      phase: "done",
      imported: 120,
      heatsEnumerated: 12,
      heatsImported: 12,
      heatsFailed: 0,
      failures: [],
      courses: [{ id: 42, name: "Triathlon de Nantes 2026", event_type: "triathlon-m" }],
    });
    renderForm();

    expect(screen.getByText("Résultats enregistrés avec succès !")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Relancer l'import" })).not.toBeInTheDocument();
  });
});

describe("TcnScrapeForm — une attente habitée (#491, ACT-4)", () => {
  it("compte le temps écoulé pendant le scraping", () => {
    vi.useFakeTimers();
    try {
      importMock.set({ phase: "scraping", running: true, message: "Récupération des participants…", startedAt: Date.now() });
      renderForm();

      act(() => {
        vi.advanceTimersByTime(65_000);
      });

      expect(screen.getByText(/1 min 5 s/)).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it("« Annuler l'import » coupe le flux", async () => {
    importMock.set({ phase: "scraping", running: true, message: "Récupération des participants…" });
    renderForm();

    await userEvent.click(screen.getByRole("button", { name: "Annuler l'import" }));

    expect(importMock.cancel).toHaveBeenCalled();
  });

  // La garde `beforeunload` a rejoint `ImportStreamProvider` (#1062), testée là.
});

describe("TcnScrapeForm — suites des revues (#491)", () => {
  it("le décompte du plafond décompte vraiment", () => {
    vi.useFakeTimers();
    try {
      importMock.set({ phase: "error", error: "Trop de demandes", errorStatus: 429, retryAfter: 180, endedAt: Date.now() });
      renderForm();
      expect(screen.getByText(/Réessayez dans 3 minutes/)).toBeInTheDocument();

      act(() => {
        vi.advanceTimersByTime(130_000);
      });

      expect(screen.getByText(/moins d'une minute/)).toBeInTheDocument();

      act(() => {
        vi.advanceTimersByTime(60_000);
      });

      expect(screen.getByText(/Vous pouvez réessayer maintenant/)).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it("corriger l'adresse après un échec ne re-signale pas le fournisseur à chaque frappe", async () => {
    const { rerenderForm } = renderForm();
    const champ = champUrl();
    await userEvent.type(champ, "http://x.test/ev");
    await userEvent.click(screen.getByRole("button", { name: /Enregistrer les résultats/ }));
    importMock.set({ phase: "error", error: "boom", errorStatus: null, errorKind: "unsupported_url" });
    rerenderForm();
    await waitFor(() => expect(apiClient.reportPendingProvider).toHaveBeenCalledTimes(1));

    await userEvent.type(champ, "ent");

    expect(apiClient.reportPendingProvider).toHaveBeenCalledTimes(1);
    expect(apiClient.reportPendingProvider).toHaveBeenCalledWith("http://x.test/ev");
  });

  it("séries en échec servies par le cache : le doublon ne masque plus les manques", () => {
    importMock.set({
      phase: "done",
      cached: true,
      imported: 0,
      updated: 0,
      skipped: 250,
      heatsEnumerated: 12,
      heatsImported: 0,
      heatsCached: 11,
      heatsFailed: 1,
      failures: [{ heat_slug: "relais-h", reason: "ReadTimeout" }],
      courses: [{ id: 7, name: "Duathlon de La Baule 2026", event_type: "duathlon-s" }],
    });
    renderForm();

    expect(screen.getByText("Import partiel : 1 série sur 12 manque")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Relancer l'import" })).toBeInTheDocument();
    expect(screen.queryByText("Résultats déjà enregistrés")).not.toBeInTheDocument();
  });

  it("borne la liste des séries perdues au-delà de cinq", () => {
    importMock.set({
      phase: "done",
      imported: 10,
      heatsEnumerated: 12,
      heatsFailed: 7,
      failures: Array.from({ length: 7 }, (_, i) => ({
        heat_slug: `serie-${i}`,
        reason: "ReadTimeout",
      })),
      courses: [],
    });
    renderForm();

    expect(screen.getByText(/et 2 autres séries/)).toBeInTheDocument();
  });

  it("annuler dit ce que l'annulation laisse derrière elle", async () => {
    importMock.set({ phase: "scraping", running: true });
    renderForm();

    await userEvent.click(screen.getByRole("button", { name: "Annuler l'import" }));

    expect(importMock.cancel).toHaveBeenCalled();
    expect(toast.message).toHaveBeenCalledWith(
      "Import interrompu",
      expect.objectContaining({
        description: expect.stringContaining("déjà enregistrés sont conservés"),
      }),
    );
  });
});

describe("TcnScrapeForm — accusé de réception de la saisie manuelle (ACT-1)", () => {
  async function ouvrirSaisieManuelle() {
    vi.mocked(apiClient.detectProvider).mockResolvedValue({ provider: "", supported: false });
    renderForm();
    await userEvent.type(
      champUrl(),
      "https://chronopuce.test/x",
    );
    await userEvent.click(await screen.findByRole("button", { name: "Saisir à la main" }));
    await screen.findByRole("button", { name: "Enregistrer votre participation" });
  }

  async function saisirEtEnregistrer() {
    await userEvent.type(screen.getByLabelText("Prénom"), "Jean");
    await userEvent.type(screen.getByLabelText("Nom"), "DUPONT");
    fireEvent.change(screen.getByLabelText("Date"), { target: { value: "2026-05-16" } });
    await userEvent.type(screen.getByLabelText("Nom de l'épreuve"), "Triathlon de Nantes");
    await userEvent.selectOptions(screen.getByLabelText("Discipline"), "triathlon");
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer votre participation" }));
  }

  function participationCreee() {
    // Sans aucun identifiant (#1724) : la confirmation n'en a pas besoin.
    vi.mocked(apiClient.saveParticipation).mockResolvedValue({
      athlete_name: "DUPONT",
      event_name: "Triathlon de Nantes",
      event_type: "triathlon-m",
      is_pending_validation: true,
    } as never);
  }

  it("l'accroche annonce la validation par un bénévole au lieu de la nier", async () => {
    await ouvrirSaisieManuelle();
    expect(
      screen.getByText(/vérifiée par un bénévole du club avant d'apparaître/i),
    ).toBeInTheDocument();
  });

  it("après enregistrement, une alerte persistante dit la mise en attente, sans lien vers le résultat", async () => {
    participationCreee();
    await ouvrirSaisieManuelle();
    await saisirEtEnregistrer();

    expect(
      await screen.findByText(/en attente de validation par un bénévole du club/i),
    ).toBeInTheDocument();
    expect(screen.getByText("En attente de validation")).toBeInTheDocument();
    expect(screen.getByText(/sous quelques jours/i)).toBeInTheDocument();
    // Une saisie en attente n'est lisible que des bénévoles (#1519) : le lien
    // mènerait le public à une page introuvable.
    expect(screen.queryByRole("link", { name: /Voir ma participation/i })).not.toBeInTheDocument();
    // Le formulaire se referme : l'accusé de réception le remplace, et
    // l'invitation à saisir à la main ne contredit plus le succès affiché.
    expect(
      screen.queryByRole("button", { name: "Enregistrer votre participation" }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Saisir à la main" })).not.toBeInTheDocument();
  });

  it("annonce l'accusé de réception aux lecteurs d'écran", async () => {
    participationCreee();
    await ouvrirSaisieManuelle();
    await saisirEtEnregistrer();

    // Le formulaire est démonté au moment où la carte apparaît : sans région
    // live, plus rien n'est annoncé ni focalisé (WCAG 4.1.3, #477). L'écran en
    // porte aussi le verdict du fournisseur (#492) et l'issue d'import (#2302).
    const annonces = (await screen.findAllByRole("status")).map((n) => n.textContent);
    expect(annonces).toContainEqual(expect.stringMatching(/en attente de validation par un bénévole/i));
  });

  it("offre une sortie pour saisir une seconde participation", async () => {
    participationCreee();
    await ouvrirSaisieManuelle();
    await saisirEtEnregistrer();

    const autre = await screen.findByRole("button", { name: "Saisir une autre participation" });
    // jsdom ne mesure rien : seul le style qui laisse le libellé passer à la ligne se vérifie.
    expect(autre.style.whiteSpace).toBe("normal");
    await userEvent.click(autre);

    expect(
      await screen.findByRole("button", { name: "Enregistrer votre participation" }),
    ).toBeInTheDocument();
  });

  it("coller une nouvelle adresse non reconnue rouvre l'invitation à la saisie manuelle", async () => {
    participationCreee();
    await ouvrirSaisieManuelle();
    await saisirEtEnregistrer();
    await screen.findByText(/en attente de validation par un bénévole du club/i);

    await userEvent.type(champUrl(), "/autre");

    expect(
      await screen.findByRole("button", { name: "Saisir à la main" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByText(/en attente de validation par un bénévole du club/i),
    ).not.toBeInTheDocument();
  });

  // #1019 : un 422 champ par champ ne s'affiche plus en bloc, en anglais.
  it("un 422 de validation s'affiche sous le champ refusé, sans le message brut", async () => {
    const refus = Object.assign(new Error("String should match pattern"), {
      status: 422,
      fieldErrors: { event_type: { type: "value_error", message: "Type d'épreuve inconnu." } },
    });
    vi.mocked(apiClient.saveParticipation).mockRejectedValue(refus);
    await ouvrirSaisieManuelle();
    await saisirEtEnregistrer();

    expect(await screen.findByText("Type d'épreuve inconnu.")).toBeInTheDocument();
    expect(screen.getByText("Impossible d'enregistrer votre participation")).toBeInTheDocument();
    expect(screen.getByText(/Certains champs, signalés ci-dessous, sont refusés/)).toBeInTheDocument();
    expect(screen.queryByText(/String should/)).not.toBeInTheDocument();
  });

  it("un échec d'enregistrement laisse le formulaire ouvert et affiche une alerte persistante", async () => {
    vi.mocked(apiClient.saveParticipation).mockRejectedValue(new Error("Service indisponible"));
    await ouvrirSaisieManuelle();
    await saisirEtEnregistrer();

    expect(
      await screen.findByText("Impossible d'enregistrer votre participation"),
    ).toBeInTheDocument();
    expect(screen.getByText(/Service indisponible/)).toBeInTheDocument();
    // Ce qui a été saisi reste sous les yeux, prêt à être renvoyé.
    expect(
      screen.getByRole("button", { name: "Enregistrer votre participation" }),
    ).toBeInTheDocument();
  });
});

describe("TcnScrapeForm — progression phase C Klikego (#583)", () => {
  it("affiche l'avancement des participants au sein de la série en cours", () => {
    importMock.set({
      phase: "scraping",
      heatIndex: 1,
      heatsScrapingTotal: 3,
      heatLabel: "Triathlon S",
      detailDone: 20,
      detailTotal: 50,
    });
    renderForm();

    expect(screen.getByText("20/50 participants")).toBeInTheDocument();
  });

  it("n'affiche rien tant que la phase C n'a pas rapporté sa première tranche", () => {
    importMock.set({
      phase: "scraping",
      heatIndex: 1,
      heatsScrapingTotal: 3,
      heatLabel: "Triathlon S",
      detailDone: 0,
      detailTotal: 0,
    });
    renderForm();

    expect(screen.queryByText(/participants$/)).not.toBeInTheDocument();
  });
});

// #1528 : jamais d'URL brute ni de message libre dans une propriété analytics.
describe("TcnScrapeForm — télémétrie sans URL ni message (#1528)", () => {
  const URL_SOUMISE = "https://www.klikego.com/resultats/x?token=secret";
  const appels = () => JSON.stringify(captureEvent.mock.calls);

  it("passe à `start` le slug du fournisseur, et n'envoie pas l'URL à la mesure", async () => {
    renderForm();
    await userEvent.type(champUrl(), URL_SOUMISE);
    await screen.findByText("Chronométreur reconnu : Klikego");
    await userEvent.click(screen.getByRole("button", { name: /Enregistrer les résultats/ }));

    expect(importMock.start).toHaveBeenCalledWith(expect.any(String), expect.any(Boolean), "klikego");
    expect(appels()).not.toMatch(/klikego\.com|secret/);
  });

  it("ne passe pas à `start` le fournisseur d'une adresse précédente", async () => {
    renderForm();
    await userEvent.type(champUrl(), URL_SOUMISE);
    await screen.findByText("Chronométreur reconnu : Klikego");
    // Nouvelle adresse validée avant que la détection (débouncée) ne réponde.
    fireEvent.change(champUrl(), { target: { value: "https://autre.test/ev" } });
    await userEvent.click(screen.getByRole("button", { name: /Enregistrer les résultats/ }));

    expect(importMock.start).toHaveBeenCalledWith("https://autre.test/ev", true, null);
  });

  it.each([
    ["lecture", { error: "Page illisible : https://x.test/ev?nom=Jean Dupont", errorStatus: null }],
    ["plafond", { error: "Trop de demandes", errorStatus: 429, retryAfter: 180 }],
    ["service", { error: "Failed to fetch", errorStatus: 0 }],
  ] as const)("results_import_failed porte la cause %s, pas le message", async (reason, echec) => {
    const { rerenderForm } = renderForm();
    await userEvent.type(champUrl(), URL_SOUMISE);
    await userEvent.click(screen.getByRole("button", { name: /Enregistrer les résultats/ }));
    importMock.set({ phase: "error", ...echec });
    rerenderForm();

    await waitFor(() => expect(captureEvent).toHaveBeenCalledWith("results_import_failed", { reason }));
    expect(appels()).not.toContain(echec.error);
  });
});

describe("TcnScrapeForm — après un import", () => {
  it("résultats indisponibles : saisie manuelle proposée, sans signaler le fournisseur (#1869)", async () => {
    const { rerenderForm } = renderForm();
    await userEvent.type(champUrl(), "https://www.klikego.com/a");
    await userEvent.click(screen.getByRole("button", { name: /Enregistrer les résultats/ }));
    importMock.set({ phase: "error", error: "Pas encore publiés", errorKind: "results_unavailable" });
    rerenderForm();

    expect(
      await screen.findByRole("button", { name: "Enregistrer votre participation" }),
    ).toBeInTheDocument();
    expect(apiClient.reportPendingProvider).not.toHaveBeenCalled();
  });

  it("un seul rafraîchissement, quelle que soit la saisie ensuite (#1901)", async () => {
    const { rerenderForm } = renderForm();
    await userEvent.type(champUrl(), "https://www.klikego.com/a");
    await userEvent.click(screen.getByRole("button", { name: /Enregistrer les résultats/ }));
    importMock.set({ phase: "done", imported: 3, courses: [] });
    rerenderForm();
    await userEvent.type(champUrl(), "bcd");

    expect(refreshMock).toHaveBeenCalledTimes(1);
  });

  it("un doublon n'a pas le statut d'une erreur et garde le lien (#1927)", () => {
    importMock.set({ phase: "done", skipped: 5, courses: [{ id: 42, name: "Triathlon", event_type: "triathlon-m" }] });
    renderForm();

    const bandeau = screen.getByText("Résultats déjà enregistrés").parentElement!.parentElement!.parentElement!;
    expect(bandeau.style.background).toBe("var(--tcn-success-bg)");
    expect(screen.getByRole("link", { name: /Voir les résultats/ })).toHaveAttribute("href", "/courses/42");
  });
});

describe("TcnScrapeForm — un import qui ne change rien (#2280)", () => {
  it("s'annonce déjà enregistré, sans « 0 participants en base »", () => {
    importMock.set({
      phase: "done",
      heatsEnumerated: 6,
      heatsImported: 2,
      heatsCached: 4,
      courses: [{ id: 42, name: "Triathlon", event_type: "triathlon-m" }],
    });
    renderForm();

    expect(screen.getByText("Résultats déjà enregistrés")).toBeInTheDocument();
    expect(screen.queryByText("Résultats enregistrés avec succès !")).not.toBeInTheDocument();
    expect(screen.queryByText(/participants? en base/)).not.toBeInTheDocument();
  });
});

describe("TcnScrapeForm — un lien qui n'enregistre rien (#2293)", () => {
  it("le dit, sans annoncer de succès", () => {
    importMock.set({ phase: "done" });
    renderForm();

    expect(screen.getByText("Aucun résultat à enregistrer")).toBeInTheDocument();
    expect(screen.getByText("Vérifiez que la page affiche un classement, ou saisissez votre résultat à la main.")).toBeInTheDocument();
    expect(screen.queryByText("Résultats enregistrés avec succès !")).not.toBeInTheDocument();
  });

  it("opens the manual entry it recommends (#2302)", async () => {
    importMock.set({ phase: "done" });
    renderForm();

    await userEvent.click(within(screen.getByTestId("issue-import")).getByRole("button", { name: "Saisir à la main" }));

    expect(screen.getByText("Saisie manuelle de votre participation")).toHaveFocus();
  });
});

describe("TcnScrapeForm — accès à la saisie manuelle", () => {
  it("l'offre au repos et donne le focus au titre du formulaire", async () => {
    renderForm();
    expect(screen.getByText(/Pas de page de résultats/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Saisir à la main" }));

    expect(screen.getByText("Saisie manuelle de votre participation")).toHaveFocus();
    expect(screen.queryByText(/Pas de page de résultats/)).not.toBeInTheDocument();
  });
});

describe("TcnScrapeForm — import ignoré ou en doublon", () => {
  const courses = [1, 2, 3].map((id) => ({ id, name: `Triathlon ${id}`, event_type: "triathlon-m" }));

  it.each([
    ["ignoré", [{ url: "x", course_name: "Triathlon", message: "Source secondaire." }]],
    ["en doublon", []],
  ])("un import %s ne dit pas ses épreuves « importées »", (_cas, passiveSources) => {
    importMock.set({ phase: "done", skipped: 5, courses, passiveSources });
    renderForm();

    expect(screen.getByText("3 épreuves")).toBeInTheDocument();
    expect(screen.queryByText(/épreuves importées/)).not.toBeInTheDocument();
  });

  it("plafonne les explications comme les séries perdues", () => {
    const passiveSources = Array.from({ length: 7 }, (_, i) => ({
      url: "x", course_name: `Triathlon ${i}`, message: `Explication ${i}.`,
    }));
    importMock.set({ phase: "done", skipped: 5, passiveSources });
    renderForm();

    expect(screen.getByText("Explication 4.")).toBeInTheDocument();
    expect(screen.queryByText("Explication 5.")).not.toBeInTheDocument();
    expect(screen.getByText("… et 2 autres explications.")).toBeInTheDocument();
  });
});

describe("TcnScrapeForm — épreuve trop grande pour le site (#2001)", () => {
  it.each([
    ["deferred", "Épreuve disponible plus tard", "results_import_deferred"],
    ["updating", "Épreuve déjà en ligne", "results_import_deferred"],
    ["deferral_failed", "Épreuve trop grande pour être importée maintenant", "results_import_failed"],
  ])("%s : dit pourquoi, sans proposer de réessayer ni de saisir", async (errorKind, titre, evenement) => {
    const { rerenderForm } = renderForm();
    await userEvent.type(champUrl(), "https://www.klikego.com/resultats/x{Enter}");
    importMock.set({ phase: "error", error: "Message du serveur.", errorKind });
    rerenderForm();

    expect(screen.getByText(titre)).toBeInTheDocument();
    expect(screen.getByText("Message du serveur.")).toBeInTheDocument();
    // Une épreuve déjà en ligne s'ouvre depuis la liste ; les autres n'y sont pas encore.
    expect(screen.queryByRole("link", { name: "Voir les résultats" })?.getAttribute("href")).toBe(
      errorKind === "updating" ? "/resultats" : undefined,
    );
    // Aucun refus ne passe en réessayant tout de suite.
    expect(screen.queryByRole("button", { name: "Réessayer" })).not.toBeInTheDocument();
    expect(captureEvent.mock.calls.map(([nom]) => nom).filter((nom) => nom.startsWith("results_import_"))).toEqual([evenement]);
    expect(screen.queryByText("Saisie manuelle de votre participation")).not.toBeInTheDocument();
    expect(apiClient.reportPendingProvider).not.toHaveBeenCalled();
  });
});

describe("TcnScrapeForm — l'issue d'import s'annonce et vient à l'écran (#2302)", () => {
  const course = { id: 42, name: "Triathlon", event_type: "triathlon-m" } as ImportedCourse;
  const issues: [string, Parameters<typeof importMock.set>[0]][] = [
    ["Résultats enregistrés avec succès !", { phase: "done", imported: 3, courses: [course] }],
    ["Résultats déjà enregistrés", { phase: "done", skipped: 3, courses: [course] }],
    ["Import partiel : 1 série sur 2 manque", { phase: "done", imported: 3, heatsEnumerated: 2, failures: [{ heat_slug: "s", reason: "timeout" }] as HeatFailure[] }],
    ["Aucun résultat enregistré", { phase: "done", passiveSources: [{ url: "u", course_name: "c", message: "Déjà suivie." }] }],
    ["Aucun résultat à enregistrer", { phase: "done" }],
    ["Impossible d'importer automatiquement", { phase: "error", error: "Page illisible." }],
  ];

  it.each(issues)("annonce « %s » une fois, avec le titre affiché, sans toast", async (titre, fin) => {
    const scrollIntoView = vi.fn();
    const original = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = scrollIntoView;
    try {
      const { rerenderForm } = renderForm();
      const region = annonceIssue();
      expect(region).toHaveTextContent("");
      await userEvent.type(champUrl(), "https://www.klikego.com/resultats/x");
      importMock.set({ running: true, phase: "saving", progress: 1, total: 3 });
      rerenderForm();
      expect(region).toBeEmptyDOMElement();
      expect(scrollIntoView).not.toHaveBeenCalled();
      const focus = document.activeElement;

      importMock.set({ running: false, ...fin });
      rerenderForm();

      expect(annonceIssue()).toBe(region);
      expect(region?.textContent).toBe(titre);
      expect(screen.getByText(titre)).toBeVisible();
      expect(scrollIntoView.mock.contexts).toContain(screen.getByTestId("issue-import"));
      expect(document.activeElement).toBe(focus);
      expect(toast.success).not.toHaveBeenCalled();
      expect(toast.error).not.toHaveBeenCalled();
      expect(toast.warning).not.toHaveBeenCalled();
    } finally {
      Element.prototype.scrollIntoView = original;
    }
  });
});
