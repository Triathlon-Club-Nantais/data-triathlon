import { describe, it, expect, vi, beforeEach, onTestFinished } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { toast } from "sonner";
import { RETOUR_CONNEXION_KEY } from "@/lib/constants";
import { saveConsent } from "@/lib/analytics-consent";
import { QueryClient, onlineManager, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSetPresence } from "@/lib/queries/admin/youth";
import { SESSION_QUERY_DEFAULTS } from "@/lib/queries/auth";
import { withPostHog } from "@/lib/posthog";
import type { SessionUser } from "@/lib/types";

// `$user_state` est persisté par posthog-js : il survit au rechargement, comme ici entre deux rendus.
const { identify, reset, optIn, optOut, capturedAsIdentified, state } = vi.hoisted(() => {
  const state = { identified: false };
  const capturedAsIdentified: boolean[] = [];
  return {
    state,
    capturedAsIdentified,
    identify: vi.fn(() => void (state.identified = true)),
    reset: vi.fn(() => void (state.identified = false)),
    optIn: vi.fn(),
    optOut: vi.fn(),
  };
});
vi.mock("posthog-js", () => ({
  default: {
    identify,
    reset,
    init: vi.fn(),
    get_property: (name: string) => (name === "$user_state" && state.identified ? "identified" : "anonymous"),
    get_explicit_consent_status: vi.fn(),
    capture: () => void capturedAsIdentified.push(state.identified),
    opt_in_capturing: optIn,
    opt_out_capturing: optOut,
  },
}));

const { useSession } = vi.hoisted(() => ({ useSession: vi.fn() }));
vi.mock("@/lib/queries/auth", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/queries/auth")>()),
  useSession,
}));

vi.mock("sonner", () => ({ toast: { success: vi.fn() } }));

const { replace, pathname } = vi.hoisted(() => ({ replace: vi.fn(), pathname: { value: "/mon-espace" } }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace }),
  usePathname: () => pathname.value,
}));

import { Providers } from "./providers";

const SESSION: SessionUser = {
  id: 1,
  email: "contributeur@exemple.fr",
  display_name: "contributeur",
  created_at: "2026-08-01T14:54:28Z",
  permissions: [],
  roles: [],
  groups: [],
  can_administer: false,
  is_member: false,
  athlete: null,
  athlete_claim: null,
  member_request: null,
  can_supervise: false,
};

describe("Providers: session query policy (#954)", () => {
  it("applies the bounded session retry to the session query only", () => {
    useSession.mockReturnValue({ data: null });
    let client: QueryClient | undefined;
    function Sonde() {
      client = useQueryClient();
      return null;
    }
    render(
      <Providers>
        <Sonde />
      </Providers>,
    );

    expect(client?.getQueryDefaults(["session"]).retry).toBe(SESSION_QUERY_DEFAULTS.retry);
    expect(client?.getQueryDefaults(["participations"]).retry).toBeUndefined();
  });
});

describe("Providers: roll call memory", () => {
  it("is emptied once the session is gone, whatever ended it", () => {
    useSession.mockReturnValue({ data: SESSION });
    let client: QueryClient | undefined;
    function Sonde() {
      client = useQueryClient();
      return null;
    }
    const tree = () => (
      <Providers>
        <Sonde />
      </Providers>
    );
    const { rerender } = render(tree());
    client!.setQueryData(["appel-local", "notes"], { 42: { texte: "Bon crawl" } });

    useSession.mockReturnValue({ data: null });
    rerender(tree());

    expect(client!.getQueryData(["appel-local", "notes"])).toBeUndefined();
  });
});

describe("Providers: roll call memory across accounts", () => {
  it("is emptied when another account takes over without a signed-out moment", () => {
    useSession.mockReturnValue({ data: SESSION });
    let client: QueryClient | undefined;
    function Sonde() {
      client = useQueryClient();
      return null;
    }
    const tree = () => (
      <Providers>
        <Sonde />
      </Providers>
    );
    const { rerender } = render(tree());
    client!.setQueryData(["appel-local", "notes"], { 42: { texte: "Bon crawl" } });
    useSession.mockReturnValue({ data: undefined });
    rerender(tree());
    useSession.mockReturnValue({ data: SESSION });
    rerender(tree());
    expect(client!.getQueryData(["appel-local", "notes"])).toBeDefined();

    useSession.mockReturnValue({ data: { ...SESSION, id: 2 } });
    rerender(tree());

    expect(client!.getQueryData(["appel-local", "notes"])).toBeUndefined();
  });
});

