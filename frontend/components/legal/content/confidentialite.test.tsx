import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { ANALYTICS_CONSENT_COOKIE, RETOUR_CONNEXION_KEY } from "@/lib/constants";
import { NAV_WIDTH_COOKIE } from "@/lib/nav-cookies";
import { LegalPage } from "../LegalPage";
import { PRIVACY_POLICY } from "./confidentialite";

function rendre() {
  render(<LegalPage document={PRIVACY_POLICY} />);
  return document.body.textContent ?? "";
}

function rubrique(title: RegExp) {
  return screen.getByRole("heading", { level: 2, name: title });
}

describe("Politique de confidentialité (#333)", () => {
  beforeEach(() => {
    vi.stubEnv("NEXT_PUBLIC_POSTHOG_PROJECT_TOKEN", "test-token");
    vi.stubEnv("NEXT_PUBLIC_POSTHOG_HOST", "https://eu.posthog.com");
  });

  it("porte les rubriques exigées par l'issue", () => {
    rendre();
    rubrique(/responsable/i);
    rubrique(/données/i);
    rubrique(/pourquoi/i);
    rubrique(/combien de temps/i);
    rubrique(/qui y a accès/i);
    rubrique(/vos droits/i);
    rubrique(/cnil/i);
    rubrique(/cookies/i);
  });

  it("nomme les données collectées et leur provenance", () => {
    const texte = rendre();
    for (const donnee of ["nom", "prénom", "sexe", "catégorie d'âge", "club", "temps", "classement"]) {
      expect(texte).toContain(donnee);
    }
    for (const chronometreur of [
      "Klikego",
      "Breizh Chrono",
      "TimePulse",
      "Sportinnovation",
      "ProLiveSport",
      "Chronoplace",
      "Wiclax",
      "RaceResult",
      "T2Area",
      "Competitor",
      "ok-time",
      "runnerbreizh",
      "Sporthive",
      "chronoweb",
      "nextrun",
    ]) {
      expect(texte).toContain(chronometreur);
    }
    expect(texte).toMatch(/liste de liens/i);
    expect(texte).not.toMatch(/import de fichiers/i);
    expect(texte).toMatch(/saisie manuelle/i);
    expect(texte).toMatch(/école de triathlon/i);
  });

  it("annonce la base légale retenue par la décision #332", () => {
    expect(rendre()).toMatch(/intérêt légitime/i);
  });

  it("donne les durées de conservation de la décision #332", () => {
    const texte = rendre();
    expect(texte).toMatch(/tant que le service existe/i);
    expect(texte).toMatch(/12 mois/);
    expect(texte).toMatch(/90 jours/);
  });

  it("annonce la durée de conservation des demandes d'adhésion", () => {
    const texte = rendre();
    expect(texte).toMatch(/Demandes d'adhésion/);
    expect(texte).toMatch(/6 mois sans décision/);
  });

  it("liste les sous-traitants et signale les transferts hors Union européenne", () => {
    const texte = rendre();
    for (const prestataire of ["Vercel", "Render", "Microsoft", "Supabase", "GitHub", "PostHog"]) {
      expect(texte).toContain(prestataire);
    }
    expect(texte).toMatch(/hors de l'Union européenne/i);
  });

  it("annonce l'anonymisation et le formulaire de retrait (#334)", () => {
    const texte = rendre();
    expect(texte).toMatch(/rendus anonymes/);
    expect(texte).toMatch(/« Retrait de mes données »/);
    expect(texte).toMatch(/empreinte/);
  });

  it("dit comment exercer ses droits, opposition comprise", () => {
    const texte = rendre();
    expect(texte).toMatch(/opposition/i);
    expect(texte).toMatch(/un mois/i);
    for (const lien of screen.getAllByRole("link", { name: "president@triathlon-club-nantais.com" })) {
      expect(lien).toHaveAttribute("href", "mailto:president@triathlon-club-nantais.com");
    }
  });

  it("mentionne le droit de réclamation auprès de la CNIL", () => {
    rendre();
    expect(screen.getByRole("link", { name: /cnil\.fr\/fr\/plaintes/ })).toHaveAttribute(
      "href",
      "https://www.cnil.fr/fr/plaintes",
    );
  });

  it("liste les cookies et le stockage du navigateur", () => {
    const texte = rendre();
    for (const traceur of [
      "tcn_session",
      "tcn_auth_state",
      "tcn_logged_in",
      "tcn_site_session",
      "tcn_benevole_session",
      "tcn-athlete",
      NAV_WIDTH_COOKIE,
      RETOUR_CONNEXION_KEY,
      ANALYTICS_CONSENT_COOKIE,
    ]) {
      expect(texte).toContain(traceur);
    }
  });

  it("dit ce que la mesure d'audience reçoit, sans accord et avec (#1159)", () => {
    const texte = rendre();
    expect(texte).toMatch(/sans cookie/);
    expect(texte).toMatch(/adresse électronique, son nom affiché, ses rôles, et s.il est adhérent ou rattaché à une fiche lui sont transmis/);
    expect(texte).toContain("tcn-analytics-consent");
    expect(screen.getByRole("button", { name: "Refuser la mesure détaillée" })).toBeInTheDocument();
    expect(screen.getByRole("row", { name: /^ph_/ })).toHaveTextContent("1 an");
  });

  it("mentionne la réclamation d'un résultat, vérifiée par le club (#1637)", () => {
    expect(rendre()).toMatch(/réclamer un résultat rangé sur une autre fiche ; le club vérifie la demande/);
  });

  it("mentionne les objectifs de saison, privés et supprimés avec le compte (#1373)", () => {
    expect(rendre()).toMatch(/objectifs de saison, que lui seul voit, sauf un qu.il peut choisir d.afficher sur sa fiche publique/);
    expect(rendre()).toMatch(/et qui sont supprimés avec le compte/);
  });

  it("dit comment un compte se rattache à sa fiche et s'en détache (#1325)", () => {
    expect(rendre()).toMatch(/à la demande de son titulaire, après vérification par le club/);
    expect(rendre()).toMatch(/Me détacher de ma fiche/);
  });

  it("dit ce que le titulaire peut montrer ou masquer sur sa fiche publique, et l'inclut dans l'export (#1692)", () => {
    const texte = rendre();
    expect(texte).toMatch(/liens vers ses profils Strava, Garmin Connect, Polar Flow ou Suunto, y afficher un objectif de saison et un résultat épinglé, et y masquer ses records, sa progression ou la comparaison, depuis la page Mon compte \(l.objectif se choisit depuis la page Mon espace\)/);
    expect(texte).toMatch(/objectifs, réglages de la fiche publique, déclarations de bénévolat/);
  });

  it("lets a linked member oppose from Mon compte, the club alone lifting it (#1673)", () => {
    const texte = rendre();
    expect(texte).toMatch(/depuis la page Mon compte \(« Anonymiser mes résultats »\)/);
    expect(texte).toMatch(/sauf si votre nom est partagé avec une autre personne connue du club : écrivez alors au club/);
    expect(texte).toMatch(/seul le club peut ensuite lever l.opposition/);
  });

  it("ne rattache les actions du back-office au compte qu'avec l'accord (#1359)", () => {
    expect(rendre()).toMatch(/rattachées à l.identifiant du compte seulement si son titulaire a accepté la mesure détaillée/);
  });

  it("annonce la liste des licenciés, sa provenance et sa durée (#1202)", () => {
    const texte = rendre();
    expect(texte).toMatch(/liste des licenciés/i);
    expect(texte).toMatch(/Fédération Française de Triathlon/);
    expect(texte).toMatch(/numéro de licence/i);
    expect(texte).toMatch(/saison en cours et la précédente/i);
  });

  it("dit que la liste des licenciés distingue aussi un homonyme (#1209)", () => {
    expect(rendre()).toMatch(/distinguer la fiche d.un licencié de celle d.un homonyme/i);
  });

  it("dit qu'une opposition retire aussi la personne de la liste des licenciés", () => {
    expect(rendre()).toMatch(/retiré[^.]*de la liste des licenciés/i);
  });

  it("announces the member e-mail list, its purpose, minimisation and retention (#1334)", () => {
    const texte = rendre();
    expect(texte).toMatch(/liste des adresses d.adhérents/i);
    expect(texte).toMatch(/AssoConnect/);
    expect(texte).toMatch(/reconnaître un adhérent quand il se connecte/i);
    expect(texte).toMatch(/jamais enregistrés/i);
    expect(screen.getByRole("row", { name: /adresses d.adhérents/i })).toHaveTextContent(
      "La saison en cours et la précédente",
    );
  });

  it("annonce les comptes ouverts aux adhérents, plus seulement au back-office (#1322)", () => {
    const texte = rendre();
    expect(texte).toMatch(/les adhérents peuvent se connecter/i);
    expect(texte).toMatch(/aucun droit d.administration/i);
    expect(texte).not.toMatch(/Les comptes du back-office\./);
    expect(screen.getByRole("row", { name: /^tcn_session/ })).not.toHaveTextContent(/back-office/);
  });

  it("announces account deletion from the menu and the 5-year inactivity limit (#1326)", () => {
    const texte = rendre();
    expect(screen.getByRole("row", { name: /^Compte / })).toHaveTextContent(
      "Jusqu'à sa suppression depuis la page Mon compte, ou 5 ans sans connexion",
    );
    expect(screen.getByRole("row", { name: /^Compte / })).toHaveTextContent(
      /un compte qui porte un rôle est gardé tant qu.il le porte/,
    );
    expect(screen.getByRole("row", { name: /^Compte / })).not.toHaveTextContent(/bénévole/);
    expect(texte).toMatch(/« Supprimer mon compte »/);
    expect(texte).toMatch(/vos résultats et votre fiche athlète restent/i);
  });

  it("names Microsoft Entra External ID as the sign-in processor (#1323)", () => {
    const texte = rendre();
    expect(texte).toMatch(/Google ou par un code reçu par e-mail/);
    expect(screen.getByRole("row", { name: /Entra External ID/ })).toHaveTextContent(/connexion/i);
    expect(screen.getByRole("row", { name: /^tcn_auth_state/ })).not.toHaveTextContent(/GitHub/);
  });

  it("says the Entra directory entry is erased by the club after the account (#1323, #1326)", () => {
    expect(rendre()).toMatch(/annuaire Microsoft du club[^.]*le club l.efface dans le mois qui suit la suppression du compte/i);
  });

  it("says a claimed athlete page shows the attachment, never the account (#1693)", () => {
    expect(rendre()).toContain("la fiche indique alors aux visiteurs qu'elle est rattachée à son athlète, sans montrer le compte ni son adresse");
  });

  it("nomme Slack et ce que le récapitulatif hebdomadaire lui transmet (#1908)", () => {
    rendre();
    const ligne = screen.getByRole("row", { name: /^Slack/ });
    expect(ligne).toHaveTextContent(/le prénom, le nom et la place des athlètes du club sur un podium/);
    expect(ligne).toHaveTextContent(/pour un relais, seuls sont nommés les équipiers que le site reconnaît au club/);
    expect(ligne).toHaveTextContent("société américaine");
  });

  it("dit que supprimer son compte n'efface pas la mesure déjà transmise (#1908)", () => {
    expect(rendre()).toMatch(/Ni ce retrait ni la suppression de votre compte n.effacent ce qui a déjà été transmis/);
  });

  it("cite les groupes d'entraînement et les tests chronométrés de l'école (#1968)", () => {
    expect(rendre()).toMatch(/groupes d.entraînement, présence aux séances et tests chronométrés/);
  });

  it("nomme OpenStreetMap, qui reçoit l'adresse IP quand une carte s'affiche", () => {
    rendre();
    expect(screen.getByRole("row", { name: /^OpenStreetMap/ })).toHaveTextContent(/adresse IP/);
  });

  it("donne les durées de conservation de la mesure d'audience (#1908)", () => {
    rendre();
    const ligne = screen.getByRole("row", { name: /^Mesure d.audience/ });
    expect(ligne).toHaveTextContent(/Événements : 1 an/);
    expect(ligne).toHaveTextContent(/enregistrements de session : 30 jours \(le site n.en produit pas/i);
  });

  it("dit quand les notes de séance sont vidées (#1965)", () => {
    rendre();
    expect(screen.getByRole("row", { name: /^Notes de séance/ })).toHaveTextContent(
      "Vidées quand la séance est antérieure au début de la saison précédente ; la séance reste",
    );
  });

  it("dit que les jeunes des autres clubs sont anonymisés (#1906)", () => {
    const texte = rendre();
    expect(texte).toMatch(/les jeunes des autres clubs sont anonymisés : leur rang, leurs temps/);
    expect(texte).toMatch(/Sans dossard, leur résultat n.est pas enregistré du tout/);
    expect(texte).toMatch(/publié sous le nom du club, sigle « TCN » compris/);
    expect(texte).toMatch(/catégorie espoir, senior ou master/);
    expect(texte).toMatch(/un administrateur a attribué le résultat à sa fiche/);
    expect(texte).toMatch(/si un autre club est publié pour lui, ce club figure déjà sur sa fiche/);
    expect(texte).toMatch(/saisi à la main sous le sigle « TCN » et n.a pas été refusé/);
    expect(texte).toMatch(/si l.épreuve n.a pas de date/);
    expect(texte).not.toMatch(/jeunes[^.]*ne sont pas importé/);
    expect(texte).toMatch(/dès l.import, avec les exceptions détaillées plus haut/);
    expect(texte).toMatch(/l.homonyme d.un licencié publié sans club/);
    expect(texte).toMatch(/tant que cette saisie attend sa\s+validation/);
  });

  it("announces how long an erased record stays in the database backups", () => {
    render(<LegalPage document={PRIVACY_POLICY} />);
    const row = screen.getByRole("row", { name: /Sauvegardes de la base de données/ });
    expect(row).toHaveTextContent(/21 jours/);
    expect(row).toHaveTextContent(/profil d.un jeune, compte, opposition/);
    expect(row).toHaveTextContent(/rejoue les effacements/);
  });

  it("date la politique du jour de sa dernière modification", () => {
    expect(PRIVACY_POLICY.updatedAt).toBe("2026-12-25");
  });
});
