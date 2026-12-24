import { render } from "@testing-library/react";
import { describe, it, expect } from "vitest";
import Loading from "./loading";

describe("AthletePage — squelette de chargement (ETAT-2, #488)", () => {
  it("esquisse le retour, les pastilles, l'avatar, le nom, quatre tuiles et le tableau, dans PageShell", () => {
    const { container } = render(<Loading />);

    expect(container.querySelector(".mx-auto")).toBeInTheDocument();
    // Le squelette ignore le régime : il suit la grille du plus fréquent, le complet (#1874).
    const grille = container.querySelector("div.grid");
    expect(grille).not.toBeNull();
    expect(grille).toHaveClass("grid-cols-2", "lg:grid-cols-4");
    expect(grille?.querySelectorAll('[data-slot="skeleton"]').length).toBe(4);
    expect(container.querySelectorAll('[data-slot="skeleton"]').length).toBeGreaterThanOrEqual(8);
  });
});
