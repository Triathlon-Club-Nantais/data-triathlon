import { describe, it, expect } from "vitest";
import type { Participation } from "@/lib/types";
import { editionKey, previousEdition } from "./previous-edition";

describe("editionKey", () => {
  const key = (name: string) => editionKey(name, "2025-06-01");

  it.each([
    "Triathlon de Exempleville",
    "12e Triathlon de Exempleville",
    "12ème édition du Triathlon de Exempleville",
    "XIIe Triathlon de Exempleville",
    "Triathlon de Exempleville 2025",
    "Triathlon de Exempleville - Édition 2025",
    "Triathlon de Exempleville (12e)",
    "Triathlon de Exempleville, XII édition",
    "TRIATHLON DE EXEMPLEVILLE édition n°12",
  ])("ramène « %s » au même nom", (name) => {
    expect(key(name)).toBe("triathlon de exempleville");
  });

  it.each([
    ["Corrida 10 km", "corrida 10 km"],
    // « #N » et « n°N » seuls numérotent aussi bien une manche qu'une édition.
    ["Triathlon de Exempleville #12", "triathlon de exempleville 12"],
    ["Triathlon 70.3 Exempleville", "triathlon 70.3 exempleville"],
    ["Triathlon du 13e arrondissement", "triathlon du 13e arrondissement"],
    ["1er Mai à Exempleville", "1er mai a exempleville"],
    ["Vie Trail", "vie trail"],
    ["Traversée 2000 m", "traversee 2000 m"],
    // Une année qui n'est pas celle de l'épreuve fait peut-être partie du nom.
    ["Trail 1914", "trail 1914"],
  ])("garde le chiffre qui fait partie de « %s »", (name, expected) => {
    expect(key(name)).toBe(expected);
  });

  it.each([
    ["1ère étape Challenge", "2e étape Challenge"],
    ["1re manche Aquathlon de Exempleville", "3e manche Aquathlon de Exempleville"],
    ["1er round Exempleville", "2e round Exempleville"],
    ["1er tour Exempleville", "2e tour Exempleville"],
    ["1re journée Exempleville", "2e journée Exempleville"],
    ["1er acte Exempleville", "2e acte Exempleville"],
    ["1re course Exempleville", "2e course Exempleville"],
    ["Exempleville course n°1", "Exempleville course n°2"],
    ["Challenge Exempleville #1", "Challenge Exempleville #3"],
    ["Challenge Exempleville étape (1re)", "Challenge Exempleville étape (2e)"],
    ["Challenge étape 1 édition 2025", "Challenge étape 2 édition 2025"],
    ["Challenge course n°1 édition 2025", "Challenge course n°2 édition 2025"],
    ["Challenge étape 2025 (1re)", "Challenge étape 2025 (2e)"],
    ["1re épreuve du Challenge", "2e épreuve du Challenge"],
    ["1er jour Challenge", "2e jour Challenge"],
  ])("ne confond pas « %s » et « %s »", (first, second) => {
    expect(key(first)).not.toBe(key(second));
  });

  it("ne rend rien quand il ne reste aucun nom", () => {
    expect(key("12e édition 2025")).toBeNull();
  });
});

function row(id: number, date: string | null, over: Partial<Participation> = {}, course: object = {}): Participation {
  return {
    id,
    status: "finisher",
    is_relay: false,
    total_time: "02:00:00",
    course: {
      id,
      name: `Triathlon de Exempleville ${date?.slice(0, 4) ?? ""}`,
      event_date: date,
      event_type: "triathlon-m",
      is_relay: false,
      ...course,
    },
    ...over,
  } as Participation;
}

describe("previousEdition", () => {
  const current = row(3, "2025-06-01");
  const before = row(2, "2024-06-02");

  it("retient l'édition antérieure la plus récente", () => {
    expect(previousEdition(current, [row(1, "2023-06-03"), current, before, row(4, "2026-06-01")])).toBe(before);
  });

  it.each([
    ["autre format", row(2, "2024-06-02", {}, { event_type: "triathlon-s" })],
    ["autre nom", row(2, "2024-06-02", {}, { name: "Triathlon de Villexemple" })],
    ["relais", row(2, "2024-06-02", { is_relay: true })],
    ["abandon", row(2, "2024-06-02", { status: "DNF" })],
    ["disqualification", row(2, "2024-06-02", { status: "DSQ" })],
    ["non partant", row(2, "2024-06-02", { status: "DNS" })],
    ["non vérifié", row(2, "2024-06-02", { is_pending_validation: true })],
    ["épreuve douteuse", row(2, "2024-06-02", {}, { is_reliable: false })],
    ["sans date", row(2, null, {}, { name: "Triathlon de Exempleville" })],
    ["distance différente", row(2, "2024-06-02", {}, { distance_km: 40 })],
  ])("ne rapproche rien : %s", (_label, candidate) => {
    const mine = _label === "distance différente" ? row(3, "2025-06-01", {}, { distance_km: 51 }) : current;
    expect(previousEdition(mine, [mine, candidate])).toBeNull();
  });

  it("ne rapproche rien sans format nommé", () => {
    const course = { event_type: "trail" };
    expect(previousEdition(row(3, "2025-06-01", {}, course), [row(2, "2024-06-02", {}, course)])).toBeNull();
  });

  it("ne rapproche rien quand l'épreuve revient dans la même année", () => {
    expect(previousEdition(current, [current, before, row(5, "2025-03-01")])).toBeNull();
  });

  it("ne choisit pas entre deux candidats de la même année", () => {
    expect(previousEdition(current, [before, row(5, "2024-09-01")])).toBeNull();
  });

  it("ne rapproche rien pour un résultat qui ne vaut pas performance", () => {
    expect(previousEdition(row(3, "2025-06-01", { status: "DNF" }), [before])).toBeNull();
    expect(previousEdition(row(3, "2025-06-01", { is_relay: true }), [before])).toBeNull();
  });
});
