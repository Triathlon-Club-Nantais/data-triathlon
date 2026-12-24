import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StrictMode } from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { ApiError } from "@/lib/api/client";
import { RETOUR_CONNEXION_KEY } from "@/lib/constants";

const { siteAccessLogin, push, refresh, captureEvent } = vi.hoisted(() => ({
  captureEvent: vi.fn(),
  siteAccessLogin: vi.fn(),
  push: vi.fn(),
  refresh: vi.fn(),
}));

vi.mock("@/lib/api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api/client")>();
  return { ...original, apiClient: { siteAccessLogin } };
});

vi.mock("next/navigation", () => ({ useRouter: () => ({ push, refresh }) }));

vi.mock("@/lib/posthog", () => ({ captureEvent }));

import { SiteAccessGate } from "./SiteAccessGate";

async function seConnecter(codeAcces: string) {
  await userEvent.type(screen.getByLabelText(/code d'accès/i), codeAcces);
  await userEvent.click(screen.getByRole("button", { name: /entrer sur le site/i }));
}

describe("SiteAccessGate", () => {
  beforeEach(() => {
    siteAccessLogin.mockReset();
    push.mockReset();
    refresh.mockReset();
  });

  it("rejoue la page demandée après une connexion réussie", async () => {
    // Défaut, celui du rendu **sur place** par `app/(public_restricted)/layout.tsx` :
    // l'URL est déjà la bonne, il n'y a qu'à rejouer le layout avec le cookie.
    // C'est ce qui préserve la destination d'un lien partagé (revue de #513) —
    // avant, tout finissait sur le tableau de bord.
    siteAccessLogin.mockResolvedValue(null);
    render(<SiteAccessGate />);

    await seConnecter("secret-du-club");

    expect(siteAccessLogin).toHaveBeenCalledWith("secret-du-club");
    expect(refresh).toHaveBeenCalled();
    expect(push).not.toHaveBeenCalled();
  });

  it("va à l'accueil quand aucune page n'était demandée (`/acces` en direct)", async () => {
    // Sur `/acces`, rafraîchir ne ferait que réafficher le formulaire.
    siteAccessLogin.mockResolvedValue(null);
    render(<SiteAccessGate apres="accueil" />);

    await seConnecter("secret-du-club");

    expect(push).toHaveBeenCalledWith("/");
    expect(refresh).not.toHaveBeenCalled();
  });

  it("affiche le code d'accès saisi en clair, jamais masqué", () => {
    render(<SiteAccessGate />);

    expect(screen.getByLabelText(/code d'accès/i)).toHaveAttribute("type", "text");
  });

  it("caps the code at the backend's 200-character bound (#1045)", () => {
    render(<SiteAccessGate />);

    expect(screen.getByLabelText(/code d'accès/i)).toHaveAttribute("maxLength", "200");
  });

  it("désactive la correction automatique du clavier (le code est comparé sans normalisation de casse)", () => {
    render(<SiteAccessGate />);

    const champ = screen.getByLabelText(/code d'accès/i);
    expect(champ).toHaveAttribute("autocapitalize", "off");
    expect(champ).toHaveAttribute("autocorrect", "off");
    expect(champ).toHaveAttribute("spellcheck", "false");
  });

  it("emploie \"code d'accès\" plutôt que \"mot de passe\" dans les textes visibles", () => {
    render(<SiteAccessGate />);

    expect(screen.queryAllByText(/mot de passe/i)).toHaveLength(0);
    expect(screen.getByLabelText(/code d'accès/i)).toBeInTheDocument();
    expect(screen.getByText(/code d'accès vous a été communiqué/i)).toBeInTheDocument();
  });

  it("affiche une erreur sur un code d'accès refusé", async () => {
    siteAccessLogin.mockRejectedValue(new ApiError(401, "Code d'accès incorrect."));
    render(<SiteAccessGate />);

    await seConnecter("mauvais-code");

    expect(await screen.findByRole("alert")).toHaveTextContent(/code d'accès incorrect/i);
    expect(push).not.toHaveBeenCalled();
    expect(refresh).not.toHaveBeenCalled();
  });

  it("garde le focus clavier pendant la requête et refuse la double soumission (#644)", async () => {
    let resoudre!: () => void;
    siteAccessLogin.mockReturnValue(
      new Promise<null>((resolve) => {
        resoudre = () => resolve(null);
      }),
    );
    render(<SiteAccessGate />);

    fireEvent.change(screen.getByLabelText(/code d'accès/i), {
      target: { value: "secret-du-club" },
    });
    const bouton = screen.getByRole("button", { name: /entrer sur le site/i });
    bouton.focus();
    await act(async () => {
      fireEvent.click(bouton);
    });

    // `disabled` retirerait le focus ; `aria-busy` le laisse en place.
    expect(bouton).not.toBeDisabled();
    expect(bouton).toHaveAttribute("aria-busy", "true");
    // #1031 : ni « Connexion… » ni « Se connecter », réservés à GitHub.
    expect(bouton).toHaveTextContent("Vérification…");
    expect(document.activeElement).toBe(bouton);

    // La ré-entrée est gardée dans le gestionnaire, pas par l'attribut.
    await act(async () => {
      fireEvent.click(bouton);
    });
    expect(siteAccessLogin).toHaveBeenCalledTimes(1);

    await act(async () => {
      resoudre();
      await Promise.resolve();
    });
  });

  it("affiche un indice de réveil à froid si la connexion dépasse 2,5 s (#622)", async () => {
    vi.useFakeTimers();
    try {
      let resoudre!: () => void;
      siteAccessLogin.mockReturnValue(
        new Promise<null>((resolve) => {
          resoudre = () => resolve(null);
        }),
      );
      render(<SiteAccessGate />);

      fireEvent.change(screen.getByLabelText(/code d'accès/i), {
        target: { value: "secret-du-club" },
      });
      await act(async () => {
        fireEvent.click(screen.getByRole("button", { name: /entrer sur le site/i }));
      });

      expect(screen.queryAllByText(/réveil/i)).toHaveLength(0);
      // Toujours montée : c'est l'apparition du texte, pas de la région, qui doit
      // se voir annoncée (#502 — un lecteur d'écran ignore une région insérée après coup).
      expect(screen.getByRole("status")).toHaveTextContent("");

      await act(async () => {
        vi.advanceTimersByTime(2500);
      });

      expect(screen.queryAllByText(/réveil/i)).toHaveLength(2); // l'indice visible + son annonce sr-only
      expect(screen.getByRole("status")).toHaveTextContent(/réveil/i);

      await act(async () => {
        resoudre();
        await Promise.resolve();
      });

      expect(screen.queryAllByText(/réveil/i)).toHaveLength(0);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("SiteAccessGate — retour vers l'écran refusé (#877, revue UI/UX)", () => {
  beforeEach(() => {
    siteAccessLogin.mockReset();
    push.mockReset();
    refresh.mockReset();
  });

  it("revient sur l'écran d'où vient l'admin plutôt que sur l'accueil", async () => {
    siteAccessLogin.mockResolvedValue(undefined);
    render(<SiteAccessGate apres="accueil" retour="/admin/utilisateurs" />);

    await userEvent.type(screen.getByLabelText(/code d'accès/i), "un-code");
    await userEvent.click(screen.getByRole("button", { name: /entrer|valider|accéder/i }));

    expect(push).toHaveBeenCalledWith("/admin/utilisateurs");
  });
});

describe("SiteAccessGate, connexion des adhérents (#1322)", () => {
  it("propose de se connecter quand un moyen de connexion existe", () => {
    render(<SiteAccessGate connexion="proposee" />);

    const lien = screen.getByRole("link", { name: /adhérent du club \? se connecter/i });
    expect(lien).toHaveAttribute("href", "/login");
  });

  it("mémorise la page demandée pour y revenir après la connexion (#494)", async () => {
    window.history.pushState({}, "", "/courses/42?page=2");
    sessionStorage.clear();
    render(<SiteAccessGate connexion="proposee" />);

    fireEvent.click(screen.getByRole("link", { name: /se connecter/i }));

    expect(sessionStorage.getItem(RETOUR_CONNEXION_KEY)).toBe("/courses/42?page=2");
  });

  it("ne propose rien sans moyen de connexion", () => {
    render(<SiteAccessGate />);

    expect(screen.queryByRole("link", { name: /se connecter/i })).not.toBeInTheDocument();
  });

  it("explique à un compte connecté qu'il n'est pas reconnu comme adhérent", () => {
    render(<SiteAccessGate connexion="non-adherent" />);

    expect(screen.getByText(/votre compte n'est pas reconnu comme adhérent/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "demandez à rejoindre le club" })).toHaveAttribute("href", "/mon-compte#demande-adhesion");
    expect(screen.queryByRole("link", { name: /se connecter/i })).not.toBeInTheDocument();
    // Le code reste le moyen d'entrer.
    expect(screen.getByLabelText(/code d'accès/i)).toBeInTheDocument();
  });
});

describe("SiteAccessGate, mobile gutter (#1564)", () => {
  it("pads the container 16px on each side, within a 412px max width", () => {
    const { container } = render(<SiteAccessGate />);

    // 412 px moins 2 × 16 px de gouttière (border-box) : la carte garde 380 px.
    expect(container.firstChild).toHaveStyle({ maxWidth: "412px", paddingLeft: "16px", paddingRight: "16px" });
  });
});


describe("SiteAccessGate, analytics (#1871)", () => {
  beforeEach(() => {
    siteAccessLogin.mockReset();
    captureEvent.mockReset();
  });

  it.each([
    ["rafraichir", "sur_place"],
    ["accueil", "page"],
  ] as const)("counts one display per mount, even in strict mode (%s)", (apres, mode) => {
    render(
      <StrictMode>
        <SiteAccessGate apres={apres} />
      </StrictMode>,
    );

    expect(captureEvent.mock.calls).toEqual([["site_access_gate_shown", { mode }]]);
  });

  it("reports an accepted code, without the code itself", async () => {
    siteAccessLogin.mockResolvedValue(null);
    render(<SiteAccessGate />);

    await seConnecter("secret-du-club");

    expect(captureEvent).toHaveBeenLastCalledWith("site_access_granted");
    expect(JSON.stringify(captureEvent.mock.calls)).not.toContain("secret-du-club");
  });

  it.each([
    [new ApiError(401, "Code d'accès incorrect."), "invalid_code"],
    [new ApiError(429, "Trop de tentatives."), "rate_limited"],
    [new ApiError(503, "Indisponible."), "other"],
    [new Error("network"), "other"],
  ])("reports a failed attempt with a closed reason (%s)", async (error, reason) => {
    siteAccessLogin.mockRejectedValue(error);
    render(<SiteAccessGate />);

    await seConnecter("mauvais-code");

    expect(captureEvent).toHaveBeenLastCalledWith("site_access_failed", { reason });
    expect(captureEvent).not.toHaveBeenCalledWith("site_access_granted");
    expect(JSON.stringify(captureEvent.mock.calls)).not.toContain("mauvais-code");
  });
});
