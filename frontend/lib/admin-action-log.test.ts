import { describe, it, expect } from "vitest";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { actionLabel, actorLabel, detailLines, formatPayload } from "./admin-action-log";

describe("actionLabel", () => {
  it("traduit un geste connu", () => {
    expect(actionLabel("course.delete")).toBe("Suppression d'une épreuve");
  });

  it("retombe sur le code brut pour un geste inconnu", () => {
    expect(actionLabel("future.action")).toBe("future.action");
  });
});

describe("formatPayload", () => {
  it("rend un tableau vide pour un payload absent", () => {
    expect(formatPayload(null)).toEqual([]);
  });

  it("traduit les clés connues, garde la clé brute pour une clé inconnue", () => {
    const lignes = formatPayload({ participations_deleted: 5, cle_inconnue: "x" });

    expect(lignes).toContainEqual({ label: "Résultats détruits", value: "5" });
    expect(lignes).toContainEqual({ label: "cle_inconnue", value: "x" });
  });

  it("translates feedback status values in a before/after diff", () => {
    expect(
      formatPayload({ before: { status: "nouveau" }, after: { status: "en_cours" } }),
    ).toEqual([{ label: "Statut", value: "Nouveau → En cours" }]);
  });

  it("labels `name` without assuming a race: groups and roles carry it too", () => {
    expect(formatPayload({ slug: "officiels", name: "Officiels" })).toContainEqual({
      label: "Nom",
      value: "Officiels",
    });
  });

  it("rend un diff champ par champ pour before/after objets, sans les champs inchangés", () => {
    const lignes = formatPayload({
      before: { nom: "Dupont", club: "TCN" },
      after: { nom: "Dupond", club: "TCN" },
    });

    expect(lignes).toEqual([{ label: "Nom", value: "Dupont → Dupond" }]);
  });

  it("rend un diff simple pour before/after scalaires", () => {
    const lignes = formatPayload({ before: null, after: true, notes: "vérifié à la main" });

    expect(lignes).toContainEqual({ label: "Modification", value: "— → oui" });
    expect(lignes).toContainEqual({ label: "Note", value: "vérifié à la main" });
  });

  it("aplatit un objet imbriqué en une ligne lisible, clés traduites", () => {
    const lignes = formatPayload({
      absorbed: { name: "Triathlon d'Ancenis", event_date: "2026-05-01" },
    });

    expect(lignes).toEqual([
      {
        label: "Épreuve absorbée",
        value: "Nom : Triathlon d'Ancenis, Date : 2026-05-01",
      },
    ]);
  });

  it("rend une ligne par résultat perdu, équipiers séparés et statut traduit (#1897)", () => {
    expect(
      formatPayload({
        manual_entries: [
          { bib_number: "45", nom: "A", status: "DNF" },
          { bib_number: null, nom: "B", status: "finisher" },
        ],
        composed_relays: [{ bib_number: "9", teammates: [{ nom: "C", prenom: "D" }, { nom: "E", prenom: "F" }] }],
      }),
    ).toEqual([
      { label: "Saisies manuelles perdues", value: "Dossard : 45, Nom : A, Statut : Abandon" },
      { label: "Saisies manuelles perdues", value: "Dossard : —, Nom : B, Statut : Arrivé" },
      {
        label: "Relais composés à la main perdus",
        value: "Dossard : 9, Équipiers : 2 (Nom : C, Prénom : D ; Nom : E, Prénom : F)",
      },
    ]);
  });

  it("rend oui/non pour un booléen, un tiret pour null", () => {
    const lignes = formatPayload({ is_relay: false, source_added: null });

    expect(lignes).toContainEqual({ label: "Relais", value: "non" });
    expect(lignes).toContainEqual({ label: "Source ajoutée", value: "—" });
  });

  it("rend un tableau comme un décompte suivi des valeurs, jamais un CSV nu", () => {
    const lignes = formatPayload({ athletes_purged: [12, 43, 88] });

    expect(lignes).toContainEqual({ label: "Fiches athlète purgées", value: "3 (12, 43, 88)" });
  });

  it("rend un tableau vide comme « aucun »", () => {
    const lignes = formatPayload({ athletes_purged: [] });

    expect(lignes).toContainEqual({ label: "Fiches athlète purgées", value: "aucun" });
  });
});

