"use client";
import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { useUpdateTrainingSession } from "@/lib/queries/admin/youth";
import { queryKeys } from "@/lib/queries/keys";
import { useMemoire } from "@/lib/queries/useMemoire";
import type { TrainingSessionDetail } from "@/lib/types";

/**
 * La note de séance (#869, US3) — texte libre rattaché à l'entraînement
 * entier, rapport de l'encadrant. Distincte du journal de bord d'un jeune
 * (`AjouterNoteJeuneDialog`, réutilise #867).
 *
 * Une soumission blanche sur une séance sans note **n'écrit rien**. Sur une
 * note déjà enregistrée, elle l'efface en envoyant `""`, la forme que prend
 * « pas de note » côté modèle (`TrainingSession.note`, `NOT NULL`).
 */
export function NoteSeanceForm({
  sessionId,
  note,
  peutEcrire,
  onEnregistree,
}: {
  sessionId: number;
  note: string;
  peutEcrire: boolean;
  onEnregistree?: () => void;
}) {
  // Seule la saisie vit ici : un champ laissé tel quel suit la note du serveur,
  // qu'un autre encadrant a pu écrire entre-temps.
  // En mémoire comme les brouillons des notes de jeunes : la saisie survit à une visite de profil.
  const [memoire, memoriser] = useMemoire<string | null>(queryKeys.appelLocal("note-seance", sessionId), null);
  // Le champ suit un état local : le cache prévient React en différé, ce qui renverrait le curseur à la fin.
  const [draft, setDraft] = useState(memoire);
  if (draft === note) setDraft(null);
  useEffect(() => {
    if (memoire === note) memoriser(() => null);
  });
  const client = useQueryClient();
  const valeur = draft ?? note;
  const modifier = useUpdateTrainingSession();

  const vide = !valeur.trim();
  const rienAEnregistrer = vide && !note.trim();

  async function enregistrer(evenement: React.SyntheticEvent) {
    evenement.preventDefault();
    if (rienAEnregistrer) return;
    try {
      const envoye = vide ? "" : valeur;
      await modifier.mutateAsync({ id: sessionId, champs: { note: envoye } });
      // Enregistré : un brouillon gardé masquerait ensuite la note d'un collègue.
      client.setQueryData<TrainingSessionDetail | null>(
        queryKeys.trainingSession(sessionId),
        (seance) => seance && { ...seance, note: envoye },
      );
      const oublier = (actuel: string | null) => (actuel === valeur ? null : actuel);
      memoriser(oublier);
      setDraft(oublier);
      onEnregistree?.();
      toast.success("Note de séance enregistrée.");
    } catch (e) {
      toast.error((e as Error).message);
    }
  }

  if (!peutEcrire) {
    if (!note) return null;
    return (
      <div className="space-y-1">
        <div className="font-medium">Note de séance</div>
        <p className="whitespace-pre-wrap text-sm">{note}</p>
      </div>
    );
  }

  return (
    <form onSubmit={enregistrer} className="space-y-2">
      <Label htmlFor="appel-note-seance">Note de séance</Label>
      <Textarea
        id="appel-note-seance"
        value={valeur}
        onChange={(e) => {
          setDraft(e.target.value);
          memoriser(() => e.target.value);
        }}
        placeholder="Observations sur la séance, incidents à signaler…"
        aria-describedby="appel-note-seance-aide"
      />
      <p id="appel-note-seance-aide" className="text-xs text-muted-foreground">
        Ne nommez aucun enfant ici : ce qui concerne un jeune se note dans le journal de son profil.
      </p>
      {draft !== null && draft !== note && <p className="text-sm">Note non enregistrée.</p>}
      <Button type="submit" className="max-sm:min-h-11" size="sm" disabled={modifier.isPending || rienAEnregistrer}>
        Enregistrer la note
      </Button>
    </form>
  );
}
