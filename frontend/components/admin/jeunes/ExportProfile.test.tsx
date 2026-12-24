import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ExportProfile } from "./ExportProfile";

describe("ExportProfile", () => {
  it("downloads the profile and asks to reread free text before sending it", () => {
    render(<ExportProfile profileId={7} />);

    const lien = screen.getByRole("link", { name: "Exporter le profil (JSON)" });
    expect(lien).toHaveAttribute("href", "/api/v1/admin/profiles/7/export");
    // `download` : le garde de saisie laisse passer le clic et la page reste.
    expect(lien).toHaveAttribute("download");
    expect(lien).toHaveAccessibleDescription(/relisez les notes et le journal/);
  });
});
