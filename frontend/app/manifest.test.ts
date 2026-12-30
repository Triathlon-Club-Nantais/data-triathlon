import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import manifest from "./manifest";

const FRONTEND_ROOT = join(__dirname, "..");
const designToken = (name: string) =>
  readFileSync(join(__dirname, "globals.css"), "utf8").match(new RegExp(`--${name}:\\s*(#[0-9a-fA-F]{6})`))?.[1];
/** Width and height read from the PNG IHDR header. */
const pngSize = (path: string) => {
  const png = readFileSync(join(FRONTEND_ROOT, path));
  return `${png.readUInt32BE(16)}x${png.readUInt32BE(20)}`;
};

describe("manifest (#1962)", () => {
  it("installs as a standalone app, in the design token colours", () => {
    expect(manifest()).toMatchObject({
      display: "standalone",
      start_url: "/",
      theme_color: designToken("tcn-orange"),
      background_color: designToken("tcn-paper"),
    });
  });

  it("déclare des icônes présentes, à la taille annoncée, dont une maskable", () => {
    const icons = manifest().icons!;
    for (const icon of icons) expect(pngSize(join("public", icon.src))).toBe(icon.sizes);
    expect(icons.map((i) => i.sizes)).toEqual(expect.arrayContaining(["192x192", "512x512"]));
    expect(icons.some((i) => i.purpose === "maskable")).toBe(true);
    expect(pngSize("app/apple-icon.png")).toBe("180x180");
  });
});
