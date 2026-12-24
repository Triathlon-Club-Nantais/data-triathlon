import { render, screen } from "@testing-library/react";
import { useEffect } from "react";
import { describe, expect, it, vi } from "vitest";
import { useQueueFocus } from "./queue-cards";

let refocus: () => void;
const expose = (callback: () => void) => (refocus = callback);

function Queue({ expose }: { expose: (callback: () => void) => void }) {
  const [ref, callback] = useQueueFocus();
  useEffect(() => expose(callback), [expose, callback]);
  return (
    <>
      <input aria-label="Ailleurs" />
      <div ref={ref} tabIndex={-1} role="group" aria-label="File">
        <button>Valider</button>
      </div>
    </>
  );
}

describe("useQueueFocus", () => {
  it("leaves the focus on a field the user moved to", () => {
    render(<Queue expose={expose} />);
    screen.getByRole("textbox").focus();
    refocus();
    expect(screen.getByRole("textbox")).toHaveFocus();
  });

  it.each(["select", "input", "textarea"])("leaves the focus on a %s inside the queue", (tag) => {
    render(<Queue expose={expose} />);
    const field = screen.getByRole("group").appendChild(document.createElement(tag));
    field.focus();
    refocus();
    expect(field).toHaveFocus();
    field.remove();
  });

  it.each(["body", "queue"])("takes the focus back from the %s without scrolling", (from) => {
    render(<Queue expose={expose} />);
    if (from === "queue") screen.getByRole("button").focus();
    const focus = vi.spyOn(screen.getByRole("group"), "focus");
    refocus();
    expect(screen.getByRole("group")).toHaveFocus();
    expect(focus).toHaveBeenCalledWith({ preventScroll: true });
  });
});
