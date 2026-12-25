import { describe, it, expect } from "vitest";
import { BOTTOM_BAR_MAX, NAV, ROLE, SPACES, TO_HANDLE, destinationVisible, ecran, estVisible, rankOf, spaceOf, type SpaceId } from "./nav.config";
import type { SessionUser } from "@/lib/types";
import { GUIDE_ADMIN } from "@/components/guide/guide-content.admin";

/** Les destinations du back-office : celles que le sommaire `/admin` annonce. */
const ECRANS_ADMIN = NAV.flatMap((s) => s.items).filter(
  (i) => i.href?.startsWith("/admin/") && !i.soon,
);

describe("nav.config", () => {
  it("décrit chaque écran d'administration", () => {
    // `ecran()` lève sur une entrée sans phrase, et c'est un `PageHeader` de
    // page qui l'appelle : l'oubli casserait l'écran, pas seulement sa tuile.
    for (const item of ECRANS_ADMIN) {
      expect(() => ecran(item.href as string), item.href).not.toThrow();
    }
  });

  it("n'annonce aucun écran d'administration sans pouvoir nommé", () => {
    // Une entrée sans `permission` est proposée à qui vient de se connecter et
    // n'y peut rien faire — le défaut relevé sur « Épreuves » (ADM-6).
    for (const item of ECRANS_ADMIN) {
      expect(item.permission, item.href).toBeTruthy();
    }
  });

  it("files « Administration » into contiguous subsections (#1246)", () => {
    const groups = NAV.find((s) => s.id === "admin")!.items.map((i) => i.group);
    const order = groups.filter((g, n) => g !== groups[n - 1]);

    expect(order).toEqual([TO_HANDLE, "Données", "Paramétrage", "Conformité", "Gestes sans retour"]);
  });

  it("gives a badge to every work queue (#1246)", () => {
    const files = NAV.flatMap((s) => s.items).filter((i) => i.group === TO_HANDLE);

    expect(files.map((i) => i.id)).toEqual([
      "a-providers",
      "a-doublons",
      "a-identites",
      "a-quality",
      "a-feedback",
      "a-adresses-adherents",
      "a-rattachements",
    ]);
    for (const item of files) expect(item.badge, item.id).toBeTruthy();
  });

  it("links every /admin entry of every section to an existing guide section (#1245)", () => {
    const anchors = new Set(GUIDE_ADMIN.map((section) => section.id));
    const sections = new Set(ECRANS_ADMIN.map((i) => NAV.find((s) => s.items.includes(i))!.id));
    // Gestion des utilisateurs lives outside « Administration ».
    expect(sections).toEqual(new Set(["admin", "utilisateurs"]));
    for (const item of ECRANS_ADMIN) {
      expect(anchors, item.href).toContain(item.helpAnchor);
      expect(ecran(item.href as string).helpHref).toBe(`/admin/guide#${item.helpAnchor}`);
    }
  });

  it("ne porte pas d'entrée pour le guide admin (#865)", () => {
    // Volontairement hors de cette table — voir le commentaire sur `a-flags`
    // dans nav.config.ts et `app/admin/layout.tsx`.
    expect(NAV.flatMap((s) => s.items).find((i) => i.id === "a-guide")).toBeUndefined();
  });
});

describe("nav.config — screens serving several permissions (#1975)", () => {
  it.each([
    ["/admin/adresses-adherents", ["member_emails:manage", "member_requests:review"]],
    ["/admin/acces", ["allowed_emails:manage", "site_access:manage", "benevole_access:manage", "sessions:revoke"]],
  ])("%s opens to each of its permissions alone", (href, codes) => {
    for (const code of codes) {
      expect(destinationVisible(href, new Set([code]), ROLE.CONNECTED), code).toBe(true);
    }
    expect(destinationVisible(href, new Set(["courses:write"]), ROLE.CONNECTED)).toBe(false);
  });
});

describe("nav.config — Guide membre (#865, #878)", () => {
  it("ne porte pas d'entrée pour le guide membre", () => {
    // Volontairement hors de cette table depuis #878 — même arbitrage que le
    // guide admin (`a-flags` ci-dessus) : le lien vit dans
    // `app/(public_restricted)/layout.tsx`, discret, en haut à droite.
    expect(NAV.flatMap((s) => s.items).find((i) => i.id === "guide")).toBeUndefined();
  });
});

describe("nav.config — calendar (#2023)", () => {
  it("shows « Calendrier » to everyone, outside the full bottom bar", () => {
    const item = NAV.find((s) => s.id === "consulter")!.items.find((i) => i.id === "calendrier")!;
    expect(item.href).toBe("/calendrier");
    expect(estVisible(item, new Set(), ROLE.ANON)).toBe(true);
    expect(item.bottomBar).toBeUndefined();
  });
});

