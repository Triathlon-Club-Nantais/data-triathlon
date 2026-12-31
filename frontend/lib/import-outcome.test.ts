import { describe, expect, it } from "vitest";
import { estDoublon } from "@/lib/import-outcome";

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
