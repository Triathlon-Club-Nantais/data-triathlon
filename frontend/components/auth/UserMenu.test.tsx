import { readFileSync } from "node:fs";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi } from "vitest";
import { ApiError } from "@/lib/api/client";
import { RETOUR_CONNEXION_KEY } from "@/lib/constants";
import type { SessionUser } from "@/lib/types";

const { push, getSession, logout, captureEvent, toastError } = vi.hoisted(() => ({
  toastError: vi.fn(),
  push: vi.fn(),
  getSession: vi.fn(),
  logout: vi.fn(),
  captureEvent: vi.fn(),
}));

vi.mock("sonner", () => ({ toast: { error: toastError } }));

vi.mock("@/lib/posthog", () => ({ captureEvent }));

vi.mock("next/navigation", () => ({
  usePathname: () => "/mon-espace",
  useRouter: () => ({ push, refresh: vi.fn() }),
}));

vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return { ...original, apiClient: { getSession, logout } };
});

import { UserMenu } from "./UserMenu";
// Loaded on demand by UserMenu: a cold import can outlast the 1 s of `findBy*` on a busy runner.
import "./UserMenuDropdown";

const SESSION: SessionUser = {
  id: 1,
  email: "contributeur@exemple.fr",
  display_name: "contributeur",
  created_at: "2026-08-01T14:54:28Z",
  permissions: [],
  roles: [],
  groups: [],
  can_administer: false,
  is_member: false,
  athlete: null,
  athlete_claim: null,
  member_request: null,
  can_supervise: false,
};

function afficher(session: SessionUser | null, props: { pleineLargeur?: boolean; onNavigate?: () => void } = {}) {
  push.mockClear();
  logout.mockClear();
  sessionStorage.clear();
  window.history.pushState({}, "", "/");
  logout.mockResolvedValue(undefined);
  if (session) getSession.mockResolvedValue(session);
  else getSession.mockRejectedValue(new ApiError(401, "anonyme"));

  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <UserMenu {...props} />
    </QueryClientProvider>,
  );
}

/** Ouvre le menu déroulant et rend son contenu. */
async function ouvrirLeMenu() {
  const declencheur = await screen.findByRole("button", { name: /Compte/ });
  await userEvent.click(declencheur);
  return { declencheur, menu: await screen.findByRole("menu") };
}

describe("UserMenu: unreadable session (#954)", () => {
  function afficherEnPanne() {
    push.mockClear();
    getSession.mockReset();
    getSession.mockRejectedValue(new ApiError(503, "indisponible"));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return render(
      <QueryClientProvider client={client}>
        <UserMenu />
      </QueryClientProvider>,
    );
  }

  it("does not offer « Se connecter » when /auth/me fails with a 503", async () => {
    afficherEnPanne();

    expect(await screen.findByText("Session indisponible")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Se connecter" })).not.toBeInTheDocument();
  });

  it("retries the session and shows the account once it answers", async () => {
    afficherEnPanne();
    getSession.mockResolvedValue(SESSION);

    await userEvent.click(await screen.findByRole("button", { name: "Réessayer" }));

    expect(await screen.findByRole("button", { name: /Compte/ })).toBeInTheDocument();
  });

  it("keeps focus on « Réessayer » while the new attempt runs", async () => {
    afficherEnPanne();
    const reessayer = await screen.findByRole("button", { name: "Réessayer" });
    getSession.mockReturnValue(new Promise(() => {}));

    await userEvent.click(reessayer);

    const enCours = await screen.findByRole("button", { name: "Nouvelle tentative…" });
    expect(enCours).toBe(reessayer);
    expect(enCours).not.toBeDisabled();
    expect(enCours).toHaveAttribute("aria-disabled", "true");
    expect(enCours).toHaveFocus();
    await userEvent.click(enCours);
    expect(getSession).toHaveBeenCalledTimes(2);
  });
});

describe("UserMenu: pending session (#954)", () => {
  it("shows a neutral busy placeholder instead of an empty slot", async () => {
    getSession.mockReset();
    getSession.mockReturnValue(new Promise(() => {}));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <UserMenu pleineLargeur />
      </QueryClientProvider>,
    );

    const attente = await screen.findByRole("status", { name: "Lecture de la session" });
    expect(attente).toHaveAttribute("aria-busy", "true");
    expect(screen.queryByRole("button", { name: "Se connecter" })).not.toBeInTheDocument();
  });
});