describe("nav.config — race map (#1963)", () => {
  it("shows « Carte » to everyone, outside the full bottom bar", () => {
    const item = NAV.find((s) => s.id === "consulter")!.items.find((i) => i.id === "carte")!;
    expect(item.href).toBe("/carte");
    expect(estVisible(item, new Set(), ROLE.ANON)).toBe(true);
    expect(item.bottomBar).toBeUndefined();
  });
});

describe("nav.config — Club (#487)", () => {
  it("annonce « Espace club » vers /club", () => {
    // PROF-1 : la page la plus riche du périmètre n'était atteignable qu'en
    // tapant l'URL — l'entrée existait sans `href`, donc `estVisible` la taisait.
    const item = NAV.flatMap((s) => s.items).find((i) => i.id === "vueclub");
    expect(item).toBeDefined();
    expect(item?.href).toBe("/club");
    expect(estVisible(item!, new Set(), ROLE.ANON)).toBe(true);
  });
});

describe("nav.config — pages en avant-première (#811)", () => {
  const ATHLETES_SAISON = NAV.flatMap((s) => s.items).find((i) => i.id === "athletes-saison")!;

  it("masque « Athlètes par saison » sans le pouvoir pages:preview", () => {
    expect(estVisible(ATHLETES_SAISON, new Set(), ROLE.ANON)).toBe(false);
    expect(estVisible(ATHLETES_SAISON, new Set(), ROLE.CONNECTED)).toBe(false);
  });

  it("montre « Athlètes par saison » avec le pouvoir pages:preview", () => {
    expect(estVisible(ATHLETES_SAISON, new Set(["pages:preview"]), ROLE.CONNECTED)).toBe(true);
  });

  it("montre « Athlètes par saison » à qui valide les saisons (#1953)", () => {
    expect(estVisible(ATHLETES_SAISON, new Set(["athletes:season_validate"]), ROLE.CONNECTED)).toBe(true);
  });

  it("garde une entrée `soon` sans permission nommée invisible même pourvu(e)", () => {
    // `stats` reste `soon` sans `permission` : aucun pouvoir ne doit pouvoir la
    // débloquer par accident (elle n'a de toute façon pas de `href`).
    const STATS = NAV.flatMap((s) => s.items).find((i) => i.id === "stats")!;
    expect(estVisible(STATS, new Set(["pages:preview"]), ROLE.CONNECTED)).toBe(false);
  });
});

describe("nav.config — écrans bénévolat", () => {
  const entree = (id: string) => NAV.flatMap((s) => s.items).find((i) => i.id === id)!;

  it("ouvre « Bénévolat » au compte rattaché à sa fiche, ou à pages:preview (#1976)", () => {
    const ouvert = (codes: string[], session: Parameters<typeof rankOf>[0]) =>
      destinationVisible("/benevolat", new Set(codes), rankOf(session));
    const fiche = { id: 42, nom: "DURAND", prenom: "Camille" } as SessionUser["athlete"];
    expect(ouvert([], null)).toBe(false);
    expect(ouvert(["courses:write"], { athlete: null })).toBe(false);
    expect(ouvert([], { athlete: fiche })).toBe(true);
    expect(ouvert(["pages:preview"], { athlete: null })).toBe(true);
  });

  it("laisse « Validation des épreuves » (/benevoles) visible sans pouvoir (#882)", () => {
    const item = entree("benevoles");
    expect(item.label).toBe("Validation des épreuves");
    expect(item.href).toBe("/benevoles");
    expect(estVisible(item, new Set(), ROLE.ANON)).toBe(true);
  });

  it("n'exige que le pouvoir de validation pour l'écran de traitement (#1977)", () => {
    const item = entree("a-benevolat-validation");
    expect(estVisible(item, new Set(["pages:preview"]), ROLE.CONNECTED)).toBe(false);
    expect(estVisible(item, new Set(["athletes:volunteer_validate"]), ROLE.CONNECTED)).toBe(true);
  });
});

