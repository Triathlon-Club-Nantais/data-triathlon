import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ExportProfile } from "./ExportProfile";

describe("ExportProfile", () => {
  it("downloads the profile and asks to reread free text before sending it", () => {
    render(<ExportProfile profileId={7} sessionsWithNote={[]} />);

    const lien = screen.getByRole("link", { name: "Exporter le profil (JSON)" });
    expect(lien).toHaveAttribute("href", "/api/v1/admin/profiles/7/export");
    // `download` : le garde de saisie laisse passer le clic et la page reste.
    expect(lien).toHaveAttribute("download");
    expect(lien).toHaveAccessibleDescription(/relisez les notes et le journal/);
    expect(screen.queryByRole("list")).not.toBeInTheDocument();
  });

  it("links to each session whose note a coach has to reread", () => {
    render(<ExportProfile profileId={7} sessionsWithNote={[{ id: 3, date: "2026-10-03", start_time: "09:30:00" }]} />);

    expect(screen.getByRole("link", { name: /Séance du .*2026, 09:30$/ })).toHaveAttribute(
      "href",
      "/encadrement/jeunes/appel/3?profil=7",
    );
  });
});
