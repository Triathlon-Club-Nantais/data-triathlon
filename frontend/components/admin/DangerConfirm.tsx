"use client";
import { createContext, useCallback, useContext, useEffect, useId, useState, type ReactNode } from "react";
import { Dialog as DialogPrimitive } from "@base-ui/react/dialog";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";

export type DangerConfirmProps = {
  open: boolean;
  onOpenChange: (ouvert: boolean) => void;
  /** Question fermée, nommant sa cible : « Retirer « a@b.fr » ? ». */
  titre: string;
  description?: ReactNode;
  /**
   * Ce que l'appelant sait de particulier sur *ce* clic-ci — « Ce rôle est le
   * vôtre ». Distinct de `description`, qui décrit le geste en général.
   */
  avertissement?: ReactNode;
  /**
   * Mot à recopier pour activer l'action. Réservé aux gestes dont la portée est
   * la base entière : l'exiger partout le viderait de son sens.
   */
  motDeConfirmation?: string;
  /** L'action reste inerte — typiquement, le chiffrage d'impact n'est pas arrivé. */
  actionBloquee?: boolean;
  libelleAction?: string;
  /** Ce que dit le renoncement, quand « Renoncer » serait ambigu. */
  libelleAnnulation?: string;
  /**
   * Ce geste précis ne ferme aucun accès et ne détruit aucune donnée — la
   * bascule superutilisateur en est le seul appelant. Un booléen, pas une
   * échelle de gravité : le lot n'invente pas une troisième catégorie.
   */
  actionNeutre?: boolean;
  enAttente?: boolean;
  onConfirm: () => void | Promise<void>;
  /** Le corps chiffré, quand le geste annonce son ampleur avant d'agir. */
  children?: ReactNode;
  /**
   * Cible du focus à la fermeture, confiée à Base UI plutôt qu'à un `.focus()`
   * manuel posé après `onConfirm` : ce dernier arrive avant que le dialog n'ait
   * démonté dans le DOM, et perd la course contre la restauration native de
   * focus (piège constaté sur #801 — flake ~1/25 sur `CounterScopeCard`).
   */
  finalFocus?: DialogPrimitive.Popup.Props["finalFocus"];
};

/**
 * Le seul mécanisme de confirmation des gestes destructifs de l'administration
 * (#499, `ADM-8`).
 *
 * **Le `Dialog` du produit, jamais le `confirm` du navigateur** : ce dernier
 * n'est ni traduisible, ni stylable, ni testable au même titre. Quatre
 * mécanismes coexistaient pour un même verbe ; il n'en reste qu'un.
 *
 * Deux formes d'appel pour un seul rendu — celle-ci, déclarative, pour les
 * gestes qui chiffrent leur impact avant d'agir ; `useDangerConfirm` pour les
 * gestes simples, qui appelaient `window.confirm`.
 *
 * Vit dans `components/admin/` et non dans `ui/` ou `tcn/` : la quasi-totalité
 * de ses appelants sont sous `/admin`, ce qui laisse intacte la frontière
 * gelée par #460 — seule exception, `app/benevoles/page.tsx` depuis #490, qui
 * monte son propre `DangerConfirmProvider` (`app/benevoles/layout.tsx`) plutôt
 * que d'ajouter un second mécanisme de confirmation hors back-office. Seconde
 * exception depuis #739 : `CourseSourcesPanel` (`components/courses/`)
 * importe `DangerConfirm` — jamais `useDangerConfirm` — parce qu'il se rend
 * aussi sur la page publique de l'épreuve, hors de tout `DangerConfirmProvider`
 * (monté seulement sous `/admin`, `/encadrement`, `/benevoles` et `/benevolat`) ; la forme déclarative ne
 * dépend d'aucun provider, donc aucun second mécanisme n'est ajouté.
 */