describe("nav.config — shipped roles reach the screens of their permissions (#1977)", () => {
  // Composition des migrations `2901789fc3c8` et `c84cbf6533c4`.
  it.each([
    {
      role: "Bureau",
      codes: [
        "users:read", "roles:read", "admin_log:read", "allowed_emails:manage", "site_access:manage",
        "benevole_access:manage", "groups:read", "groups:write", "groups:assign", "member_emails:manage",
        "member_requests:review", "club_members:manage", "athlete_claims:review", "oppositions:manage",
        "feedback:read", "feedback:manage", "pages:preview",
      ],
      screens: [
        "/admin/retours-utilisateurs", "/admin/adresses-adherents", "/admin/rattachements", "/admin/membres",
        "/admin/journal", "/admin/oppositions", "/admin/acces", "/admin/utilisateurs", "/admin/droits",
        "/admin/groupes",
      ],
    },
    {
      role: "Bénévole data",
      codes: [
        "quality:override", "pending_providers:read", "pending_providers:handle", "courses:write",
        "courses:sources", "athletes:read", "athletes:write", "participations:reassign", "club_aliases:manage",
        "counter_scope:manage", "batch:read", "feedback:read", "athlete_claims:review", "pages:preview",
      ],
      screens: [
        "/admin/fournisseurs", "/admin/doublons", "/admin/identites", "/admin/quality",
        "/admin/retours-utilisateurs", "/admin/rattachements", "/admin/courses", "/admin/batches", "/admin/portee-compteurs",
        "/admin/variantes-club",
      ],
    },
    {
      role: "Validation",
      codes: ["athletes:season_validate", "athletes:volunteer_validate", "benevole_access:manage"],
      screens: ["/admin/acces", "/encadrement/benevolat"],
    },
    {
      role: "Encadrant jeunes",
      codes: ["jeunes:read", "jeunes:write"],
      screens: [
        "/encadrement/jeunes", "/encadrement/jeunes/groupes", "/encadrement/jeunes/calendrier",
        "/encadrement/jeunes/appel",
      ],
    },
  ])("$role", ({ codes, screens }) => {
    const reached = NAV.filter((s) => s.space !== "public")
      .flatMap((s) => s.items)
      .filter((i) => estVisible(i, new Set(codes), ROLE.CONNECTED))
      .map((i) => i.href);
    expect(reached).toEqual(screens);
  });
});

describe("nav.config — section « Jeunes » unifiée (#869)", () => {
  // #868 et #867 avaient chacune ajouté leur propre entrée « Jeunes » en
  // parallèle (l'une sous « Administration », l'autre en section racine) —
  // #869 les fusionne en une seule section à trois destinations.
  it("n'a plus qu'une seule section « jeunes »", () => {
    const sections = NAV.filter((s) => s.id === "jeunes");
    expect(sections).toHaveLength(1);
  });

  it("retire l'ancienne entrée a-jeunes de la section Administration", () => {
    const admin = NAV.find((s) => s.id === "admin")!;
    expect(admin.items.find((i) => i.id === "a-jeunes")).toBeUndefined();
  });

  it("propose les destinations profils, groupes, calendrier, appel", () => {
    const jeunes = NAV.find((s) => s.id === "jeunes")!;
    const hrefs = jeunes.items.map((i) => i.href);
    expect(hrefs).toContain("/encadrement/jeunes");
    expect(hrefs).toContain("/encadrement/jeunes/groupes");
    expect(jeunes.items.find((i) => i.href === "/encadrement/jeunes/groupes")?.label).toBe(
      "Groupes d'entraînement",
    );
    expect(hrefs).toContain("/encadrement/jeunes/calendrier");
    expect(hrefs).toContain("/encadrement/jeunes/appel");
  });

  it("puts youth and volunteer validation in the supervision space, nowhere else", () => {
    const supervision = NAV.filter((s) => s.space === "encadrement").flatMap((s) => s.items.map((i) => i.href));
    expect(supervision).toEqual([
      "/encadrement/jeunes",
      "/encadrement/jeunes/groupes",
      "/encadrement/jeunes/calendrier",
      "/encadrement/jeunes/appel",
      "/encadrement/benevolat",
    ]);
    for (const section of NAV) {
      for (const item of section.items) {
        expect(item.href?.startsWith("/encadrement") ?? false).toBe(section.space === "encadrement");
      }
    }
  });

  it("garde toutes ses destinations derrière jeunes:read", () => {
    const jeunes = NAV.find((s) => s.id === "jeunes")!;
    for (const item of jeunes.items.filter((i) => i.id.startsWith("j-"))) {
      expect(item.permission, item.href).toBe("jeunes:read");
    }
  });
});

