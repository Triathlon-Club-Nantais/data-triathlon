"use client";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { useDangerConfirm } from "@/components/admin/DangerConfirm";
import { useDeleteProfileLogEntry } from "@/lib/queries/admin/youth";
import { formatDate } from "@/lib/utils/date";

/** Retirer une entrée du journal, versée par erreur par exemple (#1966). */
export function DeleteLogEntry({
  profileId,
  entryId,
  entryDate,
  entryText,
}: {
  profileId: number;
  entryId: number;
  entryDate: string;
  entryText: string;
}) {
  const supprimer = useDeleteProfileLogEntry();
  const confirmer = useDangerConfirm();

  const debut = entryText.length > 80 ? `${entryText.slice(0, 80)}…` : entryText;

  async function retirer() {
    if (
      !(await confirmer({
        titre: "Supprimer cette entrée ?",
        description: `L'entrée du ${formatDate(entryDate)}, « ${debut} », sera supprimée définitivement du journal.`,
        libelleAction: "Supprimer",
      }))
    ) {
      return;
    }
    try {
      await supprimer.mutateAsync({ id: profileId, entryId });
      toast.success("Entrée supprimée.");
      // La ligne disparaît avec ce bouton : sans cela le focus retombe en haut de page.
      document.getElementById("jeune-journal")?.focus();
    } catch (e) {
      toast.error((e as Error).message);
    }
  }

  return (
    <Button
      size="sm"
      variant="ghost"
      className="tcn-cible-tactile"
      disabled={supprimer.isPending}
      aria-label={`Supprimer l'entrée du ${formatDate(entryDate)}`}
      aria-describedby={`jeune-entree-${entryId}`}
      onClick={() => void retirer()}
    >
      Supprimer
    </Button>
  );
}
