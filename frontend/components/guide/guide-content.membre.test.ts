import { existsSync } from "node:fs";
import path from "node:path";
import { describe, it, expect } from "vitest";
import { GUIDE_MEMBRE } from "./guide-content.membre";

const IDS_ATTENDUS = ["dashboard", "club", "resultats", "fiche-athlete", "comparaison", "ajouter", "benevolat"];
const IDS_GESTES = [
  { id: "rattachement", libelle: "« C'est moi »" },
  { id: "objectifs", libelle: "« Ajouter un objectif »" },
  { id: "recap-saison", libelle: "« Récap de la saison passée »" },
  { id: "carte-resultat", libelle: "« Ma carte résultat »" },
  { id: "reclamer-resultat", libelle: "« Ce résultat est à moi »" },
  { id: "supprimer-compte", libelle: "« Supprimer mon compte »" },
  { id: "calendrier", libelle: "« Exporter (.ics) »" },
  { id: "me-comparer", libelle: "« Me comparer »" },
  { id: "fiche-publique", libelle: "« Ma fiche publique »" },
  { id: "mes-donnees", libelle: "« Télécharger mes données (JSON) »" },
  { id: "anonymiser", libelle: "« Anonymiser mes résultats »" },
];
const IDS_DANS_L_ORDRE = [
  "dashboard", "club", "resultats", "fiche-athlete", "comparaison", "me-comparer", "ajouter", "benevolat",
  "rattachement", "objectifs", "recap-saison", "carte-resultat", "reclamer-resultat", "fiche-publique",
  "mes-donnees", "anonymiser", "supprimer-compte", "calendrier", "mots",
];

describe("GUIDE_MEMBRE", () => {
  it("expose exactement les 19 ids attendus, dans l'ordre", () => {
    expect(GUIDE_MEMBRE.map((section) => section.id)).toEqual(IDS_DANS_L_ORDRE);
  });

  it.each(IDS_ATTENDUS)("la section « %s » a des étapes, un cas d'usage et une capture", (id) => {
    const section = GUIDE_MEMBRE.find((s) => s.id === id);
    expect(section).toBeDefined();
    expect(section!.etapes.length).toBeGreaterThanOrEqual(1);
    expect(section!.casUsage.trim().length).toBeGreaterThan(0);
    expect(section!.captures.length).toBeGreaterThanOrEqual(1);
  });

  it.each(IDS_GESTES)("la section « $id » a des étapes, un cas d'usage et cite $libelle", ({ id, libelle }) => {
    const section = GUIDE_MEMBRE.find((s) => s.id === id);
    expect(section).toBeDefined();
    expect(section!.etapes.length).toBeGreaterThanOrEqual(1);
    expect(section!.casUsage.trim().length).toBeGreaterThan(0);
    expect(section!.etapes.join(" ")).toContain(libelle);
  });

  it("aucun texte ne parle de « course » ni de « coureur »", () => {
    for (const geste of IDS_GESTES) {
      const section = GUIDE_MEMBRE.find((s) => s.id === geste.id);
      const texte = [section?.titre, section?.casUsage, ...(section?.etapes ?? [])].join(" ");
      expect(texte).not.toMatch(/\bcourses?\b|coureur/i);
    }
  });

  it("chaque `captures[].src` résout vers un fichier présent sous public/", () => {
    for (const section of GUIDE_MEMBRE) {
      for (const capture of section.captures) {
        const fichier = path.join(__dirname, "..", "..", "public", capture.src);
        expect(existsSync(fichier), `${section.id} : ${capture.src}`).toBe(true);
      }
    }
  });
});

describe("GUIDE_MEMBRE home capture (#1626)", () => {
  it("shows the club home, not the old dashboard", () => {
    const [capture] = GUIDE_MEMBRE.find((s) => s.id === "dashboard")!.captures;
    expect(capture.src).toBe("/guide/membre/accueil.jpg");
    expect(capture.alt).toMatch(/dernière sortie/);
  });
});

describe("GUIDE_MEMBRE athlete page (#1041)", () => {
  it("covers the athlete search shortcut and the athlete choice", () => {
    const texte = GUIDE_MEMBRE.find((s) => s.id === "fiche-athlete")!.etapes.join(" ");
    expect(texte).toMatch(/Ctrl K/);
    expect(texte).toMatch(/« Choisir cet athlète »/);
    expect(texte).toMatch(/Mon espace/);
  });
});

describe("GUIDE_MEMBRE claim a result (#1773)", () => {
  const texte = GUIDE_MEMBRE.find((s) => s.id === "reclamer-resultat")!.etapes.join(" ");

  it("explains how to find a team result by its name", () => {
    expect(texte).toContain("« Un résultat d'équipe manque ? »");
    expect(texte).toContain("onglet « Épreuves »");
    expect(texte).toContain("« C'était mon équipe »");
  });

  it("states what the claim button reads on a relay", () => {
    expect(texte).toContain("« Je faisais partie de cette équipe »");
    expect(texte).not.toContain("ni sur un relais");
  });
});

describe("GUIDE_MEMBRE account, data and public page (#1934)", () => {
  const etapes = (id: string) => GUIDE_MEMBRE.find((s) => s.id === id)!.etapes;

  it("starts the claim section with the membership condition and request", () => {
    expect(etapes("rattachement")[0]).toMatch(/adhérent/);
    expect(etapes("rattachement").join(" ")).toContain("« Demander à rejoindre le TCN »");
  });

  it("says a goal can be shown publicly, and covers major and target event", () => {
    const texte = etapes("objectifs").join(" ");
    expect(texte).not.toContain("Vos objectifs sont privés, et");
    expect(texte).toContain("« Afficher sur ma fiche publique »");
    expect(texte).toContain("« Une épreuve cible »");
    expect(texte).toContain("« Objectif majeur de la saison »");
  });

  it("opens the public page settings from the account page (#2177)", () => {
    expect(etapes("fiche-publique")[0]).toContain("« Mon compte »");
  });

  it("covers the career export and says anonymising is irreversible", () => {
    expect(etapes("mes-donnees").join(" ")).toContain("« Télécharger toute la carrière (CSV) »");
    expect(etapes("anonymiser").join(" ")).toMatch(/définitif/);
  });
});

describe("GUIDE_MEMBRE triathlon words (#2260)", () => {
  const section = GUIDE_MEMBRE.find((s) => s.id === "mots");

  it("defines each word once, with the usual distances", () => {
    expect(section?.titre).toBe("Les mots du triathlon");
    expect(section?.casUsage).toMatch(/usuelles.*organisateur/);
    const [xs, s, m, l, ...rest] = section!.etapes;
    expect(xs).toMatch(/^XS.*400 m.*10 km.*2,5 km/);
    expect(s).toMatch(/^S .*750 m.*20 km.*5 km/);
    expect(m).toMatch(/^M .*1,5 km.*40 km.*10 km/);
    expect(l).toMatch(/^L .*3 km.*80 km.*20 km/);
    expect(rest.map((etape) => etape.split(" :")[0].split(" (")[0])).toEqual([
      "T1", "T2", "Scratch", "Catégorie", "DNF", "DNS", "DSQ",
    ]);
  });

  it("uses the words the site displays", () => {
    const texte = section!.etapes.join(" ");
    for (const mot of ["« Général »", "« Abandon »", "« Non partant »", "« Disqualifié »"]) expect(texte).toContain(mot);
  });
});