export function DangerConfirm({
  open,
  onOpenChange,
  titre,
  description,
  avertissement,
  motDeConfirmation,
  actionBloquee = false,
  libelleAction = "Supprimer définitivement",
  libelleAnnulation = "Renoncer",
  actionNeutre = false,
  enAttente = false,
  onConfirm,
  children,
  finalFocus,
}: DangerConfirmProps) {
  const [saisie, setSaisie] = useState("");
  const champ = useId();

  // La saisie ne survit pas à une fermeture : rouvrir sur un mot déjà tapé
  // rendrait le garde-fou décoratif.
  useEffect(() => {
    if (!open) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setSaisie("");
    }
  }, [open]);

  const motManquant = motDeConfirmation !== undefined && saisie !== motDeConfirmation;

  return (
    // Pendant le geste, ni « Renoncer » ni Échap : fermer laisserait croire que
    // rien ne s'est passé, alors que la requête part quand même.
    <Dialog open={open} onOpenChange={(ouvert) => (ouvert || !enAttente) && onOpenChange(ouvert)}>
      <DialogContent finalFocus={finalFocus} className="max-h-[85dvh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="pr-8 leading-snug">{titre}</DialogTitle>
          {/* L'avertissement vit **dans** la description : Base UI câble
              `aria-describedby` sur elle seule, et c'est la seule phrase du
              dialog particulière à *ce* clic-ci (#499, revue de fin de
              branche). Un `<span>` porte la mise en évidence visuelle sans
              rompre `aria-describedby` comme le ferait un second `<p>`. */}
          {(description || avertissement) && (
            <DialogDescription>
              {avertissement && (
                <span className="mb-1 block font-medium text-destructive">{avertissement}</span>
              )}
              {description}
            </DialogDescription>
          )}
        </DialogHeader>

        {children}

        {motDeConfirmation !== undefined && !actionBloquee && (
          <label className="block space-y-1 text-sm" htmlFor={champ}>
            Tapez <strong>{motDeConfirmation}</strong> pour activer la confirmation.
            <Input
              id={champ}
              value={saisie}
              onChange={(e) => setSaisie(e.target.value)}
              autoComplete="off"
              spellCheck={false}
            />
          </label>
        )}

        <DialogFooter>
          <Button
            variant="outline"
            className="tcn-cible-tactile"
            onClick={() => onOpenChange(false)}
            disabled={enAttente}
          >
            {libelleAnnulation}
          </Button>
          <Button
            variant={actionNeutre ? "default" : "destructive"}
            className="tcn-cible-tactile"
            onClick={() => void onConfirm()}
            disabled={enAttente || actionBloquee || motManquant}
          >
            {libelleAction}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export type DemandeDeConfirmation = {
  titre: string;
  description?: ReactNode;
  avertissement?: ReactNode;
  libelleAction?: string;
  libelleAnnulation?: string;
  actionNeutre?: boolean;
};

const DangerConfirmContext = createContext<
  ((demande: DemandeDeConfirmation) => Promise<boolean>) | null
>(null);

/**
 * Le dialog partagé des gestes simples — ceux qui n'ont pas d'impact à chiffrer.
 *
 * Un provider et non un `useState` par tableau : sans lui, chaque tableau
 * porterait l'état d'ouverture **et** la ligne visée, dupliqués autant de fois
 * qu'il y a d'écrans. Monté dans `app/admin/layout.tsx`, pas à la racine du
 * site : jusqu'à #490, tous les appelants étaient sous `/admin`. Depuis,
 * `app/benevoles/layout.tsx` en monte un second, propre à cette route — pas de
 * provider partagé à la racine pour un mécanisme que le reste du site
 * n'utilise pas.
 */
export function DangerConfirmProvider({ children }: { children: ReactNode }) {
  const [enCours, setEnCours] = useState<{
    demande: DemandeDeConfirmation;
    resoudre: (verdict: boolean) => void;
  } | null>(null);

  const confirmer = useCallback(
    (demande: DemandeDeConfirmation) =>
      new Promise<boolean>((resoudre) => setEnCours({ demande, resoudre })),
    [],
  );

  function repondre(verdict: boolean) {
    enCours?.resoudre(verdict);
    setEnCours(null);
  }

  return (
    <DangerConfirmContext.Provider value={confirmer}>
      {children}
      {enCours && (
        <DangerConfirm
          open
          onOpenChange={(ouvert) => {
            // Échap et clic hors du dialog passent par ici : les deux valent un
            // renoncement, sans quoi la promesse ne se résoudrait jamais et
            // l'appelant resterait suspendu.
            if (!ouvert) repondre(false);
          }}
          titre={enCours.demande.titre}
          description={enCours.demande.description}
          avertissement={enCours.demande.avertissement}
          libelleAction={enCours.demande.libelleAction}
          libelleAnnulation={enCours.demande.libelleAnnulation}
          actionNeutre={enCours.demande.actionNeutre}
          onConfirm={() => repondre(true)}
        />
      )}
    </DangerConfirmContext.Provider>
  );
}

/**
 * Remplace `window.confirm` un pour un :
 * `if (!(await confirmer({ titre, description, libelleAction }))) return;`
 */
export function useDangerConfirm() {
  const confirmer = useContext(DangerConfirmContext);
  if (!confirmer) {
    throw new Error("useDangerConfirm exige un DangerConfirmProvider au-dessus de lui.");
  }
  return confirmer;
}
