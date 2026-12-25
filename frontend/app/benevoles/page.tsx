"use client";

import { X } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { toast } from "sonner";
import { useDangerConfirm } from "@/components/admin/DangerConfirm";
import { AccessGate } from "@/components/benevoles/AccessGate";
import { ParticipationPanel } from "@/components/benevoles/ParticipationPanel";
import { useFileValidation } from "@/components/benevoles/useFileValidation";
import { ValidationQueue } from "@/components/benevoles/ValidationQueue";
import { ValidationBacklogChart } from "@/components/charts/ValidationBacklogChart";
import { Alert, AnnonceStatut, Eyebrow, Button } from "@/components/tcn";
import { Sheet, SheetClose, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { useEstCompact } from "@/hooks/useEstCompact";
import { apiClient } from "@/lib/api/client";
import { useSession } from "@/lib/queries/auth";
import type { Participation } from "@/lib/types";

/**
 * `useLayoutEffect` avertit (sans effet réel) s'il tourne côté serveur ; ce
 * fichier est `"use client"`, mais Next 16 rend quand même un premier passage
 * serveur des composants client pour produire le HTML initial. `useEffect`
 * là où `document` n'existe pas encore ne change rien à l'observable — aucun
 * rendu serveur ne dépend de `hote` (#609, voir plus bas) — et supprime
 * l'avertissement.
 */
const SESSION_SSO_EXPIREE = "Votre session a expiré. Reconnectez-vous pour reprendre la validation.";

const useEffetDeMiseEnPage = typeof window === "undefined" ? useEffect : useLayoutEffect;

/**
 * Page de vérification des résultats par les bénévoles (#271).
 *
 * Hors `/admin/*` et hors `nav.config.ts` — accès direct par URL communiquée
 * aux bénévoles, protégé par mot de passe partagé plutôt que par SSO
 * (research.md §D1 de la feature).
 *
 * Depuis #490 (PROF-9) la file s'enchaîne : la validation d'une entrée
 * sélectionne la suivante, au lieu de laisser le bénévole repointer à la main.
 */
export default function BenevolesPage() {
  const file = useFileValidation();
  // #1272 : le backend ouvre la page à qui détient ce pouvoir, sans le mot de
  // passe partagé. « Se déconnecter » ne retire que le cookie bénévoles et ne
  // lui ôterait pas l'accès : on ne le lui propose pas. Attendre la session
  // évite que le bouton apparaisse puis disparaisse ; une panne le laisse.
  const session = useSession();
  const entreParPouvoir = session.data?.permissions.includes("benevole_access:manage") ?? false;
  const montrerDeconnexion = session.isError || (session.isSuccess && !entreParPouvoir);
  const compact = useEstCompact();
  const [feuilleOuverte, setFeuilleOuverte] = useState(false);
  /** Une ref plutôt qu'un état : le garde-fou est lu dans un gestionnaire de
   *  clic, jamais rendu — un état ne ferait que déclencher un rendu de plus. */
  const brouillonSale = useRef(false);
  /**
   * `components/admin/DangerConfirm.tsx` — le seul mécanisme de confirmation
   * du dépôt, jamais `window.confirm` : ce dernier n'est ni traduisible, ni
   * stylable, ni testable, et sur téléphone il s'ouvre par-dessus la feuille
   * modale sans que le produit ne le contrôle (#490, revue UI/UX, item 2). Le
   * `DangerConfirmProvider` qu'exige ce hook vit dans `layout.tsx`, à côté de
   * cette page : premier appelant hors `/admin` (revue de #499).
   */
  const confirmer = useDangerConfirm();

  /**
   * #609 — le panneau ne se rend plus qu'une seule fois dans l'arbre React
   * (`createPortal(panneau, hote)` ci-dessous, à une position fixe), pour
   * survivre au franchissement du point de rupture `lg` : jusqu'ici il
   * vivait dans deux sous-arbres structurellement différents
   * (`compact ? <Sheet>…</Sheet> : panneau`), et React démonte puis remonte
   * un composant dès que sa chaîne de parents change de forme — même à
   * `key` inchangée. Une rotation d'écran en cours de saisie démontait donc
   * `ParticipationPanel`, et avec lui le brouillon de `useBrouillon`, en
   * silence.
   *
   * `hote` est un `<div>` créé une seule fois, jamais rendu par une balise
   * JSX — React ne connaît donc de lui que son *contenu* (porté par le
   * portail), jamais sa position dans le DOM réel. C'est cette absence de
   * position DOM déclarée qui permet à l'effet ci-dessous de le déplacer
   * *lui-même*, par une API DOM brute (`insertBefore`), entre l'ancrage de
   * la feuille mobile et celui de la grille bureau, sans jamais démonter ce
   * qu'il porte : un `<div ref>` React aurait, lui, sa propre position
   * déclarée, et un changement de position aurait re-déclenché exactement
   * le même défaut.
   */
  // `useState` plutôt que `useRef` : c'est l'initialiseur paresseux qui
  // garantit une création unique — un `useRef(document.createElement(...))`
  // recréerait un `<div>` à *chaque* rendu (juste ignoré ensuite par la ref),
  // coûteux et inutile. Le setter ne sert jamais : `hote` ne change plus une
  // fois créé, seul son rangement dans le DOM bouge, en dehors de React.
  const [hote] = useState(() => (typeof document === "undefined" ? null : document.createElement("div")));
  const emplacementFeuilleRef = useRef<HTMLDivElement>(null);
  const emplacementGrilleRef = useRef<HTMLDivElement>(null);

  // Sans tableau de dépendances : la page rend d'abord un état de
  // chargement/gate/erreur (aucun des deux ancrages n'existe encore), donc un
  // effet dépendant de `[compact, hote]` ne se redéclencherait jamais une
  // fois la grille réellement montée — `compact` et `hote` n'ayant pas changé
  // entre-temps. La vérification est bon marché et idempotente (`cible ===
  // hote.parentElement` sort tout de suite une fois le rangement à jour), la
  // laisser tourner à chaque rendu est donc sans coût réel.
  //
  // `useEffetDeMiseEnPage` (donc `useLayoutEffect` côté client), pas
  // `useEffect` : celui-ci ne s'exécute qu'après la peinture. Sur une
  // rotation, React démonte d'abord tout le sous-arbre `<Sheet>` (ou le
  // monte) dans le même commit — `hote`, alors encore rattaché à l'ancien
  // ancrage, partirait avec lui, puis réapparaîtrait un instant plus tard,
  // sans jamais démonter `ParticipationPanel` (donc sans jamais perdre le
  // brouillon) mais avec un battement visible. `useLayoutEffect` range `hote`
  // avant que le navigateur ne peigne, ce battement disparaît.
  useEffetDeMiseEnPage(() => {
    if (!hote) return;
    const cible = compact ? emplacementFeuilleRef.current : emplacementGrilleRef.current;
    if (cible && cible !== hote.parentElement) cible.insertBefore(hote, cible.firstChild);
  });

  const surBrouillonSale = useCallback((sale: boolean) => {
    brouillonSale.current = sale;
  }, []);

  async function selectionner(id: number) {
    // Un simple ré-appui sur l'entrée déjà sélectionnée (rouvrir la feuille
    // fermée, par ex.) n'est pas un changement d'entrée : le panneau reste
    // monté (`keepMounted` sur la feuille) et son brouillon éventuel avec
    // lui, donc `brouillonSale` ne doit ni être questionné ni remis à `false`
    // — le remettre à `false` sur un ré-appui désynchroniserait le témoin du
    // vrai état du panneau, qui lui n'a pas changé (revue de #490 ronde 1).
    const changeDEntree = id !== file.selectedId;
    if (changeDEntree && brouillonSale.current) {
      const ok = await confirmer({
        titre: "Abandonner les modifications non enregistrées ?",
        description: "Ce résultat porte des modifications non enregistrées.",
        libelleAction: "Abandonner",
      });
      if (!ok) return;
    }
    if (changeDEntree) brouillonSale.current = false;
    file.selectionner(id);
    if (compact) setFeuilleOuverte(true);
  }

  // Un échec laisse l'écran en place : revenir à l'accès alors que le cookie
  // vit encore ferait croire à une déconnexion sur un poste partagé (#1247).
  async function logout() {
    if (brouillonSale.current) {
      const ok = await confirmer({
        titre: "Abandonner les modifications non enregistrées ?",
        description: "Ce résultat porte des modifications non enregistrées.",
        libelleAction: "Abandonner",
      });
      if (!ok) return;
    }
    try {
      await apiClient.benevoleLogout();
    } catch {
      toast.error("Déconnexion impossible. Réessayez.");
      return;
    }
    brouillonSale.current = false;
    file.onLoggedOut();
  }

  function surChangement(maj: Participation) {
    brouillonSale.current = false;
    file.surChangement(maj);
  }

  /**
   * Focus et scroll suivent l'enchaînement (WCAG 2.4.3), pas seulement la
   * première sélection (#490, revue UI/UX, item 1).
   *
   * Le panneau est démonté et remonté à chaque changement d'entrée
   * (`key={file.selectionnee.id}`) : le bouton qui portait le focus disparaît
   * avec lui et le focus retombe sur `<body>`, obligeant à retabuler depuis le
   * sommet du document sur le geste le plus fréquent de l'écran. Sous `lg`,
   * la feuille (`overflow-y-auto`) est le conteneur de défilement et son
   * `scrollTop` survit à l'échange d'enfant : la validation se fait depuis la
   * barre collante, donc en bas — la nouvelle entrée s'ouvrait sur ses champs
   * et sa barre d'action plutôt que sur le nom de l'athlète.
   *
   * Seul un **remplacement** d'entrée déjà affichée est concerné
   * (`precedent` et `courant` tous deux non nuls et distincts) : la toute
   * première sélection n'a pas besoin de ce recentrage, son propre geste s'en
   * charge déjà — l'ouverture de la feuille pour le tactile, le bouton de la
   * file resté focus pour le bureau (`PROF-9`, déjà traitée).
   */
  const idPrecedent = useRef<number | null>(null);
  useEffect(() => {
    const precedent = idPrecedent.current;
    const courant = file.selectionnee?.id ?? null;
    idPrecedent.current = courant;
    if (precedent === null || courant === null || precedent === courant) return;
    const feuille = document.querySelector('[data-slot="sheet-content"]');
    if (feuille) feuille.scrollTop = 0;
    document.getElementById("benevole-panel-titre")?.focus();
  }, [file.selectionnee?.id]);

  // Même position dans la file et à l'accès : la région reste montée quand
  // l'écran passe de l'une à l'autre, et « Vous êtes déconnecté. » y est bien
  // annoncé (#1232).
  // Un admin entré par son pouvoir, renvoyé à l'accès par un 401 (session SSO
  // expirée, pouvoir retiré), n'a pas forcément le mot de passe partagé : on
  // lui dit pourquoi et où se reconnecter (#1272).
  const sessionSsoExpiree = file.etat === "gate" && entreParPouvoir;
  const sessionRegion = (
    <AnnonceStatut texte={sessionSsoExpiree ? SESSION_SSO_EXPIREE : file.sessionNotice} />
  );

  if (file.etat === "chargement") {
    // `role="status"` + `<h1>` : un « Chargement… » nu n'était ni annoncé ni
    // identifié — l'écran perdait jusqu'à son titre pendant l'attente (#490,
    // revue UI/UX, P2).
    return (
      <div role="status" style={{ maxWidth: 480, margin: "80px auto", textAlign: "center", color: "var(--tcn-text-faint)" }}>
        <h1 style={{ fontFamily: "var(--tcn-font-display)", fontSize: "clamp(26px, 4vw, 34px)", color: "var(--tcn-ink)", marginBottom: 8, fontWeight: 400 }}>
          Vérification des résultats
        </h1>
        Chargement…
      </div>
    );
  }

  if (file.etat === "gate") {
    return (
      <>
        {sessionRegion}
        {sessionSsoExpiree && (
          <div style={{ maxWidth: 412, margin: "40px auto -56px", padding: "0 16px" }}>
            <Alert
              status="warning"
              action={
                <Link
                  href="/login"
                  className="tcn-cible-tactile inline-flex items-center text-sm font-semibold text-accent-ink underline underline-offset-2"
                >
                  Se connecter
                </Link>
              }
            >
              {SESSION_SSO_EXPIREE}
            </Alert>
          </div>
        )}
        <AccessGate onSuccess={file.charger} />
      </>
    );
  }

  if (file.etat === "erreur") {
    return (
      <div style={{ maxWidth: 480, margin: "80px auto", textAlign: "center", color: "var(--tcn-text-faint)" }}>
        {/* « Réessayez plus tard » juste au-dessus d'un bouton qui invite à
            réessayer *maintenant* se contredisait (#490, revue UI/UX, P2). */}
        <div style={{ marginBottom: 16 }}>La file n&apos;a pas pu être chargée.</div>
        <Button variant="secondary" onClick={file.charger}>
          Réessayer
        </Button>
      </div>
    );
  }

  const panneau = file.selectionnee ? (
    <ParticipationPanel
      key={file.selectionnee.id}
      participation={file.selectionnee}
      publishedMatch={file.publishedMatches?.find((match) => match.participation_id === file.selectionnee?.id)}
      onChanged={surChangement}
      onSessionExpired={file.surSessionExpiree}
      onBrouillonSale={surBrouillonSale}
    />
  ) : null;

  // Sous `lg` le panneau vit dans une feuille modale : le reste du document
  // (donc cette région) n'est jamais garanti d'être annoncé par un lecteur
  // d'écran une fois la feuille ouverte. L'annonce voyage avec la feuille
  // plutôt que de rester dans l'arbre principal, sans jamais être rendue deux
  // fois (#490, revue de branche finale).
  const annonce = <AnnonceStatut texte={file.annonce} />;

  // Une file non vide (file **ou** non-conformes) laisse toujours quelque
  // chose à sélectionner ; une file entièrement épuisée ne doit pas
  // contredire l'état de réussite affiché à côté par `ValidationQueue`
  // (#490, revue de branche finale).
  const quelqueChoseASelectionner = file.participations.length > 0 || file.rejetees.length > 0;

  return (
    <>
      {sessionRegion}
      <div style={{ maxWidth: 1100, margin: "40px auto", padding: "0 24px" }}>
        <div className="flex items-start justify-between gap-4">
          <Eyebrow style={{ marginBottom: 6 }}>Validation des épreuves</Eyebrow>
          {montrerDeconnexion && (
            <Button variant="ghost" size="sm" onClick={logout}>
              Se déconnecter
            </Button>
          )}
        </div>
        <h1 style={{ fontFamily: "var(--tcn-font-display)", fontSize: "clamp(26px, 4vw, 34px)", color: "var(--tcn-ink)", marginBottom: 24, fontWeight: 400 }}>
          Vérification des résultats
        </h1>
        {/* Le toast passe inaperçu d'un lecteur d'écran : la même phrase vit ici
            en région `status` (WCAG 4.1.3, patron `AnnonceStatut`). Seulement
            au-dessus de `lg` : sous `lg` l'annonce vit dans la feuille. */}
        {!compact && annonce}
        <div className="mb-6">
          <ValidationBacklogChart />
        </div>
        <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[minmax(280px,360px)_1fr]">
          <ValidationQueue
            participations={file.participations}
            rejected={file.rejetees}
            publishedMatches={file.publishedMatches}
            selectedId={file.selectedId}
            onSelect={selectionner}
            traitees={file.traitees}
          />
          {/* Ancrage bureau : accueille `hote` au-dessus de `lg` (#609). Ne
              porte lui-même que le texte d'invite quand rien n'est
              sélectionné — `panneau` vit dans `hote`, jamais ici en JSX. */}
          <div ref={emplacementGrilleRef}>
            {panneau === null && (quelqueChoseASelectionner ? (
              <div style={{ color: "var(--tcn-text-faint)", fontSize: 14, padding: 24 }}>
                Sélectionnez un résultat dans la file pour le relire.
              </div>
            ) : null)}
          </div>
        </div>
        {compact && (
          <Sheet open={feuilleOuverte && panneau !== null} onOpenChange={setFeuilleOuverte}>
            {/* `keepMounted` : Échap ou un tap hors de la feuille la ferment
                sans confirmation (aucun des deux n'est désactivé), et par
                défaut `Popup`/`Portal` démontent alors ce que porte la feuille
                — avec lui le brouillon de `useBrouillon`, en silence. La
                feuille reste montée (juste masquée) à la fermeture ; seul un
                changement d'entrée via `selectionner` peut encore abandonner
                un brouillon, et seulement après confirmation (#490, revue
                ronde 1). */}
            <SheetContent side="right" className="w-full overflow-y-auto p-4" keepMounted>
              {/* La largeur ne fige plus `max-w-[520px]` : sous 520px de
                  viewport — tous les téléphones — cette valeur remplaçait
                  entièrement le `max-w-[85%]` de la primitive (`cn` fait un
                  `twMerge`, pas une union) et couvrait tout l'écran, sans
                  bande de fond restant tactile pour fermer la feuille. Un
                  `SheetClose` explicite couvre le cas général ; garder
                  `max-w-[85%]` garde aussi une bande de secours (#490, revue
                  de branche finale). */}
              <div className="flex items-center justify-between">
                {/* `sr-only`, pas `fontSize: 0` : certaines combinaisons
                    navigateur/lecteur d'écran traitent une taille de police
                    nulle comme « pas rendu », laissant le dialogue sans nom
                    accessible (#490, revue UI/UX, item 9). */}
                <SheetTitle className="sr-only">Détail du résultat</SheetTitle>
                {/* `size-11` (44×44) plutôt que le `p-2.5` suggéré en revue :
                    avec l'icône `size-4` (16 px), un padding de 10 px de
                    chaque côté ne totalise que 36 px, sous le plancher WCAG
                    2.5.8 — une dimension fixe l'atteint quelle que soit
                    l'icône, comme la croix analogue d'`AppNav.tsx` (#490,
                    revue UI/UX, item 4). `.tcn-icon-btn` porte le survol et
                    l'anneau de focus ; `hover:` seul ne réagit jamais au
                    tactile. */}
                <SheetClose
                  aria-label="Fermer le détail du résultat"
                  className="tcn-icon-btn flex size-11 items-center justify-center rounded-full text-[var(--tcn-text-faint)] hover:text-[var(--tcn-ink)]"
                >
                  <X className="size-4" />
                </SheetClose>
              </div>
              {annonce}
              {/* Ancrage feuille : accueille `hote` sous `lg` (#609). */}
              <div ref={emplacementFeuilleRef} />
            </SheetContent>
          </Sheet>
        )}
        {/* `panneau` ne se rend qu'ici, à une position fixe de l'arbre React —
            l'effet plus haut déplace `hote` lui-même (DOM brut, jamais un
            second rendu React) vers l'ancrage bureau ou celui de la feuille
            selon `compact` (#609). */}
        {hote && createPortal(panneau, hote)}
      </div>
    </>
  );
}