describe("catalogue coverage (#1043)", () => {
  function codesEmis(dossier: string): string[] {
    return readdirSync(dossier).flatMap((nom) => {
      const chemin = join(dossier, nom);
      if (statSync(chemin).isDirectory()) return codesEmis(chemin);
      if (!nom.endsWith(".py")) return [];
      const source = readFileSync(chemin, "utf8");
      return [...source.matchAll(/(?:action=|_ACTION = )"([a-z_.]+)"/g)].map((m) => m[1]);
    });
  }

  it("translates every action code the backend records", () => {
    const codes = [...new Set(codesEmis(join(__dirname, "..", "..", "backend", "app")))];
    expect(codes.length).toBeGreaterThan(20);
    expect(codes.filter((code) => actionLabel(code) === code)).toEqual([]);
  });

  it("translates the member e-mail import counters (#1334)", () => {
    const lignes = formatPayload({ added: 2, removed: 1, unchanged: 3, ignored: 4 });

    expect(lignes).toEqual([
      { label: "Adresses ajoutées", value: "2" },
      { label: "Adresses retirées", value: "1" },
      { label: "Adresses inchangées", value: "3" },
      { label: "Lignes ignorées", value: "4" },
    ]);
  });

  it("translates an account deletion and its origin, never the raw code (#1326)", () => {
    expect(actionLabel("account.delete")).toBe("Suppression d'un compte");
    expect(formatPayload({ origin: "request" })).toEqual([
      { label: "Origine", value: "à la demande de son titulaire" },
    ]);
    expect(formatPayload({ origin: "inactivity" })).toEqual([
      { label: "Origine", value: "5 ans sans activité" },
    ]);
    expect(formatPayload({ origin: "operator" })).toEqual([
      { label: "Origine", value: "par l'exploitant, données du club passées au compte système" },
    ]);
    expect(formatPayload({ entra_oids: ["oid-1"] })).toEqual([
      { label: "Identifiants Microsoft Entra à effacer", value: "1 (oid-1)" },
    ]);
  });

  it("names the system, not the volunteers' shared account, as author of an account deletion (#1326)", () => {
    expect(actorLabel({ action: "account.delete", user_name: "Bénévoles (accès partagé)" })).toBe("Système");
    expect(actorLabel({ action: "course.delete", user_name: "Jean Dupont" })).toBe("Jean Dupont");
  });

  it("translates the season, volunteering and source payload keys", () => {
    const lignes = formatPayload({ season: 2026, action_id: 4, url: "https://x", provider: "klikego" });

    expect(lignes.map((l) => l.label)).toEqual(["Saison", "Déclaration de bénévolat", "URL", "Fournisseur"]);
  });
});

describe("access-rights gestures (#935)", () => {
  it("translates the role, group, allow-list and session payload keys", () => {
    const lignes = formatPayload({
      slug: "archivist", permissions: ["quality:override"], role: "lecteur", email: "a@b.fr",
      sessions: 3, accounts: 2, created: true,
    });

    // « Identifiant » : le mot des formulaires de rôle et de groupe, jamais
    // « Code », qui se lirait comme le code d'accès du site (revue UI/UX).
    expect(lignes.map((l) => l.label)).toEqual([
      "Identifiant", "Pouvoirs", "Rôle", "Adresse", "Sessions fermées", "Comptes touchés",
      "Nouvelle attribution",
    ]);
  });

  it("translates the scope of a session revocation, never the raw « all »", () => {
    expect(formatPayload({ scope: "all" })).toEqual([{ label: "Portée", value: "tous les comptes" }]);
    expect(formatPayload({ scope: "a@b.fr" })).toEqual([{ label: "Portée", value: "a@b.fr" }]);
  });

  it("uses the screens' own words for these gestures", () => {
    expect(actionLabel("pending_provider.handle")).toBe("Traitement d'un chronométreur signalé");
    expect(actionLabel("allowed_email.add")).toBe("Ajout d'une adresse préinscrite");
    expect(actionLabel("sessions.revoke")).toBe("Fermeture de sessions");
  });

  it("names a pending provider entry without payload", () => {
    expect(detailLines({ entity_type: "pending_provider", entity_id: 7, payload: null })).toEqual([
      { label: "Chronométreur signalé", value: "n° 7" },
    ]);
  });
});

