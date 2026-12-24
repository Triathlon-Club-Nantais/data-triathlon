"use client";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { UnconfirmedSend } from "@/components/admin/jeunes/UnconfirmedSend";
import { mayHaveBeenWritten, useSendLogEntry } from "@/lib/queries/admin/youth";

/**
 * Note sur un jeune, pendant l'appel (#869, US3) — délègue **tel quel** au
 * journal de bord déjà posé par #867 (`POST /admin/profiles/{id}/log-entries`,
 * `useSendLogEntry`) : aucun second mécanisme de notes, cf.
 * `research.md` D3 de la feature.
 */
export function AjouterNoteJeuneDialog({
  profileId,
  jeuneNom,
  texte,
  onTexteChange,
  envoi,
  onEnvoi,
  douteux,
  onDoute,
  open,
  onOpenChange,
}: {
  profileId: number;
  jeuneNom: string;
  /** Brouillon tenu par l'appelant, pour survivre à la fermeture. */
  texte: string;
  onTexteChange: (texte: string) => void;
  /** Envoi en cours, tenu par l'appelant : fermer puis rouvrir n'envoie pas deux fois. */
  envoi: boolean;
  onEnvoi: (envoi: boolean) => void;
  /** Texte d'un envoi resté sans réponse sûre : le serveur l'a peut-être enregistré. */
  douteux?: string;
  onDoute: (texte?: string) => void;
  open: boolean;
  onOpenChange: (ouvert: boolean) => void;
}) {
  const send = useSendLogEntry();
  // Le champ suit un état local : le cache prévient React en différé, ce qui renverrait le curseur à la fin.
  const [draft, setDraft] = useState(texte);
  // La fin d'un envoi, même lancé avant la réouverture, reprend le texte de l'appelant.
  const [sending, setSending] = useState(envoi);
  if (sending !== envoi) {
    setSending(envoi);
    setDraft(texte);
  }

  async function enregistrer(evenement: React.SyntheticEvent) {
    evenement.preventDefault();
    if (envoi || !draft.trim()) return;
    onEnvoi(true);
    const note = draft.trim();
    try {
      const ecrite = await send(profileId, note, douteux);
      toast.success(ecrite ? "Cette note était déjà dans le journal de bord." : "Note ajoutée au journal de bord.");
      onDoute(undefined);
      onTexteChange("");
      onOpenChange(false);
    } catch (e) {
      if (mayHaveBeenWritten(e)) onDoute(note);
      toast.error((e as Error).message);
    } finally {
      onEnvoi(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Note pour {jeuneNom}</DialogTitle>
          <DialogDescription>
            Versée au journal de bord de son profil, datée d&apos;aujourd&apos;hui.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={enregistrer} className="space-y-2">
          <Label htmlFor="appel-note-jeune">Note</Label>
          <Textarea
            id="appel-note-jeune"
            value={draft}
            readOnly={envoi}
            onChange={(e) => {
              setDraft(e.target.value);
              onTexteChange(e.target.value);
            }}
            placeholder="Ce qui vaut la peine d'être noté après cette séance."
          />
          {douteux !== undefined && !envoi && <UnconfirmedSend />}
          <Button type="submit" size="sm" className="max-sm:min-h-11" disabled={envoi || !draft.trim()}>
            Enregistrer
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}
