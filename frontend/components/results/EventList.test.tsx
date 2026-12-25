import { afterEach, describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { dansLesCartes } from "@/test/cartes";
import { currentSeason, seasonLabel } from "@/lib/utils/season";

// jsdom ne fournit pas IntersectionObserver, requis par le défilement infini
// dès que `hasNextPage` est vrai.
class IntersectionObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.IntersectionObserver = IntersectionObserverStub as unknown as typeof IntersectionObserver;

const push = vi.fn();
const replace = vi.fn();
let searchParams = new URLSearchParams();
// Au niveau du fichier : un bloc qui pose `?event_name=` ne doit pas fuir dans
// les suivants quand l'ordre change (#1105).
beforeEach(() => {
  searchParams = new URLSearchParams();
});

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace, refresh: vi.fn() }),
  useSearchParams: () => searchParams,
  usePathname: () => "/resultats",
}));

const eventsMock = vi.hoisted(() => ({
  value: {} as ReturnType<typeof Object>,
}));

vi.mock("@/lib/queries/events", () => ({
  EVENTS_PAGE_SIZE: 30,
  useInfiniteEvents: () => eventsMock.value,
}));

import { EventList } from "./EventList";
import { sentQueries } from "@/lib/sent-queries";
import { ResultsFilters } from "./ResultsFilters";
import { ScopeToggle } from "@/components/layout/ScopeToggle";

// Dans la page, `ResultsFilters` les purge en quittant l'écran.
afterEach(() => sentQueries.clear());

function setEvents(value: unknown) {
  eventsMock.value = value as never;
}

function renderList(filters = {}, seasons: number[] = []) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <EventList filters={filters} availableSeasons={seasons} />
    </QueryClientProvider>,
  );
}