describe("Providers: cached roll call session", () => {
  it.each([
    ["the session ends", null],
    ["another account takes over", { ...SESSION, id: 2 }],
  ])("is dropped when %s", (_cas, suivante) => {
    useSession.mockReturnValue({ data: SESSION });
    let client: QueryClient | undefined;
    function Sonde() {
      client = useQueryClient();
      return null;
    }
    const tree = () => (
      <Providers>
        <Sonde />
      </Providers>
    );
    const { rerender } = render(tree());
    client!.setQueryData(["admin-training-session", 1], { id: 1 });

    useSession.mockReturnValue({ data: suivante });
    rerender(tree());

    expect(client!.getQueryData(["admin-training-session", 1])).toBeUndefined();
  });
});

describe("Providers: rail badges (#1385)", () => {
  it("marks the badge counts stale after any successful mutation", async () => {
    useSession.mockReturnValue({ data: null });
    let client: QueryClient | undefined;
    function Sonde() {
      client = useQueryClient();
      return null;
    }
    render(
      <Providers>
        <Sonde />
      </Providers>,
    );
    client!.setQueryData(["admin-badge-counts"], { feedback: 1 });

    await act(() => client!.getMutationCache().build(client!, { mutationFn: async () => null }).execute(undefined));

    expect(client!.getQueryState(["admin-badge-counts"])?.isInvalidated).toBe(true);
  });

  it("never makes a mutation wait for the badge refetch", async () => {
    useSession.mockReturnValue({ data: null });
    let client: QueryClient | undefined;
    function Sonde() {
      client = useQueryClient();
      useQuery({ queryKey: ["admin-badge-counts"], queryFn: () => new Promise(() => {}) });
      return null;
    }
    render(
      <Providers>
        <Sonde />
      </Providers>,
    );

    const mutation = client!.getMutationCache().build(client!, { mutationFn: async () => "ok" });

    await expect(mutation.execute(undefined)).resolves.toBe("ok");
  });
});

describe("Providers: mutations offline", () => {
  it("fails at once with the network message, and never replays the write on reconnection", async () => {
    useSession.mockReturnValue({ data: null });
    const fetchMock = vi.fn().mockRejectedValue(new TypeError("Failed to fetch"));
    vi.stubGlobal("fetch", fetchMock);
    onlineManager.setOnline(false);
    onTestFinished(() => {
      onlineManager.setOnline(true);
      vi.unstubAllGlobals();
    });
    function Sonde() {
      const presence = useSetPresence();
      return (
        <>
          <button
            disabled={presence.isPending}
            onClick={() => presence.mutate({ sessionId: 1, profileId: 2, present: true })}
          >
            Présent
          </button>
          <p role="alert">{presence.error?.message}</p>
        </>
      );
    }
    render(
      <Providers>
        <Sonde />
      </Providers>,
    );
    const bouton = screen.getByRole("button", { name: "Présent" });

    fireEvent.click(bouton);

    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(/erreur réseau/i));
    expect(bouton).toBeEnabled();
    expect(fetchMock).toHaveBeenCalledTimes(1);

    // Le réseau revient : seul un nouvel appui renvoie l'écriture, une fois.
    fetchMock.mockImplementation(async () => new Response("{}", { status: 200 }));
    await act(async () => {
      onlineManager.setOnline(true);
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);

    fireEvent.click(bouton);
    await waitFor(() => expect(screen.getByRole("alert")).toBeEmptyDOMElement());
    const writes = fetchMock.mock.calls.filter(([url, init]) => String(url).startsWith("/api/") && init?.method && init.method !== "GET");
    expect(writes).toHaveLength(2);
  });
});

