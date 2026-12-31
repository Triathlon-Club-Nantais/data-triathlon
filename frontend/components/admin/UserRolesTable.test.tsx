import { QueryClient, QueryClientProvider, onlineManager } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi, beforeEach, onTestFinished } from "vitest";
import { toast } from "sonner";
import { ApiError } from "@/lib/api/client";
import { DangerConfirmProvider } from "./DangerConfirm";
import type { AdminUser, Role, SessionUser } from "@/lib/types";

// Sans cette doublure, « le message du serveur est réaffiché » n'était vérifié
// par rien : le badge que le test regardait vient du cache react-query, que rien
// n'invalide sur un échec — le test passait aussi avec tout le `catch` supprimé.
vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

const {
  listAdminUsers,
  listRoles,
  grantRole,
  revokeRole,
  getSession,
} = vi.hoisted(() => ({
  listAdminUsers: vi.fn(),
  listRoles: vi.fn(),
  grantRole: vi.fn(),
  revokeRole: vi.fn(),
  getSession: vi.fn(),
}));

vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return {
    ...original,
    apiClient: {
      listAdminUsers,
      listRoles,
      grantRole,
      revokeRole,
      getSession,
    },
  };
});

import { UserRolesTable } from "./UserRolesTable";
import { confirmerDansLeDialog } from "./__tests__/dangerConfirm";
import { rendreAvecRelanceSuspendue } from "@/test/requete-suspendue";

const ADMINISTRATEUR: Role = {
  id: 1,
  organisation_id: 1,
  slug: "admin",
  name: "Administrateur",
  description: "Peut tout faire.",
  is_system: true,
  is_superuser: true,
  permissions: ["roles:assign"],
  stale_permissions: [],
  holders: 1,
};

const BENEVOLE: Role = {
  id: 2,
  organisation_id: 1,
  slug: "benevole",
  name: "Bénévole",
  description: "",
  is_system: false,
  is_superuser: false,
  permissions: [],
  stale_permissions: [],
  holders: 0,
};

/** Un rôle qui porte un pouvoir que la session courante n'a pas. */
const TRESORIER: Role = {
  id: 3,
  organisation_id: 1,
  slug: "tresorier",
  name: "Trésorier",
  description: "",
  is_system: false,
  is_superuser: false,
  permissions: ["roles:write"],
  stale_permissions: [],
  holders: 0,
};

/** La session qui pilote l'écran : elle porte de quoi le voir et attribuer. */
const MOI: SessionUser = {
  id: 1,
  email: "moi@exemple.fr",
  display_name: "Moi",
  created_at: "2026-01-01T00:00:00Z",
  permissions: ["users:read", "roles:read", "roles:assign"],
  roles: [],
  groups: [],
  can_administer: true,
  is_member: false,
  athlete: null,
  athlete_claim: null,
  member_request: null,
  can_supervise: false,
};

/**
 * La même session privée du seul pouvoir d'écriture de l'écran : elle voit les
 * utilisateurs et l'inventaire des rôles, elle n'en distribue aucun.
 */
const MOI_EN_LECTURE: SessionUser = {
  ...MOI,
  permissions: ["users:read", "roles:read"],
};

const CAMILLE: AdminUser = {
  id: 7,
  email: "camille@exemple.fr",
  display_name: "Camille Durand",
  is_active: true,
  is_system_account: false,
  roles: [ADMINISTRATEUR],
  created_at: "2026-08-01T14:54:28Z",
};

const DOMINIQUE: AdminUser = {
  id: 8,
  email: "dominique@exemple.fr",
  display_name: "Dominique Martin",
  is_active: false,
  is_system_account: false,
  roles: [],
  created_at: "2026-08-02T09:00:00Z",
};

function afficher() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <DangerConfirmProvider>
        <UserRolesTable />
      </DangerConfirmProvider>
    </QueryClientProvider>,
  );
}

