import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { writeAthlete } from "@/components/layout/AthletePicker";
import type { SessionUser } from "@/lib/types";
import { AthleteHeaderActions } from "./AthleteHeaderActions";

const { getSession, requestAthleteClaim } = vi.hoisted(() => ({
  getSession: vi.fn(),
  requestAthleteClaim: vi.fn(),
}));
vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return { ...original, apiClient: { ...original.apiClient, getSession, requestAthleteClaim } };
});

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

const ATHLETE = { id: 12, prenom: "Jean", nom: "Dupont", club: "Triathlon Club Nantais" };

const BENEFICE = /retrouver ses résultats en un geste/i;

function session(permissions: string[]): SessionUser {
  return {
    id: 1,
    email: "admin@exemple.fr",
    display_name: "admin",
    created_at: "2026-01-01T00:00:00Z",
    permissions,
    roles: [],
    is_member: false,
  } as unknown as SessionUser;
}

function afficher() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <AthleteHeaderActions athlete={ATHLETE} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  const stock = new Map<string, string>();
  Object.defineProperty(window, "localStorage", {
    configurable: true,
    value: {
      getItem: (cle: string) => stock.get(cle) ?? null,
      setItem: (cle: string, valeur: string) => void stock.set(cle, valeur),
      removeItem: (cle: string) => void stock.delete(cle),
      clear: () => stock.clear(),
    },
  });
  document.cookie = "tcn_logged_in=1; path=/";
});

// #753 — audit UI/UX : la hiérarchie devient conditionnelle au pouvoir du
// visiteur. Sans `athletes:write`, rien ne change par rapport à avant.
describe("AthleteHeaderActions — sans athletes:write", () => {
  it("garde la sélection primaire, seule commande rendue", async () => {
    getSession.mockResolvedValue(session([]));
    afficher();

    const bouton = await screen.findByRole("button", { name: /choisir cet athlète/i });
    expect(bouton).toHaveClass("tcn-btn--primary");
    expect(screen.queryByRole("button", { name: /corriger la fiche/i })).not.toBeInTheDocument();
  });
});

