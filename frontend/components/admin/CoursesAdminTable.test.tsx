import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { ApiError } from "@/lib/api/client";
import type { CourseBrief, SessionUser } from "@/lib/types";

const { listCourses, countCourses, getSession } = vi.hoisted(() => ({
  listCourses: vi.fn(),
  countCourses: vi.fn(),
  getSession: vi.fn(),
}));

const push = vi.fn();
const replace = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace }),
  usePathname: () => "/admin/courses",
}));

vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return {
    ...original,
    apiClient: { listCourses, countCourses, getSession },
  };
});

import { TAILLE_PAGE_ADMIN } from "@/lib/queries/admin/data";
import { CoursesAdminTable } from "./CoursesAdminTable";
import { rendreAvecRelanceSuspendue } from "@/test/requete-suspendue";

const EPREUVE: CourseBrief = {
  id: 12,
  name: "Triathlon de Nantes",
  event_date: "2026-05-17",
  event_type: "triathlon-m",
  provider: "klikego",
  source_url: "https://klikego.com/nantes",
  is_relay: false,
};

/** Une tranche pleine — donc suivie d'au moins une autre. */
function pleine(): CourseBrief[] {
  return Array.from({ length: TAILLE_PAGE_ADMIN }, (_, i) => ({
    ...EPREUVE,
    id: i + 1,
    name: `Épreuve ${i + 1}`,
  }));
}

function session(permissions: string[]): SessionUser {
  return {
    id: 1,
    email: "admin@exemple.fr",
    display_name: "Admin",
    created_at: "2026-01-01T00:00:00Z",
    permissions,
    roles: [],
    groups: [],
    can_administer: true,
    is_member: false,
    athlete: null,
    athlete_claim: null,
    member_request: null,
    can_supervise: false,
  };
}

/** L'URL, telle que la page serveur la traduit en props. */
function afficher(url = "") {
  const sp = new URLSearchParams(url);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <CoursesAdminTable
        page={Number(sp.get("page"))}
        filtres={{
          id: sp.get("id") ?? undefined,
          name: sp.get("name") ?? undefined,
          event_type: sp.get("event_type") ?? undefined,
          date_from: sp.get("date_from") ?? undefined,
          date_to: sp.get("date_to") ?? undefined,
          event_type_to_review: sp.get("type_a_verifier") === "1" ? true : undefined,
        }}
      />
    </QueryClientProvider>,
  );
}