describe("UserRolesTable", () => {
  it("ne prend pas une requête suspendue hors ligne pour une liste vide (#1294)", async () => {
    // `retry: false` : sans relance, seule la perte du réseau suspend la liste.
    onlineManager.setOnline(false);
    // Enregistré avant le `client.clear()` du helper, donc exécuté après lui.
    onTestFinished(() => onlineManager.setOnline(true));
    listAdminUsers.mockResolvedValue([]);

    await rendreAvecRelanceSuspendue(
      <DangerConfirmProvider>
        <UserRolesTable />
      </DangerConfirmProvider>,
      ["admin-users"],
    );

    expect(screen.queryByText(/aucun utilisateur/i)).not.toBeInTheDocument();
  });

  beforeEach(() => {
    listAdminUsers.mockReset();
    listRoles.mockReset();
    grantRole.mockReset();
    revokeRole.mockReset();
    getSession.mockReset();
    listRoles.mockResolvedValue([ADMINISTRATEUR, BENEVOLE]);
    getSession.mockResolvedValue(MOI);
  });

  it("affiche les utilisateurs et les rôles qu'ils portent", async () => {
    listAdminUsers.mockResolvedValue([CAMILLE]);

    afficher();

    expect(await screen.findByText(CAMILLE.email)).toBeInTheDocument();
    expect(screen.getByText(/camille durand/i)).toBeInTheDocument();
    expect(screen.getByText(ADMINISTRATEUR.name)).toBeInTheDocument();
  });

  it("signale le compte système des bénévoles sans lui proposer de rôle (#1112)", async () => {
    const systeme: AdminUser = {
      ...DOMINIQUE,
      id: 9,
      email: "benevoles@systeme.interne",
      display_name: "Bénévoles (accès partagé)",
      is_active: true,
      is_system_account: true,
    };
    listAdminUsers.mockResolvedValue([CAMILLE, systeme]);

    afficher();

    await screen.findByText(systeme.email);
    expect(screen.getByText("Compte système")).toBeInTheDocument();
    expect(
      screen.queryByRole("combobox", { name: `Attribuer un rôle à ${systeme.display_name}` }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("combobox", { name: `Attribuer un rôle à ${CAMILLE.display_name}` }),
    ).toBeInTheDocument();
  });

  it("distingue un compte désactivé", async () => {
    // Un compte désactivé est l'effet d'un retrait de la liste d'autorisation
    // (#170) : il reste en base, ses rôles restent visibles, mais il ne peut
    // plus ouvrir de session — l'écran mentirait en le montrant comme les
    // autres.
    listAdminUsers.mockResolvedValue([CAMILLE, DOMINIQUE]);

    afficher();

    await screen.findByText(DOMINIQUE.email);
    expect(screen.getByText(/désactivé/i)).toBeInTheDocument();
  });

  it("dit « aucun utilisateur » sur une liste vide", async () => {
    listAdminUsers.mockResolvedValue([]);

    afficher();

    expect(await screen.findByText(/aucun utilisateur/i)).toBeInTheDocument();
    expect(
      screen.getByText("Un compte naît de la première connexion réussie d'une adresse vérifiée."),
    ).toBeInTheDocument();
  });

  it("dit « accès refusé » sur un 403, et non « aucun utilisateur »", async () => {
    listAdminUsers.mockRejectedValue(new ApiError(403, "Refusé"));

    afficher();

    expect(await screen.findByText(/accès refusé/i)).toBeInTheDocument();
    expect(screen.queryByText(/aucun utilisateur/i)).not.toBeInTheDocument();
  });

  it("distingue la session expirée du refus de droit", async () => {
    listAdminUsers.mockRejectedValue(new ApiError(401, "Non connecté"));

    afficher();

    expect(await screen.findByText(/session expirée/i)).toBeInTheDocument();
    expect(screen.queryByText(/accès refusé/i)).not.toBeInTheDocument();
  });

  it("attribue un rôle que l'utilisateur ne porte pas encore", async () => {
    listAdminUsers.mockResolvedValue([DOMINIQUE]);
    grantRole.mockResolvedValue({ ...DOMINIQUE, roles: [BENEVOLE] });

    afficher();
    await screen.findByText(DOMINIQUE.email);
    await userEvent.selectOptions(
      await screen.findByLabelText(/attribuer un rôle à dominique martin/i),
      String(BENEVOLE.id),
    );
    expect(grantRole).not.toHaveBeenCalled();
    await userEvent.click(
      screen.getByRole("button", { name: "Attribuer le rôle choisi à Dominique Martin" }),
    );

    await waitFor(() =>
      expect(grantRole).toHaveBeenCalledWith(DOMINIQUE.id, BENEVOLE.id),
    );
  });

  it("ne propose pas un rôle déjà porté", async () => {
    listAdminUsers.mockResolvedValue([CAMILLE]);

    afficher();
    const selecteur = await screen.findByLabelText(
      /attribuer un rôle à camille durand/i,
    );

    expect(
      screen.queryByRole("option", { name: ADMINISTRATEUR.name }),
    ).not.toBeInTheDocument();
    expect(
      within(selecteur).getByRole("option", { name: BENEVOLE.name }),
    ).toBeInTheDocument();
  });

  it("propose sans le rendre choisissable un rôle qu'on ne pourrait pas accorder", async () => {
    // Non-amplification (FR-011) : nul n'accorde un pouvoir qu'il ne porte pas.
    // Le service la tient — l'écran ne doit pas laisser croire l'inverse en
    // proposant un rôle qui rendrait 403. Il le montre plutôt que de le cacher,
    // pour que « pourquoi ce rôle manque-t-il ? » ne se pose pas.
    listRoles.mockResolvedValue([BENEVOLE, TRESORIER]);
    listAdminUsers.mockResolvedValue([DOMINIQUE]);

    afficher();
    const selecteur = await screen.findByLabelText(
      /attribuer un rôle à dominique martin/i,
    );

    expect(
      within(selecteur).getByRole("option", { name: /trésorier/i }),
    ).toBeDisabled();
    expect(
      within(selecteur).getByRole("option", { name: BENEVOLE.name }),
    ).toBeEnabled();
  });

  it("ne laisse pas distribuer le rôle administrateur à qui ne l'est pas", async () => {
    // Le rôle `admin` semé ne porte **aucun** code : il atteint tout par
    // `is_superuser`. La comparaison de codes le laisse donc passer, et c'est
    // le service qui refuse en 403 (FR-010). Sans cette ligne, l'écran
    // proposerait le rôle le plus lourd de l'application comme un autre.
    listAdminUsers.mockResolvedValue([DOMINIQUE]);

    afficher();
    const selecteur = await screen.findByLabelText(
      /attribuer un rôle à dominique martin/i,
    );

    expect(
      within(selecteur).getByRole("option", { name: ADMINISTRATEUR.name }),
    ).toBeDisabled();
  });

  it("le laisse distribuer à un superutilisateur", async () => {
    // Reconnu par recoupement : la session nomme les rôles qu'elle porte,
    // l'inventaire dit lesquels sont superutilisateurs. Les deux listes sont
    // déjà chargées par l'écran.
    getSession.mockResolvedValue({ ...MOI, roles: [ADMINISTRATEUR] });
    listAdminUsers.mockResolvedValue([DOMINIQUE]);

    afficher();
    const selecteur = await screen.findByLabelText(
      /attribuer un rôle à dominique martin/i,
    );

    expect(
      within(selecteur).getByRole("option", { name: ADMINISTRATEUR.name }),
    ).toBeEnabled();
  });

  it("n'offre ni attribution ni retrait sans roles:assign", async () => {
    // `users:read` ouvre la liste, `roles:assign` seul autorise les deux
    // écritures (`POST` et `DELETE /admin/users/{id}/roles`). Offerts sans ce
    // pouvoir, le sélecteur et la croix rendent 403 à chaque geste, et rien à
    // l'écran ne distingue « je m'y prends mal » de « je n'ai pas le droit ».
    getSession.mockResolvedValue(MOI_EN_LECTURE);
    listAdminUsers.mockResolvedValue([CAMILLE]);

    afficher();
    await screen.findByText(CAMILLE.email);

    expect(
      screen.queryByLabelText(/attribuer un rôle à camille durand/i),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /retirer le rôle administrateur/i }),
    ).not.toBeInTheDocument();
  });

  it("dit qu'il est en consultation plutôt que de rester muet", async () => {
    // Sans la phrase, l'écran privé de ses deux contrôles ressemble à un écran
    // cassé — c'est la phrase que `RolePermissionsEditor` sait déjà dire.
    getSession.mockResolvedValue(MOI_EN_LECTURE);
    listAdminUsers.mockResolvedValue([CAMILLE]);

    afficher();

    expect(await screen.findByText(/en consultation/i)).toBeInTheDocument();
  });

  it("porteur de roles:assign, garde ses deux contrôles et se taît", async () => {
    listAdminUsers.mockResolvedValue([CAMILLE]);

    afficher();

    expect(
      await screen.findByLabelText(/attribuer un rôle à camille durand/i),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /retirer le rôle administrateur/i }),
    ).toBeInTheDocument();
    expect(screen.queryByText(/en consultation/i)).not.toBeInTheDocument();
  });

  it("ne retire pas le rôle au premier clic", async () => {
    listAdminUsers.mockResolvedValue([CAMILLE]);

    afficher();
    await userEvent.click(
      await screen.findByRole("button", { name: /retirer le rôle administrateur de/i }),
    );
    expect(
      screen.getByText(/Retirer le rôle « Administrateur » à « Camille Durand » \?/),
    ).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Renoncer" }));

    expect(revokeRole).not.toHaveBeenCalled();
  });

  it("retire le rôle une fois la confirmation donnée", async () => {
    listAdminUsers.mockResolvedValue([CAMILLE]);
    revokeRole.mockResolvedValue(null);

    afficher();
    await userEvent.click(
      await screen.findByRole("button", { name: /retirer le rôle administrateur de/i }),
    );
    await confirmerDansLeDialog("Retirer le rôle");

    await waitFor(() =>
      expect(revokeRole).toHaveBeenCalledWith(CAMILLE.id, ADMINISTRATEUR.id),
    );
  });

  it("avertit quand le rôle retiré est le sien", async () => {
    getSession.mockResolvedValue({ ...MOI, id: CAMILLE.id });
    listAdminUsers.mockResolvedValue([CAMILLE]);

    afficher();
    await userEvent.click(
      await screen.findByRole("button", { name: /retirer le rôle administrateur de/i }),
    );

    expect(screen.getByText(/Ce rôle est le vôtre/)).toBeTruthy();
  });

  it("n'avertit pas quand le rôle retiré est celui d'un autre", async () => {
    // La session (MOI, id 1) ne porte pas l'id de la ligne visée (CAMILLE, id 7).
    listAdminUsers.mockResolvedValue([CAMILLE]);

    afficher();
    await userEvent.click(
      await screen.findByRole("button", { name: /retirer le rôle administrateur de/i }),
    );

    expect(screen.queryByText(/Ce rôle est le vôtre/)).toBeNull();
  });

  it("porte la croix de retrait de rôle à la taille tactile minimale (24 px, #479)", async () => {
    // WCAG 2.2 2.5.8 : 24 px CSS minimum. `size-4` (16 px) était sous le
    // plancher ; `icon-xs` (24 px) est déjà le plus petit format que
    // `ui/button` propose.
    listAdminUsers.mockResolvedValue([CAMILLE]);

    afficher();
    const croix = await screen.findByRole("button", {
      name: /retirer le rôle administrateur/i,
    });

    expect(croix.className).toMatch(/(^|\s)size-6(\s|$)/);
    // Le badge qui l'entoure grandit avec elle : sans quoi `overflow-hidden`
    // (badge, `h-5` par défaut) la retaillerait à sa taille d'origine.
    expect(croix.parentElement?.className).toMatch(/(^|\s)min-h-7(\s|$)/);
  });

  it("affiche le refus du dernier administrateur tel que rendu par l'API", async () => {
    // 409 : l'appelant est bien administrateur et sa requête bien formée, c'est
    // le résultat qui est interdit. Le message vient du serveur — le front le
    // rend verbatim et laisse la liste inchangée.
    listAdminUsers.mockResolvedValue([CAMILLE]);
    revokeRole.mockRejectedValue(
      new ApiError(409, "Cette organisation perdrait son dernier administrateur."),
    );

    afficher();
    await screen.findByText(CAMILLE.email);
    await userEvent.click(
      screen.getByRole("button", { name: /retirer le rôle administrateur de/i }),
    );
    await confirmerDansLeDialog("Retirer le rôle");

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        "Cette organisation perdrait son dernier administrateur.",
      ),
    );
    expect(screen.getByText(ADMINISTRATEUR.name)).toBeInTheDocument();
  });

  it("finds an account in place by name, accents ignored, or by address", async () => {
    listAdminUsers.mockResolvedValue([
      { ...CAMILLE, display_name: "Zoé Durand" },
      { ...DOMINIQUE, display_name: "" },
    ]);
    afficher();
    const search = await screen.findByLabelText("Rechercher un utilisateur");
    expect(screen.getByRole("status")).toHaveTextContent("2 utilisateurs");

    await userEvent.type(search, "zoe");
    expect(screen.getByText("Zoé Durand")).toBeInTheDocument();
    expect(screen.queryByText("dominique@exemple.fr")).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("1 utilisateur sur 2");

    await userEvent.clear(search);
    await userEvent.type(search, "DOMINIQUE@");
    expect(screen.getByText("dominique@exemple.fr")).toBeInTheDocument();
    expect(screen.queryByText("Zoé Durand")).not.toBeInTheDocument();

    await userEvent.type(search, "xyz");
    expect(screen.getByText("Aucun utilisateur ne correspond à cette recherche.")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Effacer la recherche" }));
    expect(search).toHaveValue("");
    expect(screen.getByText("Zoé Durand")).toBeInTheDocument();
  });

  it("turns each row into a card on a phone, with 44 px role removal (#2047)", async () => {
    listAdminUsers.mockResolvedValue([CAMILLE]);
    afficher();

    const table = await screen.findByRole("table");
    expect(table).toHaveClass("@max-[44rem]:block");
    expect(table.closest('[class~="@container"]')).not.toBeNull();
    expect(table).toHaveAttribute("role", "table");
    const cross = await screen.findByRole("button", { name: /retirer le rôle administrateur de/i });
    // A long role name must not squeeze the cross below 44 px.
    expect(cross.className).toContain("@max-[44rem]:min-w-11");
    // Name and account badge wrap on a phone only.
    expect(screen.getByText(CAMILLE.display_name).parentElement?.parentElement?.className.split(" ")).not.toContain("flex-wrap");
    // « Attribuer » leaves the width to the list, which shows the chosen role.
    const assign = screen.getByRole("button", { name: /Attribuer le rôle choisi/ });
    expect(assign.closest("td")?.className).toContain("@max-[44rem]:[&_button]:flex-none!");
  });

  it("names the role and account after a removal and keeps focus in the list (#2048)", async () => {
    listAdminUsers.mockResolvedValueOnce([CAMILLE]).mockResolvedValue([{ ...CAMILLE, roles: [] }]);
    revokeRole.mockResolvedValue(null);
    afficher();

    await userEvent.click(await screen.findByRole("button", { name: /retirer le rôle administrateur de/i }));
    await confirmerDansLeDialog("Retirer le rôle");

    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith("Rôle « Administrateur » retiré à Camille Durand."),
    );
    await waitFor(() => expect(screen.getByRole("group", { name: "Rôles des utilisateurs" })).toHaveFocus());
  });

  it("names the role and account after an assignment (#2048)", async () => {
    listAdminUsers.mockResolvedValue([DOMINIQUE]);
    grantRole.mockResolvedValue(null);
    afficher();

    await userEvent.selectOptions(
      await screen.findByRole("combobox", { name: "Attribuer un rôle à Dominique Martin" }),
      String(BENEVOLE.id),
    );
    await userEvent.click(screen.getByRole("button", { name: "Attribuer le rôle choisi à Dominique Martin" }));

    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith("Rôle « Bénévole » attribué à Dominique Martin."),
    );
  });
});