describe("EventList", () => {
  beforeEach(() => {
    searchParams = new URLSearchParams();
    push.mockClear();
  });

  it("rend chaque épreuve comme un lien vers sa fiche course", () => {
    setEvents({
      data: {
        pages: [
          {
            items: [
              {
                id: 14,
                event_name: "Tri de Nantes",
                event_type: "triathlon-m",
                event_date: "2026-05-16",
                is_relay: false,
                total: 42,
                tcn_count: 3,
              },
            ],
            total_events: 1,
            total_participations: 42,
          },
        ],
      },
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
    });

    renderList();

    // Scopé à la grille (#461) : la carte sous `md` rend le même lien.
    const link = within(screen.getByTestId("epreuves-grille")).getByRole("link", {
      name: /Tri de Nantes/,
    });
    expect(link).toHaveAttribute("href", "/courses/14");
    // Métadonnées conservées dans la ligne. Depuis #481 la ligne **est** le
    // `<tr>`, et le lien n'occupe que la cellule du nom : c'est la ligne qu'on
    // interroge, pas l'ancre.
    const ligne = link.closest("tr")!;
    expect(ligne).toHaveTextContent("Triathlon M");
    expect(ligne).toHaveTextContent("42 résultats");
    expect(ligne).toHaveTextContent("3");
  });

  it("n'affiche plus de bouton de suppression ni d'accordéon", () => {
    setEvents({
      data: {
        pages: [
          {
            items: [
              {
                id: 14,
                event_name: "Tri de Nantes",
                event_type: "triathlon-m",
                event_date: "2026-05-16",
                is_relay: false,
                total: 42,
                tcn_count: 3,
              },
            ],
            total_events: 1,
            total_participations: 42,
          },
        ],
      },
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
    });

    renderList();

    expect(screen.queryByRole("button", { name: /supprimer/i })).toBeNull();
    // L'épreuve est un lien plein, plus un trigger d'accordéon dépliable.
    expect(screen.queryByRole("button", { name: /Tri de Nantes/i })).toBeNull();
    // Scopé à la grille (#461) : la carte sous `md` rend le même lien.
    expect(
      within(screen.getByTestId("epreuves-grille")).getByRole("link", { name: /Tri de Nantes/ }),
    ).toBeInTheDocument();
  });

  it("affiche « (Relais) » dans le nom d'une épreuve relais", () => {
    setEvents({
      data: {
        pages: [
          {
            items: [
              {
                id: 2,
                event_name: "Triathlon de Nantes",
                event_type: "triathlon-m",
                event_date: "2026-06-01",
                is_relay: true,
                total: 10,
                tcn_count: 2,
              },
            ],
            total_events: 1,
            total_participations: 10,
          },
        ],
      },
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
    });

    renderList();

    expect(screen.getByText("Triathlon de Nantes (Relais)")).toBeInTheDocument();
  });

  // Issue #78 : sous cette largeur, la piste « Épreuve » était écrasée et son
  // texte débordait sur la colonne « Type ».
  it("réserve au conteneur scrollable la largeur exigée par ses colonnes", () => {
    setEvents({
      data: {
        pages: [
          {
            items: [
              {
                id: 14,
                event_name: "Triathlon Open Quiberon 2026 - Dimanche",
                event_type: "triathlon-s",
                event_date: "2026-06-21",
                is_relay: false,
                total: 462,
                tcn_count: 3,
              },
            ],
            total_events: 1,
            total_participations: 462,
          },
        ],
      },
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
    });

    renderList();

    // La ligne est le `<tr>` depuis #481 : c'est lui qui porte la grille. Le
    // lien se cherche dans la grille (#461) : la carte sous `md` rend le même,
    // sans largeur plancher à vérifier.
    const row = within(screen.getByTestId("epreuves-grille"))
      .getByRole("link", { name: /Quiberon/ })
      .closest("tr")!;
    const style = getComputedStyle(row);
    // Une valeur px par piste : sa largeur fixe, ou la borne basse de son minmax.
    const tracks = [...style.gridTemplateColumns.matchAll(/(\d+)px/g)].map((m) => Number(m[1]));
    // Sans cette assertion, un `gridTemplateColumns` illisible passerait pour
    // une grille sans colonne — et le test réussirait sans rien contraindre.
    expect(tracks).toHaveLength(7); // Date | Épreuve | Type | Format | Résultats | TCN | →
    const required =
      tracks.reduce((a, b) => a + b, 0) +
      parseFloat(style.columnGap) * (tracks.length - 1) +
      parseFloat(style.paddingLeft) +
      parseFloat(style.paddingRight);

    // Le conteneur à largeur plancher est le parent du `<table>`, la ligne
    // étant désormais deux niveaux plus bas (`<tbody>` puis `<tr>`).
    const scrollBody = row.closest("table")!.parentElement!;
    expect(parseFloat(getComputedStyle(scrollBody).minWidth)).toBeGreaterThanOrEqual(required);
  });

  it("ne prend pas une relance suspendue pour une liste vide (#1294)", () => {
    // Relance en pause : ni données ni erreur, et `isLoading` à faux.
    setEvents({
      data: undefined,
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
      isPending: true,
    });

    renderList();
    expect(screen.queryByText(/^Aucun résultat/)).not.toBeInTheDocument();
    expect(screen.getByText("Chargement…")).toBeInTheDocument();
  });

  it("affiche un état vide quand aucune épreuve", () => {
    setEvents({
      data: { pages: [{ items: [], total_events: 0, total_participations: 0 }] },
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
    });

    renderList({ seasons: [currentSeason()] });
    expect(
      screen.getByText(`Aucun résultat enregistré pour la ${seasonLabel(currentSeason()).toLowerCase()}`),
    ).toBeInTheDocument();
    const ajouter = screen.getByRole("link", { name: "Ajouter une épreuve" });
    expect(ajouter).toHaveAttribute("href", "/ajouter");
    expect(ajouter).toHaveClass("tcn-cible-tactile");
    expect(screen.queryByRole("link", { name: "Voir la saison en cours" })).not.toBeInTheDocument();
  });

  it("offre la saison en cours quand plusieurs saisons, dont elle, sont vides (#1404)", () => {
    searchParams = new URLSearchParams(`seasons=${currentSeason()},2019`);
    setEvents({
      data: { pages: [{ items: [], total_events: 0, total_participations: 0 }] },
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
    });

    renderList({ seasons: [currentSeason(), 2019] });
    expect(screen.getByText("Aucun résultat enregistré pour les 2 saisons sélectionnées")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Voir la saison en cours" })).toHaveAttribute("href", "/resultats");
  });

  it("offre une sortie vers la saison en cours quand une autre saison est vide (#1404)", () => {
    searchParams = new URLSearchParams("seasons=2019&scope=club&sort=name");
    setEvents({
      data: { pages: [{ items: [], total_events: 0, total_participations: 0 }] },
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
    });

    renderList({ seasons: [2019] });
    expect(screen.getByText("Aucun résultat enregistré pour la saison 2019 — 2020")).toBeInTheDocument();
    expect(screen.queryByText(/importez une épreuve/i)).not.toBeInTheDocument();
    const voir = screen.getByRole("link", { name: "Voir la saison en cours" });
    expect(voir).toHaveAttribute("href", "/resultats?scope=club&sort=name");
    expect(voir).toHaveClass("tcn-cible-tactile");
    const ajouter = screen.getByRole("link", { name: "Ajouter une épreuve" });
    expect(ajouter).toHaveAttribute("href", "/ajouter");
    expect(ajouter).toHaveClass("tcn-cible-tactile");
  });

  it("surfaces a failed next page and only retries on demand (#1039)", async () => {
    const original = globalThis.IntersectionObserver;
    // Sentinelle visible : l'observateur rappelle dès `observe()`.
    globalThis.IntersectionObserver = class {
      constructor(private cb: IntersectionObserverCallback) {}
      observe() {
        this.cb([{ isIntersecting: true } as IntersectionObserverEntry], this as never);
      }
      unobserve() {}
      disconnect() {}
    } as unknown as typeof IntersectionObserver;
    const fetchNextPage = vi.fn();
    setEvents({
      data: {
        pages: [
          {
            items: [{ id: 1, event_name: "Tri A", event_date: "2026-06-01", event_type: "triathlon-s", distance_km: null, is_relay: false, total: 10, tcn_count: 1 }],
            total_events: 40,
            total_participations: 10,
          },
        ],
      },
      fetchNextPage,
      hasNextPage: true,
      isFetchingNextPage: false,
      isFetchNextPageError: true,
      isLoading: false,
    });

    renderList();

    expect(screen.getByText("Impossible de charger la suite des épreuves.")).toBeInTheDocument();
    // Annoncé : le compteur de la région live ne change pas, lui (WCAG 4.1.3).
    expect(screen.getByRole("status")).toHaveTextContent(/impossible de charger la suite des épreuves/i);
    expect(fetchNextPage).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Réessayer" }));
    expect(fetchNextPage).toHaveBeenCalledTimes(1);
    globalThis.IntersectionObserver = original;
  });

  it("tells an empty filtered search apart and offers to clear the filters (#1038)", async () => {
    searchParams = new URLSearchParams("event_name=Mesqer&scope=club&seasons=2025&sort=date_desc");
    setEvents({
      data: { pages: [{ items: [], total_events: 0, total_participations: 0 }] },
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
    });

    renderList();

    expect(screen.getByText("Aucune épreuve ne correspond à ces filtres")).toBeInTheDocument();
    expect(screen.queryByText(/importez une épreuve/i)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Réinitialiser" }));
    expect(push).toHaveBeenCalledWith("/resultats?scope=club&seasons=2025&sort=date_desc");
  });

  // WCAG 4.1.3 (#477) : filtrer/trier remplace la liste sans annonce.
  it("annonce le décompte d'épreuves et de résultats dans une région role=status", () => {
    setEvents({
      data: {
        pages: [
          {
            items: [
              {
                id: 14,
                event_name: "Tri de Nantes",
                event_type: "triathlon-m",
                event_date: "2026-05-16",
                is_relay: false,
                total: 42,
                tcn_count: 3,
              },
            ],
            total_events: 48,
            total_participations: 161225,
          },
        ],
      },
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
    });

    renderList();

    // Séparateur des milliers (#1080) : « 161225 » se lisait d'un bloc.
    expect(screen.getByRole("status")).toHaveTextContent("48 épreuves, 161 225 résultats");
  });

  it("garde la région d'annonce montée quand un filtre ne laisse plus aucune épreuve (revue de code)", () => {
    // Avant la revue : `AnnonceStatut` était rendu après le retour anticipé sur
    // liste vide, donc absente du DOM précisément quand un filtre venant de
    // tout effacer aurait le plus besoin de le dire.
    setEvents({
      data: { pages: [{ items: [], total_events: 0, total_participations: 0 }] },
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
    });

    renderList();

    expect(screen.getByRole("status")).toHaveTextContent("0 épreuve, 0 résultat");
  });

  it("réannonce quand le défilement infini charge une page supplémentaire (revue de code)", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const page = (id: number) => ({
      id,
      event_name: `Épreuve ${id}`,
      event_type: "triathlon-m",
      event_date: "2026-05-16",
      is_relay: false,
      total: 42,
      tcn_count: 0,
    });
    setEvents({
      data: { pages: [{ items: [page(1)], total_events: 48, total_participations: 312 }] },
      fetchNextPage: vi.fn(),
      hasNextPage: true,
      isFetchingNextPage: false,
      isLoading: false,
    });
    const { rerender } = render(
      <QueryClientProvider client={qc}>
        <EventList filters={{}} />
      </QueryClientProvider>,
    );
    expect(screen.getByRole("status")).toHaveTextContent("48 épreuves, 312 résultats, 1 affichée");

    setEvents({
      data: {
        pages: [
          { items: [page(1)], total_events: 48, total_participations: 312 },
          { items: [page(2)], total_events: 48, total_participations: 312 },
        ],
      },
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
    });
    rerender(
      <QueryClientProvider client={qc}>
        <EventList filters={{}} />
      </QueryClientProvider>,
    );

    expect(screen.getByRole("status")).toHaveTextContent("48 épreuves, 312 résultats, 2 affichées");
  });
});

// Issue #463 : quinze épreuves d'un même week-end partagent 49 caractères de
// préfixe ; la liste plate obligeait à lire jusqu'au 60ᵉ pour les distinguer.
describe("EventList — regroupement par compétition parente (#463)", () => {
  const PREFIXE = "MEDOC ATLANTIQUE FRENCHMAN Triathlon Carcans 2026";
  const sousEpreuve = (id: number, suffixe: string, total: number, tcn: number) => ({
    id,
    event_name: `${PREFIXE} - ${suffixe}`,
    event_type: "triathlon-s",
    event_date: "2026-06-13",
    is_relay: false,
    total,
    tcn_count: tcn,
  });

  function setGroupe() {
    setEvents({
      data: {
        pages: [
          {
            items: [
              sousEpreuve(1, "Frenchkid Aquathlon - 2013/2014 - Fille", 120, 2),
              sousEpreuve(2, "Frenchkid Aquathlon - 2013/2014 - Garçon", 80, 1),
            ],
            total_events: 2,
            total_participations: 200,
          },
        ],
      },
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
    });
  }

  it("replie plusieurs épreuves d'une même compétition sous une ligne dépliable", () => {
    setGroupe();
    renderList();

    // Scopé à la grille (#461) : la carte sous `md` rend le même bouton.
    const grille = within(screen.getByTestId("epreuves-grille"));
    const entete = grille.getByRole("button", { name: new RegExp(PREFIXE) });
    expect(entete).toHaveAttribute("aria-expanded", "false");
    // Le bouton ne porte plus que le nom de la compétition : le reste de la
    // ligne vit dans les cellules voisines depuis #481.
    expect(entete.closest("tr")).toHaveTextContent("2 épreuves");
    expect(grille.queryByRole("link", { name: /Fille/ })).toBeNull();
  });

  it("lets the visible text name the phone card of a competition (#2045)", () => {
    setGroupe();
    renderList();

    const card = screen
      .getAllByRole("button", { name: new RegExp(PREFIXE) })
      .find((button) => !button.closest("tr"))!;
    expect(card).not.toHaveAttribute("aria-label");
    expect(card).toHaveAccessibleName(/13.*2026.*2 épreuves.*200 résultats.*3 membres TCN/);
  });

  it("additionne résultats et TCN des épreuves chargées sur la ligne de compétition", () => {
    setGroupe();
    renderList();

    const ligne = within(screen.getByTestId("epreuves-grille"))
      .getByRole("button", { name: new RegExp(PREFIXE) })
      .closest("tr")!;
    expect(ligne).toHaveTextContent("200 résultats");
    expect(ligne).toHaveTextContent("3");
  });

  it("déplie la compétition et n'affiche que la part distinctive de chaque épreuve", async () => {
    setGroupe();
    renderList();

    const grille = within(screen.getByTestId("epreuves-grille"));
    await userEvent.click(grille.getByRole("button", { name: new RegExp(PREFIXE) }));

    const lien = grille.getByRole("link", { name: /2013\/2014 - Fille/ });
    expect(lien).toHaveAttribute("href", "/courses/1");
    // Le préfixe commun est porté par la ligne de groupe, pas répété 15 fois.
    expect(lien).not.toHaveTextContent(PREFIXE);
  });

  it("laisse une épreuve isolée en lien direct, sans ligne de groupe", () => {
    setEvents({
      data: {
        pages: [
          {
            items: [
              {
                id: 14,
                event_name: "Tri de Nantes",
                event_type: "triathlon-m",
                event_date: "2026-05-16",
                is_relay: false,
                total: 42,
                tcn_count: 3,
              },
            ],
            total_events: 1,
            total_participations: 42,
          },
        ],
      },
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
    });

    renderList();

    expect(screen.queryByRole("button", { name: /Tri de Nantes/ })).toBeNull();
    // Scopé à la grille (#461) : la carte sous `md` rend le même lien.
    expect(
      within(screen.getByTestId("epreuves-grille")).getByRole("link", { name: /Tri de Nantes/ }),
    ).toHaveAttribute("href", "/courses/14");
  });
});

describe("EventList — annonce du repliement (#463, WCAG 4.1.3)", () => {
  const PREFIXE = "MEDOC ATLANTIQUE FRENCHMAN Triathlon Carcans 2026";

  function setDeuxSousEpreuves() {
    setEvents({
      data: {
        pages: [
          {
            items: [1, 2].map((id) => ({
              id,
              event_name: `${PREFIXE} - Épreuve ${id}`,
              event_type: "triathlon-s",
              event_date: "2026-06-13",
              is_relay: false,
              total: 100,
              tcn_count: 1,
            })),
            total_events: 2,
            total_participations: 200,
          },
        ],
      },
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
    });
  }

  it("signale les compétitions repliées, que le décompte d'épreuves chargées ne dit pas", () => {
    setDeuxSousEpreuves();
    renderList();

    expect(screen.getByRole("status")).toHaveTextContent(
      "2 épreuves, 200 résultats, 2 affichées dans 1 compétition repliée",
    );
  });

  it("retire la mention quand la compétition est dépliée", async () => {
    setDeuxSousEpreuves();
    renderList();

    // Scopé à la grille (#461) : la carte sous `md` rend le même bouton.
    await userEvent.click(
      within(screen.getByTestId("epreuves-grille")).getByRole("button", {
        name: new RegExp(PREFIXE),
      }),
    );

    expect(screen.getByRole("status")).toHaveTextContent("2 épreuves, 200 résultats, 2 affichées");
    expect(screen.getByRole("status")).not.toHaveTextContent("repliée");
  });

  // ── Structure de tableau (#481, A11Y-3) ────────────────────────────────────

  it("s'annonce comme un tableau et nomme ses colonnes, la dernière restant sans libellé", () => {
    setDeuxSousEpreuves();
    renderList();

    expect(screen.getByRole("table")).toBeInTheDocument();
    for (const nom of ["Date", "Épreuve", "Type", "Format", "Résultats"]) {
      expect(screen.getByRole("columnheader", { name: nom })).toBeInTheDocument();
    }
    // La 7e colonne est nommée en `sr-only` : un `<th>` vide est une colonne
    // anonyme, et sa flèche était annoncée à chaque ligne (revue UI/UX #481).
    expect(screen.getAllByRole("columnheader")).toHaveLength(7);
    expect(screen.getByRole("columnheader", { name: "Ouvrir" })).toBeInTheDocument();
  });

  it("expose autant de cellules sur une ligne de groupe que de colonnes déclarées", () => {
    // La cellule du chevron portait `aria-hidden` : l'arbre d'accessibilité la
    // supprimait, et la ligne de groupe annonçait 6 cellules pour 7 colonnes —
    // l'incohérence même que la promesse 1.3.1 du lot interdit (revue de code
    // #481). Le glyphe reste décoratif, mais c'est le `<span>` qui se cache.
    setDeuxSousEpreuves();
    renderList();

    // Scopé à la grille (#461) : la carte sous `md` rend le même bouton.
    const ligne = within(screen.getByTestId("epreuves-grille"))
      .getByRole("button", { name: new RegExp(PREFIXE) })
      .closest("tr")!;
    expect(within(ligne).getAllByRole("cell")).toHaveLength(7);
  });

  it("garde la ligne de groupe en bouton — elle déplie, elle ne navigue pas", () => {
    // En faire un lien serait la régression 4.1.2 qu'on corrige ailleurs.
    setDeuxSousEpreuves();
    renderList();

    const groupe = within(screen.getByTestId("epreuves-grille")).getByRole("button", {
      name: new RegExp(PREFIXE),
    });
    expect(groupe).toHaveAttribute("aria-expanded", "false");
    expect(groupe.closest("tr")).not.toBeNull();
  });

  it("révèle les épreuves d'une compétition dans le rowgroup de son groupe", async () => {
    setDeuxSousEpreuves();
    renderList();

    const corpsAvant = screen.getAllByRole("rowgroup").filter((g) => g.tagName === "TBODY");
    expect(corpsAvant).toHaveLength(1);
    expect(within(corpsAvant[0]).getAllByRole("row")).toHaveLength(1);

    await userEvent.click(
      within(screen.getByTestId("epreuves-grille")).getByRole("button", {
        name: new RegExp(PREFIXE),
      }),
    );

    const corpsApres = screen.getAllByRole("rowgroup").filter((g) => g.tagName === "TBODY");
    expect(within(corpsApres[0]).getAllByRole("row")).toHaveLength(3); // groupe + 2 épreuves
  });

  it("n'offre qu'un arrêt clavier par ligne", () => {
    setDeuxSousEpreuves();
    renderList();

    for (const ligne of screen.getAllByRole("row")) {
      expect(
        ligne.querySelectorAll("a[href], button, input, select, textarea").length,
      ).toBeLessThanOrEqual(1);
    }
  });

  it("ne rend aucun tableau sur une liste vide : l'écran sort avant la carte", () => {
    setEvents({
      data: { pages: [{ items: [], total_events: 0, total_participations: 0 }] },
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
    });
    renderList();

    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(screen.getByText(/^Aucun résultat enregistré pour/)).toBeInTheDocument();
  });

  // ── Fiabilité en liste (#486, RES-10) ────────────────────────────────────

  function unePage(items: unknown[]) {
    setEvents({
      data: { pages: [{ items, total_events: items.length, total_participations: 42 }] },
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
    });
  }

  const EPREUVE = {
    id: 14,
    event_name: "Tri de Nantes",
    event_type: "triathlon-m",
    event_date: "2026-05-16",
    is_relay: false,
    total: 42,
    tcn_count: 3,
  };

  it("marque une épreuve à anomalies, dans les mots du reste du produit", () => {
    unePage([{ ...EPREUVE, is_reliable: false, quality_issues: { rank_gap: 2 } }]);

    renderList();

    // En liste, le nom accessible se réduit au verdict : la marque vit **dans**
    // le lien de ligne, dont le nom absorbe le sous-arbre — le détail complet y
    // ajoutait ~120 caractères relus à chaque parcours au rotor (revue UI/UX).
    const marque = within(screen.getByTestId("epreuves-grille")).getByRole("img", {
      name: "Données douteuses",
    });
    expect(marque).toBeInTheDocument();
    // Le détail reste au survol, dans le même vocabulaire que la page épreuve et
    // que le profil athlète : la source est `lib/quality.ts`, elle ne se dédouble pas.
    expect(marque).toHaveAttribute("title", expect.stringContaining("2 trous dans le classement"));
  });

  it("ne marque pas une épreuve saine", () => {
    unePage([{ ...EPREUVE, is_reliable: true, quality_issues: null }]);

    renderList();

    expect(screen.queryByRole("img", { name: /Données douteuses/ })).not.toBeInTheDocument();
  });

  it("ne marque pas une épreuve jamais évaluée — `null` n'est pas un verdict", () => {
    unePage([{ ...EPREUVE, is_reliable: null, quality_issues: null }]);

    renderList();

    expect(screen.queryByRole("img", { name: /Données douteuses/ })).not.toBeInTheDocument();
  });
});

// Issue #577 : pendant une recherche d'épreuve, le backend classe toujours par
// similarité en tête (`event_name` déclenche `similarity(Course.name, …)`,
// `_events_order`) — le sélecteur doit le dire plutôt que prétendre appliquer
// le tri affiché.
describe("EventList — entrée « Pertinence » pendant une recherche d'épreuve (#577)", () => {
  function setUnEvenement() {
    setEvents({
      data: {
        pages: [
          {
            items: [
              {
                id: 14,
                event_name: "Tri de Nantes",
                event_type: "triathlon-m",
                event_date: "2026-05-16",
                is_relay: false,
                total: 42,
                tcn_count: 3,
              },
            ],
            total_events: 1,
            total_participations: 42,
          },
        ],
      },
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
    });
  }

  it("names the sort select with a visible « Trier par » label (#1439)", () => {
    setUnEvenement();
    renderList();

    const tri = screen.getByRole("combobox", { name: "Trier par" });
    expect(screen.getByText("Trier par")).toBeVisible();
    expect(tri).toHaveTextContent("Date (récent)");
  });

  it("gives the sort select a 44px touch target under md (#1440)", () => {
    setUnEvenement();
    renderList();

    expect(screen.getByRole("combobox", { name: "Trier par" })).toHaveClass("tcn-cible-tactile");
  });

  it("keeps the sort select name while « Pertinence » is offered (#1439)", () => {
    searchParams = new URLSearchParams("event_name=nantes");
    setUnEvenement();
    renderList();

    expect(screen.getByRole("combobox", { name: /trier/i })).toHaveTextContent("Pertinence");
  });

  it("n'offre pas « Pertinence » hors recherche d'épreuve", async () => {
    setUnEvenement();
    renderList();

    await userEvent.click(screen.getByRole("combobox"));
    const options = (await screen.findAllByRole("option")).map((o) => o.textContent);
    expect(options).toEqual(["Date (récent)", "Date (ancien)", "Nom", "Nombre de membres TCN"]);
  });

  it("choisir « Nombre de membres TCN » pose sort=tcn_desc dans l'URL", async () => {
    setUnEvenement();
    renderList();

    await userEvent.click(screen.getByRole("combobox"));
    await userEvent.click(await screen.findByRole("option", { name: "Nombre de membres TCN" }));

    expect(push).toHaveBeenCalledWith(expect.stringContaining("sort=tcn_desc"));
  });

  it("sélectionne « Pertinence » par défaut dès qu'une recherche d'épreuve est active", async () => {
    searchParams = new URLSearchParams("event_name=nantes");
    setUnEvenement();
    renderList();

    expect(screen.getByRole("combobox")).toHaveTextContent("Pertinence");

    await userEvent.click(screen.getByRole("combobox"));
    const options = (await screen.findAllByRole("option")).map((o) => o.textContent);
    expect(options).toEqual(["Pertinence", "Date (récent)", "Date (ancien)", "Nom", "Nombre de membres TCN"]);
  });

  it("garde le tri choisi affiché quand il a été explicitement posé pendant une recherche", () => {
    // La similarité reste prioritaire côté backend (_events_order) — ce tri ne
    // fait que départager — mais un choix explicite reste dit tel quel, pas
    // ramené à « Pertinence ».
    searchParams = new URLSearchParams("event_name=nantes&sort=date_asc");
    setUnEvenement();
    renderList();

    expect(screen.getByRole("combobox")).toHaveTextContent("Date (ancien)");
  });

  it("distingue un « Date (récent) » explicite de l'absence de tri, alors que la valeur backend est la même", () => {
    // `date_desc` est à la fois la valeur explicite de « Date (récent) » et le
    // défaut appliqué en l'absence de `sort` : seule la présence du paramètre
    // dans l'URL distingue les deux — pas sa valeur (revue de code #577).
    searchParams = new URLSearchParams("event_name=nantes&sort=date_desc");
    setUnEvenement();
    renderList();

    expect(screen.getByRole("combobox")).toHaveTextContent("Date (récent)");
    expect(screen.getByRole("combobox")).not.toHaveTextContent("Pertinence");
  });

  it("choisir « Pertinence » retire le paramètre sort de l'URL sans toucher aux autres", async () => {
    searchParams = new URLSearchParams("event_name=nantes&sort=name");
    setUnEvenement();
    renderList();

    await userEvent.click(screen.getByRole("combobox"));
    await userEvent.click(await screen.findByRole("option", { name: "Pertinence" }));

    expect(push).toHaveBeenCalledWith("/resultats?event_name=nantes");
  });

  it("revient au tri par défaut, sans « Pertinence », quand la recherche d'épreuve se vide", () => {
    searchParams = new URLSearchParams();
    setUnEvenement();
    renderList();

    expect(screen.getByRole("combobox")).toHaveTextContent("Date (récent)");
    expect(screen.getByRole("combobox")).not.toHaveTextContent("Pertinence");
  });
});

describe("rendu carte sous md", () => {
  const cartes = () => dansLesCartes("epreuves-cartes");

  /** Une épreuve minimale, au format que `useInfiniteEvents` sert. */
  function epreuve(over: Record<string, unknown>) {
    return {
      id: 14,
      event_name: "Tri de Nantes",
      event_type: "triathlon-m",
      event_date: "2026-05-16",
      distance_km: null,
      is_relay: false,
      total: 148,
      tcn_count: 3,
      ...over,
    };
  }

  it("dit « 1 résultat en attente » au lieu de 0 résultat, grille et cartes (#1273)", () => {
    setEvents({
      data: {
        pages: [
          {
            items: [epreuve({ total: 0, tcn_count: 0, pending_count: 1 })],
            total_events: 1,
            total_participations: 0,
          },
        ],
      },
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
    });
    renderList();

    expect(within(screen.getByTestId("epreuves-grille")).getByText("1 résultat en attente")).toBeInTheDocument();
    expect(screen.queryByText("0 résultat")).not.toBeInTheDocument();
    expect(cartes().texte("1 résultat en attente")).toBeTruthy();
  });

  it("garde le compte validé d'une épreuve mixte, sans mention d'attente (#1273)", () => {
    setEvents({
      data: { pages: [{ items: [epreuve({ pending_count: 2 })], total_events: 1, total_participations: 148 }] },
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
    });
    renderList();

    expect(within(screen.getByTestId("epreuves-grille")).getByText("148 résultats")).toBeInTheDocument();
    expect(screen.queryByText(/en attente/)).not.toBeInTheDocument();
  });

  it("dit l'attente sur la ligne d'une compétition dont aucune épreuve n'a de résultat validé (#1273)", () => {
    setEvents({
      data: {
        pages: [
          {
            items: [
              epreuve({ id: 1, event_name: "Coupe - Sprint", total: 0, tcn_count: 0, pending_count: 1 }),
              epreuve({ id: 2, event_name: "Coupe - Olympique", total: 0, tcn_count: 0, pending_count: 1 }),
            ],
            total_events: 2,
            total_participations: 0,
          },
        ],
      },
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
    });
    renderList();

    expect(within(screen.getByTestId("epreuves-grille")).getByText("2 résultats en attente")).toBeInTheDocument();
  });

  it("bascule la grille et les cartes aux seuils annoncés", () => {
    setEvents({
      data: { pages: [{ items: [epreuve({})], total_events: 1, total_participations: 148 }] },
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
    });
    renderList();

    expect(screen.getByTestId("epreuves-grille").className).toContain("hidden min-[1105px]:block");
    expect(screen.getByTestId("epreuves-cartes").className).toContain("min-[1105px]:hidden");
  });

  it("porte l'épreuve, ses compteurs et son lien dans la carte", () => {
    setEvents({
      data: { pages: [{ items: [epreuve({})], total_events: 1, total_participations: 148 }] },
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
    });
    renderList();

    const carte = cartes();
    const lien = carte.getByRole("link", { name: /Tri de Nantes/ });
    expect(lien).toHaveAttribute("href", "/courses/14");
    expect(carte.texte(/148 résultats/)).toBeTruthy();
    // Compteur TCN porté par la carte, pas seulement par la grille (revue #461).
    expect(lien).toHaveTextContent("3");
  });

  // Revue #461 : `CartesCompetition` rendait `null` (rien) plutôt que le
  // tiret d'absence rendu par la grille — régression silencieuse du patron à
  // deux arbres, non attrapée par le test ci-dessus faute d'assertion sur le
  // cas zéro.
  it("affiche le tiret d'absence de participant TCN dans la carte d'une épreuve isolée", () => {
    setEvents({
      data: {
        pages: [{ items: [epreuve({ tcn_count: 0 })], total_events: 1, total_participations: 148 }],
      },
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
    });
    renderList();

    const lien = cartes().getByRole("link", { name: /Tri de Nantes/ });
    expect(lien).toHaveTextContent("—");
  });

  it("affiche le tiret d'absence de participant TCN dans la carte d'une compétition repliée", () => {
    setEvents({
      data: {
        pages: [
          {
            items: [
              epreuve({ id: 1, event_name: "Coupe de Bretagne - Sprint H", tcn_count: 0 }),
              epreuve({ id: 2, event_name: "Coupe de Bretagne - Sprint F", tcn_count: 0 }),
            ],
            total_events: 2,
            total_participations: 296,
          },
        ],
      },
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
    });
    renderList();

    const entete = cartes().getByRole("button", { name: /Coupe de Bretagne/ });
    expect(entete).toHaveTextContent("—");
  });

  it("porte le compte d'épreuves et de résultats dans le nom accessible du bouton de carte (revue finale #461)", () => {
    // `aria-label` remplace le nom accessible calculé depuis le contenu : côté
    // grille, un lecteur d'écran entend « 2 épreuves » et « 296 résultats » en
    // plus du préfixe — précisément ce qui décide si un groupe replié vaut la
    // peine d'être ouvert. Sans eux, la carte n'annonçait que le préfixe.
    setEvents({
      data: {
        pages: [
          {
            items: [
              epreuve({ id: 1, event_name: "Coupe de Bretagne - Sprint H" }),
              epreuve({ id: 2, event_name: "Coupe de Bretagne - Sprint F" }),
            ],
            total_events: 2,
            total_participations: 296,
          },
        ],
      },
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
    });
    renderList();

    const entete = cartes().getByRole("button", { name: /Coupe de Bretagne/ });
    expect(entete).toHaveAccessibleName(/2 épreuves/);
    expect(entete).toHaveAccessibleName(/296 résultats/);
  });

  // L'état `ouverts` est au-dessus des deux arbres : replier au téléphone puis
  // élargir garde le repli, et l'inverse aussi.
  it("partage le repli d'une compétition entre les deux arbres", async () => {
    setEvents({
      data: {
        pages: [
          {
            items: [
              epreuve({ id: 1, event_name: "Coupe de Bretagne - Sprint H" }),
              epreuve({ id: 2, event_name: "Coupe de Bretagne - Sprint F" }),
            ],
            total_events: 2,
            total_participations: 296,
          },
        ],
      },
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
    });
    renderList();

    const grille = () => within(screen.getByTestId("epreuves-grille"));
    expect(grille().queryByRole("link", { name: /Sprint H/ })).toBeNull();

    await userEvent.click(cartes().getByRole("button", { name: /Coupe de Bretagne/ }));

    expect(grille().getByRole("link", { name: /Sprint H/ })).toBeTruthy();
  });
});

describe("recherche d'un athlète et retour à la liste", () => {
  const epreuve = (id: number, event_name: string) => ({
    id, event_name, event_type: "triathlon-m", event_date: "2026-05-16", distance_km: null, is_relay: false, total: 10, tcn_count: 1,
  });
  function servir(items: unknown[]) {
    setEvents({
      data: { pages: [{ items, total_events: items.length, total_participations: items.length }] },
      fetchNextPage: vi.fn(), hasNextPage: false, isFetchingNextPage: false, isPending: false,
    });
  }
  const GROUPE = [epreuve(1, "Coupe - Sprint"), epreuve(2, "Coupe - Olympique")];

  beforeEach(() => {
    push.mockClear();
    window.history.replaceState(null, "", "/resultats");
  });
  afterEach(() => window.history.replaceState(null, "", "/"));

  it("ouvre l'épreuve sur la ligne de l'athlète cherché, grille et cartes", () => {
    searchParams = new URLSearchParams({ name: " Zoé Martin " });
    servir([epreuve(14, "Tri de Nantes")]);
    renderList();

    const href = "/courses/14?q=Zo%C3%A9+Martin#titre-classement";
    expect(within(screen.getByTestId("epreuves-grille")).getByRole("link", { name: /Tri de Nantes/ })).toHaveAttribute("href", href);
    expect(dansLesCartes("epreuves-cartes").getByRole("link", { name: /Tri de Nantes/ })).toHaveAttribute("href", href);
  });

  it("propose toutes les saisons quand la recherche n'en couvre qu'une, sans perdre le nom", async () => {
    searchParams = new URLSearchParams("name=martin&scope=club");
    servir([]);
    renderList({ seasons: [2026] }, [2026, 2025, 2024]);

    expect(screen.getByText("Recherche faite sur la saison 2026 — 2027.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Chercher dans toutes les saisons" }));
    expect(push).toHaveBeenCalledWith("/resultats?name=martin&scope=club&seasons=2026%2C2025%2C2024");
  });

  it("ne propose pas d'élargir quand toutes les saisons sont déjà cherchées", () => {
    searchParams = new URLSearchParams("name=martin&seasons=2026,2025");
    servir([]);
    renderList({ seasons: [2026, 2025] }, [2026, 2025]);

    expect(screen.queryByRole("button", { name: "Chercher dans toutes les saisons" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Réinitialiser" })).toBeInTheDocument();
  });

  it("note les compétitions dépliées dans l'adresse, puis les en retire", async () => {
    window.history.replaceState(null, "", "/resultats?seasons=2025");
    servir(GROUPE);
    renderList();
    const bouton = within(screen.getByTestId("epreuves-grille")).getByRole("button", { name: "Coupe" });

    await userEvent.click(bouton);
    expect(window.location.search).toBe("?seasons=2025&ouverts=1");
    expect(push).not.toHaveBeenCalled();

    await userEvent.click(bouton);
    expect(window.location.search).toBe("?seasons=2025");
  });

  it("rouvre au retour les compétitions notées dans l'adresse", () => {
    searchParams = new URLSearchParams("ouverts=1,abc,");
    servir(GROUPE);
    renderList();

    expect(within(screen.getByTestId("epreuves-grille")).getByRole("button", { name: "Coupe" })).toHaveAttribute("aria-expanded", "true");
  });

  it.each(["?sort=name", "?seasons=2024", "?scope=all", "?name=martin"])(
    "garde les compétitions dépliées dans l'adresse reconstruite en %s",
    async (query) => {
      servir(GROUPE);
      const qc = new QueryClient();
      const tree = () => (
        <QueryClientProvider client={qc}>
          <EventList filters={{}} />
        </QueryClientProvider>
      );
      const { rerender } = render(tree());
      await userEvent.click(within(screen.getByTestId("epreuves-grille")).getByRole("button", { name: "Coupe" }));

      // What the toggles and filters do: a new URL without `ouverts`, same mounted list.
      window.history.replaceState(null, "", `/resultats${query}`);
      rerender(tree());

      expect(window.location.search).toBe(`${query}&ouverts=1`);
    },
  );
});

describe("EventList: empty-state buttons while the URL is slow to change (#2064)", () => {
  function renderPage() {
    setEvents({
      data: { pages: [{ items: [], total_events: 0, total_participations: 0 }] },
      fetchNextPage: vi.fn(),
      hasNextPage: false,
      isFetchingNextPage: false,
      isLoading: false,
    });
    push.mockClear();
    replace.mockClear();
    render(
      <>
        <ScopeToggle />
        <ResultsFilters />
        <EventList filters={{ seasons: [2026] }} availableSeasons={[2026, 2025]} />
      </>,
    );
  }
  const clubScope = () => userEvent.click(screen.getByRole("button", { name: /Membres TCN/ }));

  it("does not bring the filters cleared by « Réinitialiser » back", async () => {
    searchParams = new URLSearchParams("name=zzz&event_type=triathlon-m");
    renderPage();

    // The filter chips carry a « Réinitialiser » too: the empty state comes last.
    await userEvent.click(screen.getAllByRole("button", { name: "Réinitialiser" }).at(-1)!);
    await clubScope();

    expect(push).toHaveBeenLastCalledWith("/resultats?scope=club");
    expect(screen.getByPlaceholderText("Rechercher un athlète")).toHaveValue("");
    await new Promise((resolve) => setTimeout(resolve, 400));
    expect(replace).not.toHaveBeenCalled();
  });

  it("keeps the seasons widened by « Chercher dans toutes les saisons »", async () => {
    searchParams = new URLSearchParams("name=zzz");
    renderPage();

    await userEvent.click(screen.getByRole("button", { name: "Chercher dans toutes les saisons" }));
    await clubScope();

    expect(push).toHaveBeenLastCalledWith("/resultats?name=zzz&seasons=2026%2C2025&scope=club");
  });

  it("builds both buttons on the pending request", async () => {
    searchParams = new URLSearchParams("name=zzz");
    renderPage();

    await clubScope();
    await userEvent.click(screen.getByRole("button", { name: "Réinitialiser" }));

    expect(push).toHaveBeenLastCalledWith("/resultats?scope=club");
  });
});
