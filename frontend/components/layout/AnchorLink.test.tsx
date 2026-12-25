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

  it("scrolls again to a target of the current page, which next/link does not", async () => {
    const scroll = vi.fn();
    Element.prototype.scrollIntoView = scroll;
    render(
      <>
        <AnchorLink href="#cible">Aller</AnchorLink>
        <section id="cible">Section</section>
      </>,
    );
    const link = screen.getByRole("link", { name: "Aller" });
    history.replaceState(null, "", "#cible");
    await userEvent.click(link);
    expect(scroll).toHaveBeenCalledOnce();
    // The page dropped the anchor from the address after scrolling.
    history.replaceState(null, "", "/");
    await userEvent.click(link);
    expect(scroll).toHaveBeenCalledTimes(2);
  });

  it("leaves the scroll to next/link when the query changes", async () => {
    const scroll = vi.fn();
    Element.prototype.scrollIntoView = scroll;
    render(
      <>
        <AnchorLink href="?club=x#cible">Aller</AnchorLink>
        <section id="cible">Section</section>
      </>,
    );
    await userEvent.click(screen.getByRole("link", { name: "Aller" }));
    expect(document.getElementById("cible")).toHaveFocus();
    expect(scroll).not.toHaveBeenCalled();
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
