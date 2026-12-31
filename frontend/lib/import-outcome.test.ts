import { describe, expect, it } from "vitest";
import { estDoublon, estSansResultat } from "@/lib/import-outcome";

const inchange = {
  phase: "done" as const,
  failures: [],
  passiveSources: [],
  cached: false,
  imported: 0,
  updated: 0,
  skipped: 0,
  courses: [{ id: 1, name: "Triathlon", event_type: "triathlon-m" }],
};

describe("estDoublon (#2280)", () => {
  it("annonce déjà enregistré un import qui ne change rien", () => {
    expect(estDoublon(inchange)).toBe(true);
  });

  it.each([
    ["un ajout", { imported: 1 }],
    ["une mise à jour", { updated: 1 }],
    ["un échec", { failures: [{ heat_slug: "s1", reason: "timeout" }] }],
    ["une source à signaler", { passiveSources: [{ message: "Fusionnée." }] }],
    ["une fin en erreur", { phase: "error" as const }],
    ["aucune épreuve en base", { courses: [] }],
  ])("garde le message actuel avec %s", (_cas, ecart) => {
    expect(estDoublon({ ...inchange, ...ecart } as Parameters<typeof estDoublon>[0])).toBe(false);
  });
});

describe("estSansResultat (#2293)", () => {
  const rien = { ...inchange, courses: [] };

  it("flags a finished import that stored nothing and knows no race", () => {
    expect(estSansResultat(rien)).toBe(true);
  });

  it.each([
    ["un ajout", { imported: 1 }],
    ["une mise à jour", { updated: 1 }],
    ["une ligne ignorée", { skipped: 1 }],
    ["un cache", { cached: true }],
    ["une épreuve en base", { courses: inchange.courses }],
    ["un échec", { failures: [{ heat_slug: "s1", reason: "timeout" }] }],
    ["une source à signaler", { passiveSources: [{ message: "Fusionnée." }] }],
    ["une fin en erreur", { phase: "error" as const }],
  ])("garde le message actuel avec %s", (_cas, ecart) => {
    expect(estSansResultat({ ...rien, ...ecart } as Parameters<typeof estSansResultat>[0])).toBe(false);
  });
});