describe("UserMenu — anonyme (AC5)", () => {
  it("propose « Se connecter », inchangé", async () => {
    afficher(null);

    const bouton = await screen.findByRole("button", { name: "Se connecter" });
    expect(bouton.closest("a")).toBeNull();

    await userEvent.click(bouton);
    expect(push).toHaveBeenCalledWith("/login");
  });

  it("n'expose ni menu ni déconnexion", async () => {
    afficher(null);
    await screen.findByRole("button", { name: "Se connecter" });

    expect(screen.queryByRole("button", { name: /Compte/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Se déconnecter" })).not.toBeInTheDocument();
  });

  it("mémorise le chemin courant avant de router vers /login (#494)", async () => {
    // `usePathname` est mocké à "/mon-espace" en tête de fichier : c'est la
    // page depuis laquelle ce clic est censé partir dans ce test.
    afficher(null);

    await userEvent.click(await screen.findByRole("button", { name: "Se connecter" }));

    expect(sessionStorage.getItem(RETOUR_CONNEXION_KEY)).toBe("/mon-espace");
  });

  it("mémorise aussi la chaîne de requête, sans quoi un filtre d'URL se perd au retour (#494)", async () => {
    afficher(null);
    window.history.pushState({}, "", "/mon-espace?scope=club");

    await userEvent.click(await screen.findByRole("button", { name: "Se connecter" }));

    expect(sessionStorage.getItem(RETOUR_CONNEXION_KEY)).toBe("/mon-espace?scope=club");
  });
});

describe("UserMenu — connecté (AC1, AC2, AC3, AC4, AC6)", () => {
  it("ne pose qu'un seul élément d'authentification : le déclencheur (AC1)", async () => {
    afficher(SESSION);

    await screen.findByRole("button", { name: /Compte/ });
    // Ni l'adresse, ni la déconnexion ne s'étalent dans la barre : elles vivent
    // dans le menu, qui n'est pas encore ouvert.
    expect(screen.queryByText(SESSION.email)).not.toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: "Se déconnecter" })).not.toBeInTheDocument();
  });

  it("nomme le déclencheur avec l'adresse de connexion (AC6)", async () => {
    afficher(SESSION);
    expect(await screen.findByRole("button", { name: `Compte — ${SESSION.email}` })).toBeInTheDocument();
  });

  it("affiche l'adresse en clair dans le menu ouvert, sans survol (AC2)", async () => {
    afficher(SESSION);
    const { menu } = await ouvrirLeMenu();

    expect(menu).toHaveTextContent(SESSION.email);
  });

  it("ne porte plus d'entrée « Administration » dans le menu compte (revue PR #214)", async () => {
    // La catégorie Administration de la nav rend l'entrée redondante. Ce test
    // remplace l'ancien AC3 « mène à /admin par un vrai lien », qui gardait un
    // doublon retiré à la revue.
    afficher(SESSION);
    const { menu } = await ouvrirLeMenu();

    expect(menu.querySelector('[role="menuitem"][href="/admin"]')).toBeNull();
    expect(screen.queryByRole("menuitem", { name: "Administration" })).not.toBeInTheDocument();
  });

  it("déconnecte depuis le menu et revient à l'accueil (AC4)", async () => {
    afficher(SESSION);
    await ouvrirLeMenu();

    await userEvent.click(screen.getByRole("menuitem", { name: "Se déconnecter" }));

    await waitFor(() => expect(logout).toHaveBeenCalled());
    await waitFor(() => expect(push).toHaveBeenCalledWith("/"));
    // Le backend émet `user_logged_out` à la déconnexion réelle : l'émettre ici
    // aussi comptait chaque déconnexion deux fois (#1033).
    expect(captureEvent).not.toHaveBeenCalledWith("user_logged_out", expect.anything());
    expect(captureEvent).not.toHaveBeenCalledWith("user_logged_out");
  });

  it("donne à « Se déconnecter » une cible tactile de 44 px (#1332)", async () => {
    afficher(SESSION);
    await ouvrirLeMenu();

    expect(screen.getByRole("menuitem", { name: "Se déconnecter" })).toHaveClass("tcn-cible-tactile");
  });

  it("montre ses propres appartenances, sans exiger le moindre pouvoir (#197)", async () => {
    // `GET /auth/me` rend `groups` à tout connecté : chacun voit à quoi il
    // appartient sans `groups:read`, qui ne sert qu'à voir celles des autres.
    // Un groupe n'accorde rien — rien ici ne se lit comme un droit.
    afficher({
      ...SESSION,
      groups: [
        { id: 3, slug: "codir", name: "Codir", organisation_id: 1 },
        { id: 4, slug: "officiels", name: "Officiels", organisation_id: 1 },
      ],
    });
    const { menu } = await ouvrirLeMenu();

    expect(menu).toHaveTextContent(/membre de/i);
    expect(menu).toHaveTextContent("Codir");
    expect(menu).toHaveTextContent("Officiels");
  });

  it("ne dit rien de l'appartenance quand il n'y en a aucune", async () => {
    afficher(SESSION);
    const { menu } = await ouvrirLeMenu();

    expect(menu).not.toHaveTextContent(/membre de/i);
  });

  it("se ferme à la touche Échap (AC6)", async () => {
    afficher(SESSION);
    await ouvrirLeMenu();

    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("menu")).not.toBeInTheDocument());
  });
});

