import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

/** Une seule version de Node, celle de `.nvmrc` (#1937). */
describe("Node.js version", () => {
  const read = (file: string) =>
    readFileSync(path.join(__dirname, file), "utf8");
  const major = read(".nvmrc").trim();

  it("is the one declared in engines and in the lockfile", () => {
    for (const manifest of [
      JSON.parse(read("package.json")),
      JSON.parse(read("package-lock.json")).packages[""],
    ]) {
      expect(manifest.engines.node).toBe(`${major}.x`);
    }
  });

  it("is the one of the Docker image", () => {
    const images = [...read("Dockerfile").matchAll(/^FROM node:(\d+)/gm)];
    expect(images.map((match) => match[1])).toEqual([major, major, major]);
  });

  it("is read from .nvmrc by the workflows", () => {
    for (const workflow of ["ci.yml", "deploy.yml"]) {
      const source = read(`../.github/workflows/${workflow}`);
      expect(source).not.toMatch(/node-version:/);
      expect(source).toContain("node-version-file: frontend/.nvmrc");
    }
  });
});
