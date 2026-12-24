"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { AnnonceStatut, Button, Card, Input } from "@/components/tcn";
import { apiClient, ApiError } from "@/lib/api/client";
import { RETOUR_CONNEXION_KEY } from "@/lib/constants";
import { captureEvent } from "@/lib/posthog";
import type { ConnexionAdherent } from "@/lib/site-access-login";

/**
 * Formulaire du mot de passe partagé au site (#509) — patron `AccessGate` (#271).
 *
 * `apres` dit où aller après une connexion réussie, et les deux valeurs
 * correspondent aux deux façons dont ce formulaire s'affiche :
 *
 * - `"rafraichir"` (défaut) — rendu **sur place** par `app/(public_restricted)/layout.tsx`
 *   à la place de la page demandée. L'URL est déjà la bonne : rejouer le layout
 *   suffit, et c'est ce qui préserve la destination d'un lien partagé vers
 *   `/courses/42` (relevé en revue de #513 — tout finissait sur le tableau de
 *   bord). Un `push` ferait perdre la page qu'on voulait voir.
 * - `"accueil"` — page `/acces`, atteinte en direct ou après déconnexion. Aucune
 *   page n'était demandée, et un rafraîchissement ne ferait que réafficher ce
 *   formulaire.
 */
// #622 — le backend Render (offre gratuite) se met en veille, la preview plus
// agressivement encore (`render-sleep.yml`, suspendue à chaque heure pile) : une
// connexion qui le réveille peut prendre plusieurs secondes. Sans indice, cette
// attente se lit comme un formulaire figé plutôt que comme le « réveil à froid »
// déjà nommé ailleurs dans l'app (`ErrorScreen`, `app/admin/layout.tsx`).
const DELAI_INDICE_REVEIL_MS = 2500;
const TEXTE_INDICE_REVEIL = "Le service peut être en veille et se réveiller : patientez quelques secondes.";