describe("UserMenu — tiroir mobile (AC7)", () => {
  it("déplie l'état connecté à plat, sans second déclencheur ni entrée Administration", async () => {
    afficher(SESSION, { pleineLargeur: true });

    expect(await screen.findByText(SESSION.email)).toBeInTheDocument();
    // Le lien « Administration » a été retiré du menu compte (revue PR #214),
    // au tiroir comme au dropdown desktop — la catégorie de la nav le porte.
    expect(screen.queryByRole("link", { name: "Administration" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Se déconnecter" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Compte/ })).not.toBeInTheDocument();
  });

  it("déconnecte depuis le tiroir", async () => {
    afficher(SESSION, { pleineLargeur: true });

    await userEvent.click(await screen.findByRole("button", { name: "Se déconnecter" }));

    await waitFor(() => expect(logout).toHaveBeenCalled());
    await waitFor(() => expect(push).toHaveBeenCalledWith("/"));
  });
});

describe("UserMenu — onNavigate ferme le tiroir au bon moment (#482, NAV-4)", () => {
  it("appelle onNavigate juste avant de router vers /login", async () => {
    const onNavigate = vi.fn();
    afficher(null, { onNavigate });

    await userEvent.click(await screen.findByRole("button", { name: "Se connecter" }));

    expect(onNavigate).toHaveBeenCalled();
    expect(push).toHaveBeenCalledWith("/login");
  });

  it("n'appelle pas onNavigate au clic de « Se déconnecter », seulement après le succès de la mutation", async () => {
    const onNavigate = vi.fn();
    afficher(SESSION, { pleineLargeur: true, onNavigate });
    let resoudre!: () => void;
    logout.mockReturnValue(new Promise<void>((resolve) => { resoudre = resolve; }));

    await userEvent.click(await screen.findByRole("button", { name: "Se déconnecter" }));

    // La mutation est en vol : `onNavigate` ne doit pas encore avoir été
    // appelé, sans quoi le tiroir se fermerait avant que l'état d'attente du
    // bouton n'ait eu le temps de s'afficher (#482, NAV-4).
    expect(onNavigate).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Se déconnecter" })).toBeDisabled();

    resoudre();
    await waitFor(() => expect(onNavigate).toHaveBeenCalled());
    expect(push).toHaveBeenCalledWith("/");
  });

  it("ne casse rien quand onNavigate est omis (usage historique du rail desktop)", async () => {
    afficher(SESSION);
    await ouvrirLeMenu();

    await userEvent.click(screen.getByRole("menuitem", { name: "Se déconnecter" }));

    await waitFor(() => expect(push).toHaveBeenCalledWith("/"));
  });

  it("says why signing out failed, and stays where it is", async () => {
    afficher(SESSION, { pleineLargeur: true });
    logout.mockRejectedValue(new Error("Erreur réseau : vérifiez votre connexion puis réessayez."));

    await userEvent.click(await screen.findByRole("button", { name: "Se déconnecter" }));

    await waitFor(() =>
      expect(toastError).toHaveBeenCalledWith(
        "Déconnexion impossible. Erreur réseau : vérifiez votre connexion puis réessayez.",
      ),
    );
    expect(push).not.toHaveBeenCalled();
  });
});

describe("UserMenu: link to Mon compte (#1663)", () => {
  it("links to /mon-compte from the desktop menu, with no deletion gesture", async () => {
    afficher(SESSION);
    await ouvrirLeMenu();

    expect(screen.getByRole("menuitem", { name: "Mon compte" })).toHaveAttribute("href", "/mon-compte");
    expect(screen.queryByRole("menuitem", { name: "Supprimer mon compte" })).not.toBeInTheDocument();
  });

  it("links to /mon-compte from the mobile drawer and closes it on click", async () => {
    const onNavigate = vi.fn();
    afficher(SESSION, { pleineLargeur: true, onNavigate });

    const lien = await screen.findByRole("link", { name: "Mon compte" });
    expect(lien).toHaveAttribute("href", "/mon-compte");
    expect(screen.queryByRole("button", { name: "Supprimer mon compte" })).not.toBeInTheDocument();
    const deconnexion = screen.getByRole("button", { name: "Se déconnecter" });
    expect(lien.compareDocumentPosition(deconnexion) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    await userEvent.click(lien);
    expect(onNavigate).toHaveBeenCalled();
  });
});

describe("UserMenu, premier chargement (#1603)", () => {
  it("ne tire le menu Base UI ni par UserMenu ni par select.tsx, chargés sur toutes les pages", () => {
    for (const fichier of ["components/auth/UserMenu.tsx", "components/ui/select.tsx"]) {
      expect(readFileSync(fichier, "utf8")).not.toMatch(/from "@\/components\/ui\/dropdown-menu"/);
    }
  });
});

describe("UserMenu: athlete record (#1325)", () => {
  const JEAN = { id: 12, prenom: "Jean", nom: "Dupont" };
  const claim = (status: "pending" | "rejected") => ({ id: 3, athlete: JEAN, status, created_at: "2026-10-17T10:00:00Z" });

  it("shows the linked record, with no detach gesture (moved to Mon compte)", async () => {
    afficher({ ...SESSION, athlete: JEAN });
    const { menu } = await ouvrirLeMenu();

    expect(menu).toHaveTextContent("Fiche : Jean Dupont");
    expect(screen.queryByRole("menuitem", { name: "Me détacher de ma fiche" })).not.toBeInTheDocument();
  });

  it("shows a pending claim, with no cancel gesture", async () => {
    afficher({ ...SESSION, athlete_claim: claim("pending") });
    const { menu } = await ouvrirLeMenu();

    expect(menu).toHaveTextContent("Demande en attente : Jean Dupont");
    expect(screen.queryByRole("menuitem", { name: "Annuler la demande" })).not.toBeInTheDocument();
  });

  it("says a claim was rejected", async () => {
    afficher({ ...SESSION, athlete_claim: claim("rejected") });
    const { menu } = await ouvrirLeMenu();

    expect(menu).toHaveTextContent("Demande refusée : Jean Dupont");
  });

  it("shows the record in the mobile drawer, without gestures", async () => {
    afficher({ ...SESSION, athlete: JEAN }, { pleineLargeur: true });

    expect(await screen.findByText("Fiche : Jean Dupont")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Me détacher de ma fiche" })).not.toBeInTheDocument();
  });
});

describe("UserMenu: missing athlete record (#2298)", () => {
  it.each([false, true])("opens the record search from Mon espace with the account name (drawer: %s, #2304)", async (pleineLargeur) => {
    const demandes: unknown[] = [];
    const ecouter = (event: Event) => demandes.push((event as CustomEvent).detail);
    window.addEventListener("tcn-athlete-open-picker", ecouter);
    const onNavigate = vi.fn();
    try {
      afficher({ ...SESSION, is_member: true, display_name: " Lucas  Martin " }, { pleineLargeur, onNavigate });
      if (pleineLargeur) await userEvent.click(await screen.findByRole("link", { name: "Trouver ma fiche" }));
      else {
        await ouvrirLeMenu();
        await userEvent.click(screen.getByRole("menuitem", { name: "Trouver ma fiche" }));
        await waitFor(() => expect(screen.queryByRole("menu")).not.toBeInTheDocument());
      }
      expect(demandes).toEqual(["Lucas Martin"]);
      if (pleineLargeur) expect(onNavigate).toHaveBeenCalled();
    } finally {
      window.removeEventListener("tcn-athlete-open-picker", ecouter);
    }
  });

  const MEMBRE: SessionUser = { ...SESSION, is_member: true };
  const JEAN = { id: 12, prenom: "Jean", nom: "Dupont" };
  const claim = (status: "pending" | "rejected") => ({ id: 3, athlete: JEAN, status, created_at: "2026-10-17T10:00:00Z" });
  const LIEN = { name: "Trouver ma fiche" };

  it("tells a member without record or claim, with a keyboard link that closes the menu", async () => {
    afficher(MEMBRE);
    const { menu } = await ouvrirLeMenu();

    expect(menu).toHaveTextContent("Aucune fiche rattachée");
    const lien = screen.getByRole("menuitem", LIEN);
    expect(lien).toHaveAttribute("href", "/mon-espace");
    expect(lien).toHaveClass("tcn-cible-tactile");

    lien.focus();
    await userEvent.keyboard("{Enter}");
    await waitFor(() => expect(screen.queryByRole("menu")).not.toBeInTheDocument());
  });

  it("follows a rejected claim with the same link", async () => {
    afficher({ ...MEMBRE, athlete_claim: claim("rejected") });
    const { menu } = await ouvrirLeMenu();

    expect(menu).toHaveTextContent("Demande refusée : Jean Dupont");
    expect(menu).not.toHaveTextContent("Aucune fiche rattachée");
    expect(screen.getByRole("menuitem", LIEN)).toBeInTheDocument();
  });

  it.each([
    ["a linked record", { ...MEMBRE, athlete: JEAN }],
    ["a pending claim", { ...MEMBRE, athlete_claim: claim("pending") }],
    ["a non-member", SESSION],
    ["an administrator who is not a member", { ...SESSION, can_administer: true }],
    ["a non-member with a rejected claim", { ...SESSION, athlete_claim: claim("rejected") }],
  ])("adds nothing for %s", async (_cas, session) => {
    afficher(session);
    const { menu } = await ouvrirLeMenu();

    expect(menu).not.toHaveTextContent("Aucune fiche rattachée");
    expect(screen.queryByRole("menuitem", LIEN)).not.toBeInTheDocument();
  });

  it("offers the link in the mobile drawer and closes it on click", async () => {
    const onNavigate = vi.fn();
    afficher(MEMBRE, { pleineLargeur: true, onNavigate });

    const lien = await screen.findByRole("link", LIEN);
    expect(lien).toHaveAttribute("href", "/mon-espace");
    expect(lien).toHaveClass("tcn-cible-tactile");
    expect(screen.getByText("Aucune fiche rattachée")).toBeInTheDocument();
    await userEvent.click(lien);
    expect(onNavigate).toHaveBeenCalled();
  });
});
