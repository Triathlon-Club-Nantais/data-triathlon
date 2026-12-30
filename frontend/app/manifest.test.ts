import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import manifest from "./manifest";

const FRONT = join(__dirname, "..");
const jeton = (nom: string) =>
  readFileSync(join(__dirname, "globals.css"), "utf8").match(new RegExp(`--${nom}:\\s*(#[0-9a-fA-F]{6})`))?.[1];
/** Largeur et hauteur lues dans l'en-tête IHDR du PNG. */
const dimensions = (chemin: string) => {
  const png = readFileSync(join(FRONT, chemin));
  return `${png.readUInt32BE(16)}x${png.readUInt32BE(20)}`;
};

describe("manifest (#1962)", () => {
  it("s'installe en application autonome, aux couleurs des jetons du design", () => {
    expect(manifest()).toMatchObject({
      display: "standalone",
      start_url: "/",
      theme_color: jeton("tcn-orange"),
      background_color: jeton("tcn-paper"),
    });
  });

  it("déclare des icônes présentes, à la taille annoncée, dont une maskable", () => {
    const icones = manifest().icons!;
    for (const icone of icones) expect(dimensions(join("public", icone.src))).toBe(icone.sizes);
    expect(icones.map((i) => i.sizes)).toEqual(expect.arrayContaining(["192x192", "512x512"]));
    expect(icones.some((i) => i.purpose === "maskable")).toBe(true);
    expect(dimensions("app/apple-icon.png")).toBe("180x180");
  });
});