describe("PostHogSessionSync", () => {
  beforeEach(() => {
    identify.mockClear();
    reset.mockClear();
    optIn.mockClear();
    optOut.mockClear();
    capturedAsIdentified.length = 0;
    state.identified = false;
    vi.stubEnv("NEXT_PUBLIC_POSTHOG_PROJECT_TOKEN", "test-token");
    vi.stubEnv("NEXT_PUBLIC_POSTHOG_HOST", "https://eu.posthog.com");
    localStorage.setItem("tcn-analytics-consent", JSON.stringify({ choice: "granted", at: Date.now() }));
  });

  it("n'identifie personne sans accord à la mesure détaillée (#1159)", () => {
    localStorage.removeItem("tcn-analytics-consent");
    useSession.mockReturnValue({ data: SESSION });
    render(<Providers>{null}</Providers>);

    expect(identify).not.toHaveBeenCalled();
  });

  it("identifie l'utilisateur dès qu'il accepte la mesure détaillée en cours de visite (#1159)", async () => {
    localStorage.removeItem("tcn-analytics-consent");
    useSession.mockReturnValue({ data: SESSION });
    render(<Providers>{null}</Providers>);
    expect(identify).not.toHaveBeenCalled();

    act(() => saveConsent("granted"));

    await waitFor(() => expect(identify).toHaveBeenCalledWith("1", expect.objectContaining({ email: SESSION.email })));
  });

  it("identifie l'utilisateur quand une session existe et qu'il a accepté la mesure détaillée", async () => {
    useSession.mockReturnValue({ data: SESSION });
    render(<Providers>{null}</Providers>);

    await waitFor(() => expect(identify).toHaveBeenCalledWith("1", expect.objectContaining({ email: SESSION.email })));
    expect(reset).not.toHaveBeenCalled();
  });

  it("marque l'adhérent et le rattachement sur la personne (#1374)", async () => {
    const athlete = { id: 12, prenom: "Jean", nom: "Dupont" };
    useSession.mockReturnValue({ data: { ...SESSION, is_member: true, athlete } });
    const { rerender } = render(<Providers>{null}</Providers>);

    await waitFor(() =>
      expect(identify).toHaveBeenLastCalledWith("1", expect.objectContaining({ is_member: true, has_claimed_athlete: true })),
    );

    useSession.mockReturnValue({ data: { ...SESSION } });
    rerender(<Providers>{null}</Providers>);

    await waitFor(() =>
      expect(identify).toHaveBeenLastCalledWith("1", expect.objectContaining({ is_member: false, has_claimed_athlete: false })),
    );
  });

  it("réinitialise PostHog quand la session repasse à null, quelle qu'en soit la cause (logout, 401, révocation)", async () => {
    useSession.mockReturnValue({ data: SESSION });
    const { rerender } = render(<Providers>{null}</Providers>);
    await waitFor(() => expect(identify).toHaveBeenCalledTimes(1));

    useSession.mockReturnValue({ data: null });
    rerender(<Providers>{null}</Providers>);

    await waitFor(() => expect(reset).toHaveBeenCalledTimes(1));
  });

  it("remet à zéro après l'identification, même si la session finit pendant le chargement de posthog-js (#2027)", async () => {
    // Modules neufs : posthog-js n'est pas encore chargé.
    vi.resetModules();
    const { Providers: FreshProviders } = await import("./providers");
    const { captureEvent } = await import("@/lib/posthog");
    useSession.mockReturnValue({ data: SESSION });
    const { rerender } = render(<FreshProviders>{null}</FreshProviders>);
    useSession.mockReturnValue({ data: null });
    rerender(<FreshProviders>{null}</FreshProviders>);

    captureEvent("season_changed");

    await waitFor(() => expect(capturedAsIdentified).toEqual([false]));
    expect(identify).toHaveBeenCalledTimes(1);
  });

  it("ne réinitialise pas un visiteur anonyme, à aucun chargement", async () => {
    // posthog-js chargé avant le rendu : la remise à zéro serait immédiate.
    await new Promise<void>((resolve) => withPostHog(() => resolve()));
    useSession.mockReturnValue({ data: null });
    render(<Providers>{null}</Providers>).unmount();
    render(<Providers>{null}</Providers>);

    await act(async () => {});
    expect(reset).not.toHaveBeenCalled();
  });

  async function loadWithResponse(response: () => Promise<Response>) {
    const fetchMock = vi.fn(response);
    vi.stubGlobal("fetch", fetchMock);
    onTestFinished(() => void vi.unstubAllGlobals());
    const actual = await vi.importActual<typeof import("@/lib/queries/auth")>("@/lib/queries/auth");
    useSession.mockImplementation(actual.useSession);
    state.identified = true;
    // Comme `instrumentation-client.ts` au repos du navigateur.
    withPostHog(() => {});
    render(<Providers>{null}</Providers>);
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    await act(() => new Promise((resolve) => setTimeout(resolve, 20)));
  }

  it("oublie au chargement suivant un compte supprimé ou révoqué ailleurs, et garde l'accord (#2027)", async () => {
    await loadWithResponse(async () => new Response("{}", { status: 401 }));

    await waitFor(() => expect(reset).toHaveBeenCalledTimes(1));
    // `reset()` efface l'accord côté PostHog : il est redonné, sinon plus rien ne part de la page.
    expect(optIn.mock.invocationCallOrder.at(-1)).toBeGreaterThan(reset.mock.invocationCallOrder[0]);
  });

  it.each([
    ["erreur serveur", async () => new Response("{}", { status: 503 })],
    ["coupure réseau", () => Promise.reject(new TypeError("Failed to fetch"))],
  ])("garde l'identité sur une panne : %s (#2027)", async (_label, response) => {
    await loadWithResponse(response);

    expect(reset).not.toHaveBeenCalled();
  });

  it("repose le refus après la remise à zéro quand l'accord a été retiré ailleurs (#2027)", async () => {
    localStorage.setItem("tcn-analytics-consent", JSON.stringify({ choice: "denied", at: Date.now() }));
    await loadWithResponse(async () => new Response("{}", { status: 401 }));

    await waitFor(() => expect(reset).toHaveBeenCalledTimes(1));
    expect(optOut.mock.invocationCallOrder.at(-1)).toBeGreaterThan(reset.mock.invocationCallOrder[0]);
    expect(optIn).not.toHaveBeenCalled();
  });
});

