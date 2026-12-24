import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Dialog, DialogContent, DialogFooter, DialogTitle } from "./dialog";

describe("Dialog", () => {
  it("gives its close and footer buttons 44 px below sm (#2077)", () => {
    render(
      <Dialog open>
        <DialogContent>
          <DialogTitle>Titre</DialogTitle>
          <DialogFooter data-testid="footer">
            <button>Valider</button>
          </DialogFooter>
        </DialogContent>
      </Dialog>,
    );

    expect(screen.getByRole("button", { name: "Fermer" })).toHaveClass("max-sm:size-11");
    expect(screen.getByTestId("footer")).toHaveClass("max-sm:*:min-h-11");
  });
});
