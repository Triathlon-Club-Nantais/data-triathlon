import { afterEach, describe, expect, it, vi } from "vitest";
import { createEvent, fireEvent, render, screen } from "@testing-library/react";
import { BackLink } from "./BackLink";

const traverseTo = vi.fn(() => ({ committed: Promise.resolve(), finished: Promise.resolve() }));

/** History entries as the Navigation API lists them; the last one is the current page. */
function visit(...paths: string[]) {
  const entries = paths.map((path, index) => ({ key: `k${index}`, index, url: new URL(path, window.location.origin).href }));
  vi.stubGlobal("navigation", { entries: () => entries, currentEntry: entries.at(-1), traverseTo });
}

/** Clicks the link and tells whether it took over the default navigation. */
function click(init: MouseEventInit = {}) {
  const link = screen.getByRole("link", { name: "Résultats" });
  let intercepted = false;
  // Read before `next/link` runs, then keep jsdom from navigating.
  const event = createEvent.click(link, { button: 0, ...init });
  link.parentElement!.addEventListener("click", (e) => {
    intercepted = traverseTo.mock.calls.length > 0;
    e.preventDefault();
  }, { once: true });
  fireEvent(link, event);
  return intercepted;
}

describe("BackLink", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    traverseTo.mockClear();
  });

  it("goes back to the latest visit of the parent, with its filters", () => {
    visit("/resultats?seasons=2024", "/resultats?seasons=2025", "/courses/42", "/courses/42?page=2");
    render(<BackLink href="/resultats" label="Résultats" />);

    expect(click()).toBe(true);
    expect(traverseTo).toHaveBeenCalledExactlyOnceWith("k1");
  });

  it("stays put when the click was already held upstream (#2050)", () => {
    visit("/resultats?seasons=2025", "/courses/42");
    render(<BackLink href="/resultats" label="Résultats" />);
    const hold = (e: Event) => e.preventDefault();
    window.addEventListener("click", hold, true);

    fireEvent.click(screen.getByRole("link", { name: "Résultats" }));
    window.removeEventListener("click", hold, true);

    expect(traverseTo).not.toHaveBeenCalled();
  });

  it("keeps a real href, untouched by the history", () => {
    visit("/resultats?seasons=2025", "/courses/42");
    render(<BackLink href="/resultats" label="Résultats" />);
    expect(screen.getByRole("link", { name: "Résultats" })).toHaveAttribute("href", "/resultats");
    expect(screen.getByRole("link", { name: "Résultats" })).toHaveClass("max-sm:min-h-11");
  });

  it.each([
    ["a shared link opened directly", ["/courses/42"]],
    ["another page of the same section", ["/resultats/autre", "/courses/42"]],
  ])("follows its href after %s", (_case, paths) => {
    visit(...paths);
    render(<BackLink href="/resultats" label="Résultats" />);
    expect(click()).toBe(false);
  });

  it("ignores an entry ahead of the current page", () => {
    visit("/courses/42", "/resultats?seasons=2025");
    const nav = window.navigation;
    vi.stubGlobal("navigation", { ...nav, currentEntry: nav.entries()[0] });
    render(<BackLink href="/resultats" label="Résultats" />);
    expect(click()).toBe(false);
  });

  it.each([{ ctrlKey: true }, { metaKey: true }, { shiftKey: true }, { altKey: true }])(
    "leaves a modified click to the browser: %o",
    (init) => {
      visit("/resultats?seasons=2025", "/courses/42");
      render(<BackLink href="/resultats" label="Résultats" />);
      expect(click(init)).toBe(false);
    },
  );

  it("follows its href without the Navigation API", () => {
    vi.stubGlobal("navigation", undefined);
    render(<BackLink href="/resultats" label="Résultats" />);
    expect(click()).toBe(false);
  });
});