describe("SessionAthleteSync (#1325)", () => {
  const JEAN = { id: 12, prenom: "Jean", nom: "Dupont" };
  const stock = () => JSON.parse(localStorage.getItem("tcn-athlete") ?? "null");

  beforeEach(() => {
    localStorage.removeItem("tcn-athlete");
    localStorage.removeItem("tcn-athlete-from-session");
  });

  it("puts the account's record in the local selection, over a previous one", async () => {
    localStorage.setItem("tcn-athlete", JSON.stringify({ id: 7, prenom: "Autre", nom: "Fiche" }));
    useSession.mockReturnValue({ data: { ...SESSION, athlete: JEAN } });
    render(<Providers>{null}</Providers>);

    await waitFor(() => expect(stock()).toEqual(JEAN));
  });

  it("empties the selection when the account detaches", async () => {
    useSession.mockReturnValue({ data: { ...SESSION, athlete: JEAN } });
    const { rerender } = render(<Providers>{null}</Providers>);
    await waitFor(() => expect(stock()).toEqual(JEAN));

    useSession.mockReturnValue({ data: SESSION });
    rerender(<Providers>{null}</Providers>);

    await waitFor(() => expect(stock()).toBeNull());
  });

  it("empties the selection on the next load after a detach made elsewhere", async () => {
    useSession.mockReturnValue({ data: { ...SESSION, athlete: JEAN } });
    const { unmount } = render(<Providers>{null}</Providers>);
    await waitFor(() => expect(stock()).toEqual(JEAN));
    unmount();

    useSession.mockReturnValue({ data: SESSION });
    render(<Providers>{null}</Providers>);

    await waitFor(() => expect(stock()).toBeNull());
  });

  it("leaves the selection of a visitor without a linked record alone", () => {
    localStorage.setItem("tcn-athlete", JSON.stringify(JEAN));
    useSession.mockReturnValue({ data: SESSION });
    const { rerender } = render(<Providers>{null}</Providers>);
    useSession.mockReturnValue({ data: null });
    rerender(<Providers>{null}</Providers>);

    expect(stock()).toEqual(JEAN);
  });
});

