import { render, screen } from "@testing-library/react";
import { describe, it, expect, vi } from "vitest";

const { notFound } = vi.hoisted(() => ({ notFound: vi.fn() }));

vi.mock("next/navigation", () => ({
  notFound: () => {
    notFound();
    throw new Error("NEXT_HTTP_ERROR_FALLBACK;404");
  },
}));

vi.mock("@/components/admin/ProfileDetail", () => ({ ProfileDetail: () => null }));

import AdminJeunePage from "./page";

describe("AdminJeunePage", () => {
  it("traite un identifiant non numérique comme une page introuvable", async () => {
    await expect(AdminJeunePage({ params: Promise.resolve({ id: "abc" }), searchParams: Promise.resolve({}) })).rejects.toThrow();
    expect(notFound).toHaveBeenCalled();
  });

  it.each([
    ["3", "Retour à l'appel", "/encadrement/jeunes/appel/3"],
    [undefined, "Retour aux jeunes", "/encadrement/jeunes"],
    ["//evil.example", "Retour aux jeunes", "/encadrement/jeunes"],
  ])("opened with ?appel=%s, goes back through « %s »", async (appel, name, href) => {
    render(await AdminJeunePage({ params: Promise.resolve({ id: "42" }), searchParams: Promise.resolve({ appel }) }));
    expect(screen.getByRole("link", { name })).toHaveAttribute("href", href);
  });
});