describe("AthleteHeaderActions — avec athletes:write", () => {
  // #1582 : le panneau se charge à la demande ; la sélection ne doit pas
  // redescendre en secondaire avant que « Corriger la fiche » soit là. Premier
  // test du bloc : une fois le module en cache, l'état transitoire n'existe plus.
  it("bascule la hiérarchie d'un seul rendu, panneau chargé", async () => {
    getSession.mockResolvedValue(session(["athletes:write"]));
    const intermediaire = vi.fn();
    const observer = new MutationObserver(() => {
      const selection = screen.queryByRole("button", { name: /choisir cet athlète/i });
      if (
        selection?.classList.contains("tcn-btn--secondary") &&
        !screen.queryByRole("button", { name: /corriger la fiche/i })
      )
        intermediaire();
    });
    observer.observe(document.body, { subtree: true, childList: true, attributes: true });
    afficher();

    await screen.findByRole("button", { name: /corriger la fiche/i }, { timeout: 3000 });
    observer.disconnect();
    expect(intermediaire).not.toHaveBeenCalled();
  });

  it("place « Corriger la fiche » en tête, en primaire", async () => {
    getSession.mockResolvedValue(session(["athletes:write"]));
    afficher();

    await screen.findByRole("button", { name: /corriger la fiche/i }, { timeout: 3000 });
    const boutons = screen.getAllByRole("button");
    expect(boutons[0]).toHaveAccessibleName(/corriger la fiche/i);
    expect(boutons[0]).toHaveClass("tcn-btn--primary");
  });

  it("relègue la sélection en secondaire", async () => {
    getSession.mockResolvedValue(session(["athletes:write"]));
    afficher();

    await screen.findByRole("button", { name: /corriger la fiche/i }, { timeout: 3000 });
    const selection = screen.getByRole("button", { name: /choisir cet athlète/i });
    expect(selection).toHaveClass("tcn-btn--secondary");
  });

  it("relègue aussi « C'est moi » en secondaire pour un adhérent sans fiche", async () => {
    getSession.mockResolvedValue({ ...session(["athletes:write"]), is_member: true });
    afficher();

    await screen.findByRole("button", { name: /corriger la fiche/i }, { timeout: 3000 });
    expect(screen.getByRole("button", { name: /c'est moi/i })).toHaveClass("tcn-btn--secondary");
  });

  it("garde le bénéfice de la sélection affiché malgré la relégation", async () => {
    getSession.mockResolvedValue(session(["athletes:write"]));
    afficher();

    await screen.findByRole("button", { name: /corriger la fiche/i }, { timeout: 3000 });
    expect(screen.getByText(BENEFICE)).toBeInTheDocument();
  });
});

describe("AthleteHeaderActions, rattachement de la fiche (#1325)", () => {
  const JEAN = { id: 12, prenom: "Jean", nom: "Dupont" };
  const AUTRE = { id: 99, prenom: "Marie", nom: "Gaudin" };

  function avec(extra: Partial<SessionUser>): SessionUser {
    return { ...session([]), is_member: true, athlete: null, athlete_claim: null, ...extra };
  }

  it("propose « C'est moi » à un connecté sans rattachement, et envoie la demande", async () => {
    getSession.mockResolvedValue(avec({}));
    requestAthleteClaim.mockResolvedValue({});
    afficher();

    await screen.findByRole("button", { name: /c'est moi/i });
    expect(screen.queryByRole("link", { name: /me comparer/i })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /c'est moi/i }));

    expect(requestAthleteClaim).toHaveBeenCalledWith(12);
    expect(screen.getByText(/le club valide/i)).toBeInTheDocument();
  });

  it.each([false, true])("n'offre que « C'est moi », en primaire, à un adhérent sans fiche (fiche déjà retenue : %s)", async (retenue) => {
    if (retenue) writeAthlete(ATHLETE);
    getSession.mockResolvedValue(avec({}));
    afficher();

    expect(await screen.findByRole("button", { name: /c'est moi/i })).toHaveClass("tcn-btn--primary");
    expect(screen.queryByText("C'est vous")).toBeNull();
    expect(screen.queryByRole("button", { name: /^choisir cet athlète/i })).toBeNull();
    expect(screen.queryByRole("button", { name: /ne plus choisir/i }) !== null).toBe(retenue);
  });

  it.each([
    ["en cours", () => new Promise<SessionUser>(() => {})],
    ["en échec", () => Promise.reject(new Error("panne"))],
  ])("n'offre ni choix ni retrait tant que la session n'est pas lue (lecture %s)", async (_cas, lecture) => {
    writeAthlete(ATHLETE);
    getSession.mockImplementation(lecture);
    afficher();

    await waitFor(() => expect(getSession).toHaveBeenCalled());
    await act(async () => {});
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByText("C'est vous")).toBeNull();
  });

  it("rend le choix à un anonyme sans cookie de session, sans appeler le serveur", async () => {
    document.cookie = "tcn_logged_in=; path=/; max-age=0";
    afficher();

    expect(await screen.findByRole("button", { name: /choisir cet athlète/i })).toBeInTheDocument();
    expect(getSession).not.toHaveBeenCalled();
  });

  it.each([
    ["à demander", null],
    ["en attente", { id: 1, athlete: JEAN, status: "pending" as const, created_at: "" }],
  ])("laisse un adhérent sans fiche annuler un choix local (%s)", async (_cas, athlete_claim) => {
    writeAthlete(ATHLETE);
    getSession.mockResolvedValue(avec({ athlete_claim }));
    afficher();

    const retrait = await screen.findByRole("button", { name: /ne plus choisir cet athlète/i });
    expect(retrait).toHaveClass("tcn-btn--secondary");
    expect(screen.queryByText("C'est vous")).toBeNull();
    await userEvent.click(retrait);
    expect(screen.queryByRole("button", { name: /ne plus choisir/i })).toBeNull();
  });

  it("annonce la demande envoyée et donne le focus au texte « en attente »", async () => {
    getSession.mockResolvedValueOnce(avec({}));
    getSession.mockResolvedValue(avec({ athlete_claim: { id: 1, athlete: JEAN, status: "pending", created_at: "" } }));
    requestAthleteClaim.mockResolvedValue({});
    afficher();

    const bouton = await screen.findByRole("button", { name: /c'est moi/i });
    const annonce = screen.getByRole("status");
    expect(annonce).toHaveTextContent("");
    await userEvent.click(bouton);

    await waitFor(() => expect(screen.getByText(/demande de rattachement en attente/i)).toHaveFocus());
    expect(screen.getByRole("status")).toBe(annonce);
    expect(annonce).toHaveTextContent("Demande de rattachement envoyée.");
  });

  it("garde la sélection locale d'un anonyme", async () => {
    writeAthlete(ATHLETE);
    getSession.mockResolvedValue(null);
    afficher();

    expect(await screen.findByText("C'est vous")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /ne plus choisir cet athlète/i })).toBeInTheDocument();
  });

  it("ne propose pas « C'est moi » à un non-adhérent, mais le chemin vers l'adhésion", async () => {
    getSession.mockResolvedValue(avec({ is_member: false }));
    afficher();

    const lien = await screen.findByRole("link", { name: "Rejoindre le club pour rattacher votre fiche" });
    expect(lien).toHaveAttribute("href", "/mon-compte#demande-adhesion");
    expect(screen.queryByRole("button", { name: /c'est moi/i })).not.toBeInTheDocument();
  });

  it("dit que la demande d'adhésion est en attente plutôt que de la reproposer", async () => {
    getSession.mockResolvedValue(avec({ is_member: false, member_request: { status: "pending" } as never }));
    afficher();

    const lien = await screen.findByRole("link", { name: "Voir ma demande d'adhésion (en attente)" });
    expect(lien).toHaveAttribute("href", "/mon-compte#demande-adhesion");
    expect(screen.queryByRole("link", { name: /Rejoindre le club/ })).toBeNull();
  });

  it("dit qu'une demande sur cette fiche est en attente, sans la reproposer", async () => {
    getSession.mockResolvedValue(
      avec({ athlete_claim: { id: 1, athlete: JEAN, status: "pending", created_at: "2026-10-17T10:00:00Z" } }),
    );
    afficher();

    expect(await screen.findByText(/demande de rattachement en attente/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /choisir cet athlète/i })).toBeNull();
    expect(screen.queryByRole("button", { name: /c'est moi/i })).not.toBeInTheDocument();
  });

  it("marque la fiche du compte rattaché, sans rien à choisir ni à demander", async () => {
    getSession.mockResolvedValue(avec({ athlete: JEAN }));
    afficher();

    expect(await screen.findByText(/votre fiche/i)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /me comparer/i })).not.toBeInTheDocument();
    const gerer = screen.getByRole("link", { name: "Gérer ma fiche" });
    expect(gerer).toHaveAttribute("href", "/mon-compte");
    expect(gerer).toHaveClass("min-h-11");
    expect(screen.queryByRole("button", { name: /choisir cet athlète/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /c'est moi/i })).not.toBeInTheDocument();
  });

  it("ne propose ni de choisir ni de demander une autre fiche à un compte rattaché", async () => {
    getSession.mockResolvedValue(avec({ athlete: AUTRE }));
    afficher();

    await screen.findByText((_, el) => el?.tagName === "P" && el.textContent === "Fiche de votre compte : Marie Gaudin");
    expect(screen.getByRole("link", { name: "Marie Gaudin" })).toHaveAttribute("href", "/athletes/99");
    // #1675 : sa propre fiche s'ouvre avec ce coéquipier déjà choisi (`?comparer=`, #1701).
    const comparer = screen.getByRole("link", { name: "Me comparer à Jean Dupont" });
    expect(comparer).toHaveAttribute("href", "/athletes/99?comparer=12");
    expect(comparer).toHaveTextContent("Me comparer →");
    expect(screen.queryByRole("button", { name: /choisir cet athlète/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /c'est moi/i })).not.toBeInTheDocument();
  });

  it("ne propose rien à un anonyme", async () => {
    getSession.mockResolvedValue(null);
    afficher();

    await screen.findByRole("button", { name: /choisir cet athlète/i });
    expect(screen.queryByRole("button", { name: /c'est moi/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /me comparer/i })).not.toBeInTheDocument();
  });
});