describe("PostLoginReturn (#494)", () => {
  beforeEach(() => {
    replace.mockClear();
    vi.mocked(toast.success).mockClear();
    sessionStorage.clear();
    pathname.value = "/mon-espace";
    window.history.pushState({}, "", "/mon-espace");
  });

  it("ramène vers le chemin mémorisé quand il diffère de l'atterrissage, et confirme la connexion", async () => {
    sessionStorage.setItem(RETOUR_CONNEXION_KEY, "/carte");
    useSession.mockReturnValue({ data: SESSION });

    render(<Providers>{null}</Providers>);

    await waitFor(() => expect(replace).toHaveBeenCalledWith("/carte"));
    expect(toast.success).toHaveBeenCalledWith("Connexion réussie");
    expect(sessionStorage.getItem(RETOUR_CONNEXION_KEY)).toBeNull();
  });

  it("ne redirige pas quand aucun retour n'a été mémorisé", () => {
    useSession.mockReturnValue({ data: SESSION });

    render(<Providers>{null}</Providers>);

    expect(replace).not.toHaveBeenCalled();
    expect(toast.success).not.toHaveBeenCalled();
  });

  it("ne redirige pas tant que la session n'est pas connue", () => {
    sessionStorage.setItem(RETOUR_CONNEXION_KEY, "/carte");
    useSession.mockReturnValue({ data: undefined });

    render(<Providers>{null}</Providers>);

    expect(replace).not.toHaveBeenCalled();
    // La clé reste en place : elle doit encore servir une fois la session connue.
    expect(sessionStorage.getItem(RETOUR_CONNEXION_KEY)).toBe("/carte");
  });

  it("efface la clé sans rediriger quand elle vaut déjà le chemin d'atterrissage", () => {
    sessionStorage.setItem(RETOUR_CONNEXION_KEY, "/mon-espace");
    useSession.mockReturnValue({ data: SESSION });

    render(<Providers>{null}</Providers>);

    expect(replace).not.toHaveBeenCalled();
    expect(sessionStorage.getItem(RETOUR_CONNEXION_KEY)).toBeNull();
  });

  it("compare au chemin d'atterrissage, pas à une navigation survenue avant que la session ne soit connue", () => {
    // Atterrissage : déjà au bon endroit, rien à faire.
    pathname.value = "/carte";
    window.history.pushState({}, "", "/carte");
    sessionStorage.setItem(RETOUR_CONNEXION_KEY, "/carte");
    useSession.mockReturnValue({ data: undefined });
    const { rerender } = render(<Providers>{null}</Providers>);

    // L'utilisateur navigue ailleurs avant que la session ne soit connue : le
    // chemin courant n'est plus celui de l'atterrissage.
    pathname.value = "/mon-espace";
    window.history.pushState({}, "", "/mon-espace");
    useSession.mockReturnValue({ data: SESSION });
    rerender(<Providers>{null}</Providers>);

    // Comparer au chemin courant (/mon-espace) renverrait à tort vers /carte,
    // écrasant la navigation que l'utilisateur vient de faire lui-même.
    expect(replace).not.toHaveBeenCalled();
  });

  it("compare aussi la chaîne de requête à l'atterrissage, pas seulement le chemin", () => {
    pathname.value = "/club";
    window.history.pushState({}, "", "/club?scope=club");
    sessionStorage.setItem(RETOUR_CONNEXION_KEY, "/club?scope=federal");
    useSession.mockReturnValue({ data: SESSION });

    render(<Providers>{null}</Providers>);

    expect(replace).toHaveBeenCalledWith("/club?scope=federal");
  });
});