export function SiteAccessGate({
  apres = "rafraichir",
  retour = null,
  connexion = null,
}: {
  apres?: "rafraichir" | "accueil";
  /** Écran à rouvrir après la saisie (`/acces?retour=…`, #877), déjà validé. */
  retour?: string | null;
  /** Connexion des adhérents (#1322), lue côté serveur par `connexionAdherent`. */
  connexion?: ConnexionAdherent;
}) {
  const router = useRouter();
  const [password, setPassword] = useState("");
  const [erreur, setErreur] = useState<string | null>(null);
  const [enCours, setEnCours] = useState(false);
  const [indiceReveil, setIndiceReveil] = useState(false);
  // Ref : le mode strict de React rejoue l'effet, l'affichage ne se compte qu'une fois.
  const shown = useRef(false);

  useEffect(() => {
    if (shown.current) return;
    shown.current = true;
    captureEvent("site_access_gate_shown", { mode: apres === "accueil" ? "page" : "sur_place" });
  }, [apres]);

  async function soumettre(e: React.FormEvent) {
    e.preventDefault();
    if (enCours) return;
    setErreur(null);
    setEnCours(true);
    setIndiceReveil(false);
    const minuteur = setTimeout(() => setIndiceReveil(true), DELAI_INDICE_REVEIL_MS);
    try {
      await apiClient.siteAccessLogin(password);
      captureEvent("site_access_granted");
      if (apres === "accueil") {
        router.push(retour ?? "/");
      } else {
        router.refresh();
      }
    } catch (err) {
      const status = err instanceof ApiError ? err.status : null;
      captureEvent("site_access_failed", {
        reason: status === 401 ? "invalid_code" : status === 429 ? "rate_limited" : "other",
      });
      setErreur(
        err instanceof ApiError ? err.message : "Connexion impossible. Réessayez plus tard.",
      );
    } finally {
      clearTimeout(minuteur);
      setIndiceReveil(false);
      setEnCours(false);
    }
  }

  return (
    // 412 = carte de 380 px + 2 × 16 px de gouttière mobile (#1564).
    <div style={{ maxWidth: 412, margin: "80px auto", padding: "0 16px" }}>
      <Card padding={32}>
        <h1
          style={{
            fontFamily: "var(--tcn-font-display)",
            fontSize: 22,
            color: "var(--tcn-ink)",
            fontWeight: 400,
            margin: 0,
            marginBottom: 8,
          }}
        >
          Accès réservé aux adhérents
        </h1>
        <div style={{ fontSize: 14, color: "var(--tcn-text-faint)", marginBottom: 20 }}>
          Le code d&apos;accès vous a été communiqué par le club.
        </div>
        {connexion === "non-adherent" && (
          <p style={{ fontSize: 14, color: "var(--tcn-text-body)", margin: 0, marginBottom: 20 }}>
            Votre compte n&apos;est pas reconnu comme adhérent : saisissez le code d&apos;accès ou{" "}
            <Link href="/mon-compte#demande-adhesion" className="underline underline-offset-2">
              demandez à rejoindre le club
            </Link>
            .
          </p>
        )}
        <form onSubmit={soumettre}>
          <label
            htmlFor="site-password"
            style={{ display: "block", fontSize: 13, fontWeight: 600, marginBottom: 6, color: "var(--tcn-text-body)" }}
          >
            Code d&apos;accès
          </label>
          <Input
            id="site-password"
            type="text"
            // Même borne que `MAX_PASSWORD_LENGTH` du backend : au-delà, un 422
            // Pydantic afficherait son message anglais (#1045).
            maxLength={200}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            status={erreur ? "error" : "default"}
            aria-describedby={erreur ? "site-password-erreur" : undefined}
            autoFocus
            // `type="password"` désactivait implicitement ces trois comportements ;
            // `type="text"` ne le fait pas, et le code est comparé sans normalisation
            // de casse côté serveur (`shared_password.verify_password`) — un clavier
            // mobile qui met en majuscule ou "corrige" un caractère ferait refuser un
            // code pourtant correctement recopié.
            autoCapitalize="off"
            autoCorrect="off"
            spellCheck={false}
            style={{ width: "100%" }}
          />
          {erreur && (
            <div id="site-password-erreur" role="alert" style={{ color: "var(--tcn-danger-text)", fontSize: 13, marginTop: 8 }}>
              {erreur}
            </div>
          )}
          {/* `aria-busy` plutôt que `disabled` pendant la requête (#644) : un
              navigateur retire le focus d'un contrôle qui devient désactivé, et
              l'attente dure ici plusieurs secondes quand le backend Render sort
              de veille (#622) — le clavier resterait tout ce temps sans point
              d'accroche. La ré-entrée est gardée en tête de `soumettre`, pas par
              l'attribut. Même patron que le contrôle en ligne de `FeedbackTable`
              (§ ADM-10). */}
          <Button
            type="submit"
            disabled={!password}
            aria-busy={enCours}
            style={{ width: "100%", marginTop: 16, opacity: enCours ? 0.6 : undefined }}
          >
            {/* Pas « Se connecter » : ce verbe est celui de `/login` (GitHub), un
                autre mécanisme que le code du club (#1031). */}
            {enCours ? "Vérification…" : "Entrer sur le site"}
          </Button>
          {/* Montée en permanence : une région live insérée seulement à l'apparition
              du texte n'est pas annoncée par tous les lecteurs d'écran (#502). Pas
              de `busy` : `enCours` et `indiceReveil` retombent dans le même rendu
              (`finally`), donc `aria-busy="false"` n'apparaîtrait jamais pendant que
              le texte est encore posé — un lecteur d'écran qui attend la fin de
              l'occupation avant de lire la région ne lirait jamais le message. */}
          <AnnonceStatut texte={indiceReveil ? TEXTE_INDICE_REVEIL : ""} />
          {indiceReveil && (
            <div aria-hidden="true" style={{ fontSize: 13, color: "var(--tcn-text-faint)", marginTop: 8 }}>
              {TEXTE_INDICE_REVEIL}
            </div>
          )}
        </form>
        {connexion === "proposee" && (
          <div style={{ marginTop: 20, textAlign: "center" }}>
            <Link
              href="/login"
              // Le retour de parcours mène à `/` ; `PostLoginReturn` (#494)
              // ramène ensuite à la page demandée, comme « Se connecter » du rail.
              onClick={() => {
                const cible = apres === "accueil" ? retour : window.location.pathname + window.location.search;
                if (cible) sessionStorage.setItem(RETOUR_CONNEXION_KEY, cible);
              }}
              className="text-sm font-semibold text-accent-ink hover:underline"
            >
              Adhérent du club ? Se connecter
            </Link>
          </div>
        )}
      </Card>
    </div>
  );
}