describe("CoursesAdminTable", () => {
  beforeEach(() => {
    push.mockReset();
    replace.mockReset();
    listCourses.mockReset();
    countCourses.mockReset();
    countCourses.mockResolvedValue({ total: 1 });
    getSession.mockReset();
    getSession.mockResolvedValue(session([]));
  });

  it("ne prend pas une relance suspendue pour un catalogue vide (#1294)", async () => {
    listCourses.mockRejectedValue(new Error("Service indisponible"));

    await rendreAvecRelanceSuspendue(<CoursesAdminTable page={1} filtres={{}} />, ["admin-courses"]);

    expect(screen.queryByText(/^aucune épreuve$/i)).not.toBeInTheDocument();
  });

  it("liste les épreuves", async () => {
    listCourses.mockResolvedValue([EPREUVE]);

    afficher();

    expect(await screen.findByText("Triathlon de Nantes")).toBeInTheDocument();
    // La colonne Type porte un libellé, pas le slug de base.
    expect(screen.getByText("Triathlon M")).toBeInTheDocument();
    expect(screen.queryByText("triathlon-m")).not.toBeInTheDocument();
    // Le suivi d'exploitation désigne les épreuves par identifiant (#1215).
    expect(screen.getByText("n° 12")).toBeInTheDocument();
  });

  it.each(["ID", "Épreuve", "Discipline", "Du", "Au"])(
    "ties the « %s » filter to its label (#1042)",
    async (libelle) => {
      listCourses.mockResolvedValue([EPREUVE]);

      afficher();

      await screen.findByText("Triathlon de Nantes");
      expect(screen.getByLabelText(libelle, { exact: true })).toBeInTheDocument();
    },
  );

  it("ouvre la page publique et la source du chronométreur", async () => {
    listCourses.mockResolvedValue([EPREUVE]);

    afficher();

    const publique = await screen.findByRole("link", { name: /page publique/i });
    expect(publique).toHaveAttribute("href", "/courses/12");

    const source = screen.getByRole("link", { name: /klikego/i });
    expect(source).toHaveAttribute("href", "https://klikego.com/nantes");
    expect(source).toHaveAttribute("target", "_blank");
  });

  it("cache le bouton de suppression sans le pouvoir (FR-011)", async () => {
    listCourses.mockResolvedValue([EPREUVE]);
    getSession.mockResolvedValue(session([]));

    afficher();

    await screen.findByText("Triathlon de Nantes");
    expect(screen.queryByRole("button", { name: /supprimer/i })).not.toBeInTheDocument();
  });

  it("offre la suppression à qui porte courses:delete", async () => {
    listCourses.mockResolvedValue([EPREUVE]);
    getSession.mockResolvedValue(session(["courses:delete"]));

    afficher();

    expect(await screen.findByRole("button", { name: /supprimer/i })).toBeInTheDocument();
  });

  it("nomme chaque geste par son épreuve — les icônes seules sont muettes", async () => {
    listCourses.mockResolvedValue([EPREUVE, { ...EPREUVE, id: 13, name: "Triathlon de Vertou" }]);
    getSession.mockResolvedValue(session(["courses:delete", "courses:write"]));

    afficher();

    // Sans le nom dans le libellé, une page en aligne cinquante « Supprimer »
    // que rien ne distingue à la lecture d'écran.
    expect(
      await screen.findByRole("button", { name: "Supprimer — Triathlon de Vertou" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Corriger — Triathlon de Nantes" }),
    ).toBeInTheDocument();
  });

  it("distingue une panne d'une liste vide", async () => {
    listCourses.mockRejectedValue(new ApiError(500, "Panne"));

    afficher();

    expect(await screen.findByText(/indisponible/i)).toBeInTheDocument();
    expect(screen.queryByText(/aucune épreuve/i)).not.toBeInTheDocument();
  });

  it("dit « aucune épreuve » seulement quand la liste est réellement vide", async () => {
    listCourses.mockResolvedValue([]);

    afficher();

    expect(await screen.findByText(/aucune épreuve/i)).toBeInTheDocument();
  });

  it("permet d'atteindre la page suivante — la base en compte 211", async () => {
    // Sans pagination, tout ce qui dépasse la 20ᵉ épreuve est inatteignable
    // depuis le back-office, donc ni corrigeable ni supprimable (SC-001).
    listCourses.mockResolvedValue(pleine());
    countCourses.mockResolvedValue({ total: 45 });

    afficher();
    await screen.findByText("Épreuve 1");
    await userEvent.click(screen.getByRole("button", { name: /Suivant/ }));

    expect(push).toHaveBeenCalledWith("/admin/courses?page=2");
  });

  it("lit la page et les filtres depuis l'URL", async () => {
    // C'est ce qui rend une page atteignable directement, sans la feuilleter.
    listCourses.mockResolvedValue([EPREUVE]);

    afficher("page=3&name=nantes&event_type=triathlon-m");

    await waitFor(() =>
      expect(listCourses).toHaveBeenCalledWith(
        expect.objectContaining({ page: 3, name: "nantes", event_type: "triathlon-m" }),
      ),
    );
    expect(countCourses).toHaveBeenCalledWith(
      expect.objectContaining({ name: "nantes", event_type: "triathlon-m" }),
    );
  });

  it("lit l'id depuis l'URL et le transmet aux deux requêtes", async () => {
    listCourses.mockResolvedValue([EPREUVE]);

    afficher("id=12");

    await waitFor(() =>
      expect(listCourses).toHaveBeenCalledWith(expect.objectContaining({ id: "12" })),
    );
    expect(countCourses).toHaveBeenCalledWith(expect.objectContaining({ id: "12" }));
  });

  it.each([
    ["", "false"],
    ["name=nantes", "false"],
    ["name=nantes&event_type=triathlon-m", "true"],
  ])("with ?%s, the secondary filters start with aria-expanded=%s on a phone", async (url, expanded) => {
    listCourses.mockResolvedValue([]);
    afficher(url);
    const toggle = await screen.findByRole("button", { name: /(Plus|Moins) de filtres/ });
    expect(toggle).toHaveAttribute("aria-expanded", expanded);
    const secondary = document.getElementById(toggle.getAttribute("aria-controls")!)!;
    expect(secondary).toContainElement(screen.getByLabelText("Discipline"));
    expect(secondary).not.toContainElement(screen.getByLabelText("Épreuve"));

    await userEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", String(expanded === "false"));
  });

  it("filtre par identifiant d'épreuve et revient en page 1", async () => {
    listCourses.mockResolvedValue(pleine());
    countCourses.mockResolvedValue({ total: 45 });

    afficher("page=3");
    await screen.findByText("Épreuve 1");
    await userEvent.type(screen.getByPlaceholderText(/identifiant/i), "12");
    await userEvent.click(screen.getByRole("button", { name: "Filtrer" }));

    expect(push).toHaveBeenCalledWith("/admin/courses?id=12");
  });

  it("retombe en page 1 sur un « page » illisible plutôt que de rendre vide", async () => {
    listCourses.mockResolvedValue([EPREUVE]);

    afficher("page=-4");

    await waitFor(() =>
      expect(listCourses).toHaveBeenCalledWith(expect.objectContaining({ page: 1 })),
    );
  });

  it("returns to the last page from an empty one (#1974)", async () => {
    listCourses.mockResolvedValue([]);
    countCourses.mockResolvedValue({ total: TAILLE_PAGE_ADMIN + 1 });
    afficher("page=9&name=nantes");

    await waitFor(() => expect(replace).toHaveBeenCalledWith("/admin/courses?name=nantes&page=2"));
  });

  it("n'offre pas de page suivante en dernière page", async () => {
    listCourses.mockResolvedValue([EPREUVE]);

    afficher();
    await screen.findByText("Triathlon de Nantes");

    expect(screen.getByRole("button", { name: /Suivant/ })).toBeDisabled();
  });

  it("annonce le nombre de pages et le total d'épreuves", async () => {
    listCourses.mockResolvedValue(pleine());
    countCourses.mockResolvedValue({ total: 130 });

    afficher();

    expect(await screen.findByText("Page 1 sur 7")).toBeInTheDocument();
    expect(screen.getByText("130 épreuves au catalogue")).toBeInTheDocument();
  });

  it("dit combien d'épreuves un filtre retient", async () => {
    listCourses.mockResolvedValue([EPREUVE]);
    countCourses.mockResolvedValue({ total: 1 });

    afficher("name=nantes");

    expect(await screen.findByText("1 épreuve correspond aux filtres")).toBeInTheDocument();
  });

  it("ne devine pas le nombre de pages tant que le total n'est pas arrivé", async () => {
    listCourses.mockResolvedValue(pleine());
    countCourses.mockReturnValue(new Promise(() => {})); // jamais résolue

    afficher();
    await screen.findByText("Épreuve 1");

    // Annoncer « sur 2 » au jugé serait pire que ne rien annoncer.
    expect(screen.getByText("Page 1")).toBeInTheDocument();
    expect(screen.queryByText(/au catalogue/)).not.toBeInTheDocument();
    // Une tranche pleine reste le signe qu'il y a une suite.
    expect(screen.getByRole("button", { name: /Suivant/ })).toBeEnabled();
  });

  it("n'offre pas de page précédente sur la première page", async () => {
    listCourses.mockResolvedValue([EPREUVE]);

    afficher();
    await screen.findByText("Triathlon de Nantes");

    expect(screen.getByRole("button", { name: /Précédent/ })).toBeDisabled();
  });

  it("filtre par nom d'épreuve et revient en page 1", async () => {
    listCourses.mockResolvedValue(pleine());
    countCourses.mockResolvedValue({ total: 45 });

    afficher("page=3");
    await screen.findByText("Épreuve 1");
    await userEvent.type(screen.getByPlaceholderText(/rechercher une épreuve/i), "vertou");
    await userEvent.click(screen.getByRole("button", { name: "Filtrer" }));

    // Rester en page 3 d'un catalogue qui vient de fondre n'afficherait rien.
    // Et `page=1` ne s'écrit pas : c'est du bruit dans une URL partagée.
    expect(push).toHaveBeenCalledWith("/admin/courses?name=vertou");
  });

  it("pushes type_a_verifier=1 and queries with event_type_to_review when the box is checked", async () => {
    listCourses.mockResolvedValue([EPREUVE]);

    const { unmount } = afficher();
    await screen.findByText("Triathlon de Nantes");
    await userEvent.click(screen.getByLabelText("Type à vérifier"));
    await userEvent.click(screen.getByRole("button", { name: "Filtrer" }));
    expect(push).toHaveBeenCalledWith("/admin/courses?type_a_verifier=1");
    unmount();

    afficher("type_a_verifier=1");
    await waitFor(() =>
      expect(listCourses).toHaveBeenCalledWith(
        expect.objectContaining({ event_type_to_review: true }),
      ),
    );
    expect(countCourses).toHaveBeenCalledWith(
      expect.objectContaining({ event_type_to_review: true }),
    );
  });

  it("clears the type to review filter on reset", async () => {
    listCourses.mockResolvedValue([EPREUVE]);

    afficher("type_a_verifier=1");
    await screen.findByText("Triathlon de Nantes");
    await userEvent.click(screen.getByRole("button", { name: /réinitialiser/i }));

    expect(push).toHaveBeenCalledWith("/admin/courses");
  });

  it("badges only the courses whose type came from the fallback", async () => {
    listCourses.mockResolvedValue([
      { ...EPREUVE, event_type_origin: "fallback" },
      { ...EPREUVE, id: 13, name: "Duathlon de Rezé", event_type_origin: "classified" },
    ]);

    afficher();
    await screen.findByText("Duathlon de Rezé");

    expect(screen.getAllByText("Type à vérifier")).toHaveLength(2); // checkbox label + one badge
    const ligne = screen.getByText("Duathlon de Rezé").closest("tr")!;
    expect(within(ligne).queryByText("Type à vérifier")).toBeNull();
  });

  it("réinitialiser vide l'URL de ses filtres", async () => {
    listCourses.mockResolvedValue([EPREUVE]);

    afficher("name=nantes&page=2");
    await screen.findByText("Triathlon de Nantes");
    await userEvent.click(screen.getByRole("button", { name: /réinitialiser/i }));

    expect(push).toHaveBeenCalledWith("/admin/courses");
  });

  it("laisse la barre de filtres montée sur un résultat vide", async () => {
    listCourses.mockResolvedValue([]);

    afficher("name=introuvable");

    // Sans elle, l'administrateur serait enfermé dans son propre filtre.
    expect(await screen.findByText(/aucun résultat/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /réinitialiser/i })).toBeInTheDocument();
    expect(screen.getByPlaceholderText(/rechercher une épreuve/i)).toHaveValue("introuvable");
  });
});

describe("CoursesAdminTable: folded filters on a phone", () => {
  beforeEach(() => {
    listCourses.mockResolvedValue([EPREUVE]);
  });

  it("says how many filters are active once folded, with touch targets", async () => {
    afficher("name=vertou&id=12&date_from=2026-01-01");
    await userEvent.click(await screen.findByRole("button", { name: "Moins de filtres" }));

    const more = screen.getByRole("button", { name: "Plus de filtres (2 actifs)" });
    expect(more).toHaveClass("tcn-cible-tactile");
    expect(screen.getByRole("button", { name: "Filtrer" })).toHaveClass("tcn-cible-tactile");
  });

  it("counts a single active filter in the singular, and none without", async () => {
    const { unmount } = afficher("id=12");
    await userEvent.click(await screen.findByRole("button", { name: "Moins de filtres" }));
    expect(screen.getByRole("button", { name: "Plus de filtres (1 actif)" })).toBeInTheDocument();
    unmount();

    afficher("name=vertou");
    expect(await screen.findByRole("button", { name: "Plus de filtres" })).toBeInTheDocument();
  });
});

describe("CoursesAdminTable — cartes en place étroite (#2279)", () => {
  it("shows rows as cards, keeps table roles and sets delete apart", async () => {
    listCourses.mockResolvedValue([EPREUVE]);
    countCourses.mockResolvedValue({ total: 1 });
    getSession.mockResolvedValue(session(["courses:write", "courses:delete"]));
    afficher();

    const supprimer = await screen.findByRole("button", { name: /^Supprimer/ });
    const table = screen.getByRole("table");
    expect(table).toHaveAttribute("role", "table");
    expect(table.className).toContain("@max-[52rem]:block");
    expect(table.querySelectorAll('thead[role="rowgroup"], tbody[role="rowgroup"]')).toHaveLength(2);
    expect(table.querySelectorAll('tr:not([role="row"]), th:not([role="columnheader"]), td:not([role="cell"])')).toHaveLength(0);
    expect(screen.getByRole("columnheader", { name: "Actions" })).toBeInTheDocument();
    expect(supprimer).toHaveClass("@max-[52rem]:ml-6");
    expect(screen.getByRole("link", { name: /^Page publique/ })).toHaveClass("@max-[52rem]:h-11", "@max-[52rem]:flex-1");
  });
});

describe("Catalogue en cartes (#2303)", () => {
  beforeEach(() => {
    listCourses.mockResolvedValue([EPREUVE]);
    countCourses.mockResolvedValue({ total: 1 });
    getSession.mockResolvedValue(session(["courses:write", "courses:delete"]));
  });

  it("écrit le texte de chacune des quatre actions, pas seulement son icône", async () => {
    afficher();

    await screen.findByRole("button", { name: `Supprimer — ${EPREUVE.name}` });
    for (const [role, nom, texte] of [
      ["link", "Page publique", "Page publique"],
      ["button", "Résultats", "Résultats"],
      ["button", "Corriger", "Corriger"],
      ["button", "Supprimer", "Supprimer"],
    ] as const) {
      expect(screen.getByRole(role, { name: `${nom} — ${EPREUVE.name}` })).toHaveTextContent(texte);
    }
  });
});