describe("links and target entity (#1043)", () => {
  it("links athlete and course ids to their public pages", () => {
    const lignes = formatPayload({ from_athlete_id: 55749, course_id: 12 });

    expect(lignes).toContainEqual({ label: "Depuis l'athlète", value: "55749", href: "/athletes/55749" });
    expect(lignes).toContainEqual({ label: "Épreuve", value: "12", href: "/courses/12" });
  });

  it("names the target entity when the payload is empty", () => {
    expect(detailLines({ entity_type: "club_alias", entity_id: 3, payload: null })).toEqual([
      { label: "Variante de club", value: "n° 3" },
    ]);
    expect(detailLines({ entity_type: "athlete", entity_id: 9, payload: null })).toEqual([
      { label: "Athlète", value: "9", href: "/athletes/9" },
    ]);
  });

  it("names no target for a single-instance setting", () => {
    for (const entity_type of ["site_access_config", "benevole_access_config"]) {
      expect(detailLines({ entity_type, entity_id: 1, payload: null })).toEqual([]);
      expect(detailLines({ entity_type, entity_id: 1, payload: { sessions: 4 } })).toEqual([
        { label: "Sessions fermées", value: "4" },
      ]);
    }
  });

  it("opens on the target entity when the payload does not link to it", () => {
    expect(
      detailLines({ entity_type: "course", entity_id: 12, payload: { before: null, after: true } }),
    ).toEqual([
      { label: "Épreuve", value: "12", href: "/courses/12" },
      { label: "Modification", value: "— → oui" },
    ]);
    expect(detailLines({ entity_type: "feedback", entity_id: 8, payload: { status: "en_cours" } })[0]).toEqual({
      label: "Retour utilisateur",
      value: "n° 8",
    });
  });

  it("does not repeat a target the payload already links to", () => {
    const lignes = detailLines({
      entity_type: "athlete", entity_id: 9, payload: { athlete_id_a: 9, athlete_id_b: 14 },
    });
    expect(lignes).toEqual([
      { label: "Première fiche", value: "9", href: "/athletes/9" },
      { label: "Seconde fiche", value: "14", href: "/athletes/14" },
    ]);
    // The entity id of a duplicate pair is only its first race.
    expect(
      detailLines({ entity_type: "course_duplicate", entity_id: 3, payload: { course_id_a: 3, course_id_b: 4 } }),
    ).toHaveLength(2);
  });

  it("does not link to a deleted race", () => {
    expect(
      detailLines({ action: "course.delete", entity_type: "course", entity_id: 5, payload: { name: "Tri" } })[0],
    ).toEqual({ label: "Épreuve", value: "n° 5" });
  });

  it("names no target for a gesture on the whole base, logged with id 0", () => {
    expect(detailLines({ entity_type: "sessions", entity_id: 0, payload: { sessions: 4 } })).toEqual([
      { label: "Sessions fermées", value: "4" },
    ]);
  });

  it("shows a season as a year, not as a number", () => {
    expect(detailLines({ entity_type: "member_emails_season", entity_id: 2026, payload: { added: 2 } })[0]).toEqual({
      label: "Adresses d'adhérents de la saison",
      value: "2026",
    });
  });

  it("translates the request keys", () => {
    expect(formatPayload({ claim_id: 1, request_id: 2 }).map((l) => l.label)).toEqual([
      "Demande",
      "Demande d'adhésion",
    ]);
  });
});
