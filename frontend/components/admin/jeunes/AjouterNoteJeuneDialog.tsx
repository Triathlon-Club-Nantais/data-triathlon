"use client";
import { useQueryClient } from "@tanstack/react-query";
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
import { ApiError, apiClient } from "@/lib/api/client";
import { useAddProfileLogEntry } from "@/lib/queries/admin/youth";
import { queryKeys } from "@/lib/queries/keys";
import { localToday } from "@/lib/utils/date";

/**
 * Note sur un jeune, pendant l'appel (#869, US3) — délègue **tel quel** au
 * journal de bord déjà posé par #867 (`POST /admin/profiles/{id}/log-entries`,
 * `useAddProfileLogEntry`) : aucun second mécanisme de notes, cf.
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
  const ajouter = useAddProfileLogEntry();
  const client = useQueryClient();

  async function enregistrer(evenement: React.SyntheticEvent) {
    evenement.preventDefault();
    if (envoi || !texte.trim()) return;
    onEnvoi(true);
    const note = texte.trim();
    try {
      // Relu avant de renvoyer : sans cela, une réponse perdue donne une entrée en double.
      const ecrite =
        douteux === note &&
        (await apiClient.getProfile(profileId)).log_entries?.some(
          (entree) => entree.text === note && entree.entry_date === localToday(),
        );
      if (ecrite) client.invalidateQueries({ queryKey: queryKeys.profile(profileId) });
      else await ajouter.mutateAsync({ id: profileId, text: note });
      toast.success(ecrite ? "Cette note était déjà dans le journal de bord." : "Note ajoutée au journal de bord.");
      onDoute(undefined);
      onTexteChange("");
      onOpenChange(false);
    } catch (e) {
      // Seul un 4xx prouve que rien n'a été écrit.
      if (!(e instanceof ApiError && e.status >= 400 && e.status < 500)) onDoute(note);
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
            value={texte}
            readOnly={envoi}
            onChange={(e) => onTexteChange(e.target.value)}
            placeholder="Ce qui vaut la peine d'être noté après cette séance."
          />
          {douteux !== undefined && !envoi && (
            <p role="alert" className="text-sm">
              Envoi non confirmé : la note est peut-être déjà au journal. Réessayez sans la modifier, le journal sera
              vérifié avant l&apos;envoi.
            </p>
          )}
          <Button type="submit" size="sm" disabled={envoi || !texte.trim()}>
            Enregistrer
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}
