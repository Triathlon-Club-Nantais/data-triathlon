import { render, screen } from "@testing-library/react";
import { describe, it, expect, vi } from "vitest";

const { notFound } = vi.hoisted(() => ({ notFound: vi.fn() }));

vi.mock("next/navigation", () => ({
  notFound: () => {
    notFound();
    throw new Error("NEXT_HTTP_ERROR_FALLBACK;404");
  },
}));

vi.mock("@/components/admin/jeunes/AppelPresence", () => ({
  AppelPresence: ({ retourProfil }: { retourProfil?: string }) => <p>profil: {retourProfil ?? "aucun"}</p>,
}));

import AdminJeuneAppelPage from "./page";

describe("AdminJeuneAppelPage", () => {
  it("traite un identifiant non numérique comme une page introuvable", async () => {
    await expect(
      AdminJeuneAppelPage({ params: Promise.resolve({ id: "abc" }), searchParams: Promise.resolve({}) }),
    ).rejects.toThrow();
    expect(notFound).toHaveBeenCalled();
  });

  it.each<[string | string[] | undefined, string]>([
    ["7", "7"],
    [undefined, "aucun"],
    ["//evil.example", "aucun"],
    ["7/../../admin", "aucun"],
    [["7", "8"], "aucun"],
  ])("opened with ?profil=%s, only passes on a numeric id", async (profil, expected) => {
    render(
      await AdminJeuneAppelPage({ params: Promise.resolve({ id: "3" }), searchParams: Promise.resolve({ profil }) }),
    );
    expect(screen.getByText(`profil: ${expected}`)).toBeInTheDocument();
  });
});
