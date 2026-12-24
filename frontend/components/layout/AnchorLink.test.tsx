import type { ComponentProps } from "react";
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AnchorLink } from "./AnchorLink";

vi.mock("next/link", () => ({
  default: (props: ComponentProps<"a">) => <a data-next-link {...props} />,
}));

describe("AnchorLink", () => {
  it("goes through next/link, a native anchor breaking the Back button", () => {
    render(<AnchorLink href="#cible">Aller</AnchorLink>);
    expect(screen.getByRole("link", { name: "Aller" })).toHaveAttribute("data-next-link");
  });

  it("moves the focus to the target, as a native anchor does", async () => {
    render(
      <>
        <AnchorLink href="#cible">Aller</AnchorLink>
        <section id="cible">Section</section>
      </>,
    );
    await userEvent.click(screen.getByRole("link", { name: "Aller" }));
    expect(document.getElementById("cible")).toHaveFocus();
  });

  it("leaves the focus alone when the link is opened elsewhere", async () => {
    const user = userEvent.setup();
    render(
      <>
        <AnchorLink href="#cible">Aller</AnchorLink>
        <section id="cible">Section</section>
      </>,
    );
    await user.keyboard("{Control>}");
    await user.click(screen.getByRole("link", { name: "Aller" }));
    expect(document.getElementById("cible")).not.toHaveFocus();
  });
});
