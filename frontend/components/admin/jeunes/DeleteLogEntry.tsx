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
}: {
  profileId: number;
  entryId: number;
  entryDate: string;
}) {
  const supprimer = useDeleteProfileLogEntry();
  const confirmer = useDangerConfirm();

  async function retirer() {
    if (
      !(await confirmer({
        titre: "Supprimer cette entrée ?",
        description: `L'entrée du ${formatDate(entryDate)} sera supprimée définitivement du journal.`,
        libelleAction: "Supprimer",
      }))
    ) {
      return;
    }
    try {
      await supprimer.mutateAsync({ id: profileId, entryId });
      toast.success("Entrée supprimée.");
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
      onClick={() => void retirer()}
    >
      Supprimer
    </Button>
  );
}