describe("permission en OU", () => {
  const MAINTENANCE = NAV.flatMap((s) => s.items).find((i) => i.id === "a-maintenance")!;

  it("annonce la maintenance à qui ne détient que la purge des résultats", () => {
    expect(estVisible(MAINTENANCE, new Set(["participations:wipe_all"]), ROLE.CONNECTED)).toBe(true);
  });

  it("l'annonce aussi à qui ne détient que la purge des épreuves", () => {
    expect(estVisible(MAINTENANCE, new Set(["courses:wipe_all"]), ROLE.CONNECTED)).toBe(true);
  });

  it("ne l'annonce pas à qui n'a ni l'une ni l'autre", () => {
    expect(estVisible(MAINTENANCE, new Set(["courses:write"]), ROLE.CONNECTED)).toBe(false);
  });
});

describe("barre basse mobile (#1300, #1298)", () => {
  const ongletsDe = (space: SpaceId) =>
    NAV.filter((s) => s.space === space).flatMap((s) => s.items).filter((i) => i.bottomBar);

  it.each(["public", "encadrement", "admin"] as const)("space %s declares at most BOTTOM_BAR_MAX tabs", (space) => {
    expect(ongletsDe(space).length).toBeGreaterThan(0);
    expect(ongletsDe(space).length).toBeLessThanOrEqual(BOTTOM_BAR_MAX);
  });

  it("the admin space leaves one place for the synthetic Sommaire tab", () => {
    expect(ongletsDe("admin").length).toBeLessThanOrEqual(BOTTOM_BAR_MAX - 1);
  });

  it("public tabs stay visible to everyone, without a session", () => {
    for (const section of NAV.filter((s) => s.space === "public")) {
      for (const item of section.items.filter((i) => i.bottomBar)) {
        expect(section.minRole).toBe(ROLE.ANON);
        expect(estVisible(item, new Set(), ROLE.ANON)).toBe(true);
      }
    }
  });

  it.each([
    ["encadrement", ["/encadrement/jeunes", "/encadrement/jeunes/calendrier", "/encadrement/jeunes/appel", "/encadrement/benevolat"]],
    ["admin", ["/admin/identites", "/admin/courses"]],
  ] as const)("space %s declares exactly its tabs", (space, hrefs) => {
    expect(ongletsDe(space).map((i) => i.href)).toEqual(hrefs);
  });

  it("every tab has an icon", () => {
    for (const item of NAV.flatMap((s) => s.items).filter((i) => i.bottomBar)) expect(item.icon).toBeDefined();
  });

  it("every tab label fits: labelCourt when the label is long", () => {
    for (const item of NAV.flatMap((s) => s.items).filter((i) => i.bottomBar)) {
      expect((item.labelCourt ?? item.label).length).toBeLessThanOrEqual(12);
    }
  });
});

describe("espaces de navigation (#1296)", () => {
  it("range chaque section dans un espace connu", () => {
    for (const section of NAV) expect(Object.keys(SPACES)).toContain(section.space);
  });

  it("met dans l'espace public les seules sections ouvertes aux anonymes", () => {
    for (const section of NAV) expect(section.space === "public").toBe(section.minRole === ROLE.ANON);
  });

  it("met toute destination /admin hors de l'espace public", () => {
    for (const section of NAV.filter((s) => s.space === "public"))
      for (const item of section.items) expect(item.href?.startsWith("/admin") ?? false).toBe(false);
  });

  it.each([
    ["/admin", "admin"],
    ["/admin/courses", "admin"],
    ["/administration", "public"],
    ["/encadrement", "encadrement"],
    ["/encadrement/jeunes/12", "encadrement"],
    ["/mon-espace", "public"],
    ["/", "public"],
  ] as const)("spaceOf(%s) vaut %s", (pathname, attendu) => {
    expect(spaceOf(pathname)).toBe(attendu);
  });

  it("leads home to / and adds Mon espace to the public space (#1620)", () => {
    const items = NAV.flatMap((s) => s.items);
    expect(items.find((i) => i.id === "accueil")).toMatchObject({ label: "Accueil", href: "/", bottomBar: true });
    expect(items.find((i) => i.id === "monespace")).toMatchObject({ label: "Mon espace", href: "/mon-espace" });
    expect(items.some((i) => i.href === "/dashboard")).toBe(false);
    expect(SPACES.public.home).toBe("/");
  });
});

describe("nav.config — a read permission held alone opens its screen (#2026)", () => {
  it.each([
    ["batch:read", "/admin/batches"],
    ["roles:read", "/admin/droits"],
    ["users:read", "/admin/utilisateurs"],
  ])("%s", (code, href) => {
    const reached = NAV.flatMap((s) => s.items)
      .filter((i) => i.permission && estVisible(i, new Set([code]), ROLE.CONNECTED))
      .map((i) => i.href);
    expect(reached).toEqual([href]);
  });
});
