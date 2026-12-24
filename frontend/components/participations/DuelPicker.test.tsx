import { describe, it, expect, vi, beforeEach } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { DuelPicker } from "./DuelPicker";

const getCourse = vi.fn();
vi.mock("@/lib/api/client", () => ({
  apiClient: { getCourse: (...args: unknown[]) => getCourse(...args) },
}));
vi.mock("next/navigation", () => ({ usePathname: () => "/courses/3/participations/42" }));
// jsdom ne navigue pas. Comme Next, `onNavigate` ne part pas pour un clic modifié.
vi.mock("next/link", () => ({
  default: ({ children, href, onClick, onNavigate }: React.ComponentProps<"a"> & { onNavigate?: () => void }) => (
    <a
      href={String(href)}
      onClick={(event) => {
        event.preventDefault();
        onClick?.(event);
        if (!event.ctrlKey) onNavigate?.();
      }}
    >
      {children}
    </a>
  ),
}));

const row = (id: number, prenom: string, nom: string, over: object = {}) => ({
  id,
  athlete: { id, prenom, nom },
  course: { id: 3, is_relay: false },
  status: "finisher",
  is_relay: false,
  is_pending_validation: false,
  rank_overall: id,
  total_time: "02:00:00",
  ...over,
});

type Props = Partial<React.ComponentProps<typeof DuelPicker>>;
const renderPicker = (initial: Props = {}) => {
  const client = new QueryClient();
  const ui = (props: Props) => (
    <QueryClientProvider client={client}>
      <DuelPicker courseId={3} participationId={42} {...props} />
    </QueryClientProvider>
  );
  const view = render(ui(initial));
  return { ...view, update: (props: Props) => view.rerender(ui(props)) };
};
const search = () => userEvent.type(screen.getByRole("searchbox"), "dur");

beforeEach(() => vi.clearAllMocks());

describe("DuelPicker (#1959)", () => {
  it("propose les seuls arrivants nommés du classement, sans les lignes en attente", async () => {
    getCourse.mockResolvedValue({
      total: 6,
      participations: [
        row(1, "Camille", "Durand"),
        row(42, "Alix", "Durant"),
        row(2, "", "Anonyme 3-d12"),
        row(3, "", "?DOSSARD #9998"),
        row(4, "Sacha", "Durieux", { status: "DNF" }),
        row(5, "Lou", "Duroc", { is_relay: true }),
      ],
      pending_participations: [row(6, "Noa", "Durif", { is_pending_validation: true })],
    });
    renderPicker();
    await search();

    const lien = await screen.findByRole("link", { name: /Camille Durand/ });
    expect(lien).toHaveAttribute("href", "/courses/3/participations/42?vs=1");
    expect(screen.getAllByRole("link")).toHaveLength(1);
    expect(getCourse).toHaveBeenCalledWith(3, { q: "dur", page_size: 20 });
  });

  it("n'interroge rien sous deux caractères", async () => {
    renderPicker();
    await userEvent.type(screen.getByRole("searchbox"), "d");
    expect(getCourse).not.toHaveBeenCalled();
  });

  it("n'affirme pas l'absence sans réponse", async () => {
    getCourse.mockReturnValue(new Promise(() => {}));
    renderPicker();
    await search();
    await vi.waitFor(() => expect(getCourse).toHaveBeenCalled());
    expect(screen.queryByText(/Aucun athlète/)).not.toBeInTheDocument();
  });

  it("annonce la recherche, le chargement puis le résultat dans une seule région", async () => {
    getCourse.mockResolvedValue({ total: 1, participations: [row(1, "Camille", "Durand")] });
    const { update } = renderPicker();
    const region = screen.getByRole("status");
    expect(region).toBeEmptyDOMElement();

    await search();
    await vi.waitFor(() => expect(region).toHaveTextContent("1 proposition(s)."));

    await userEvent.click(screen.getByRole("link", { name: /Camille Durand/ }));
    expect(region).toHaveTextContent("Chargement de la comparaison…");
    expect(screen.getByRole("searchbox")).toHaveFocus();

    update({ vs: "1", selected: 1, outcome: "Comparaison avec Camille Durand affichée." });
    expect(screen.getByRole("status")).toBe(region);
    expect(region).toHaveTextContent("Comparaison avec Camille Durand affichée.");

    update({ vs: "2", outcome: "La comparaison avec cet athlète n'est pas disponible." });
    expect(region).toHaveTextContent("n'est pas disponible");
  });

  it("n'annonce aucun chargement quand l'adresse ne va pas changer", async () => {
    getCourse.mockResolvedValue({ total: 1, participations: [row(1, "Camille", "Durand")] });
    const outcome = "La comparaison avec cet athlète n'est pas disponible.";
    const { update } = renderPicker();
    await search();
    const lien = await screen.findByRole("link", { name: /Camille Durand/ });

    const user = userEvent.setup();
    await user.keyboard("{Control>}");
    await user.click(lien);
    await user.keyboard("{/Control}");
    expect(screen.getByRole("status")).toHaveTextContent("1 proposition(s).");

    update({ vs: "1", outcome });
    await user.click(lien);
    expect(screen.getByRole("status")).toHaveTextContent(outcome);
  });

  it("rend le focus au champ quand la comparaison est retirée", async () => {
    renderPicker({ vs: "1", selected: 1 });
    await userEvent.click(screen.getByRole("link", { name: "Retirer la comparaison" }));
    expect(screen.getByRole("searchbox")).toHaveFocus();
  });

  it("n'affirme pas l'absence quand la réponse est tronquée", async () => {
    getCourse.mockResolvedValue({ total: 45, participations: [row(2, "", "Anonyme 3-d12")] });
    renderPicker();
    await search();

    expect(await screen.findAllByText("Trop de réponses : précisez la recherche.")).not.toHaveLength(0);
    expect(screen.queryByText(/Aucun athlète/)).not.toBeInTheDocument();
  });
});
