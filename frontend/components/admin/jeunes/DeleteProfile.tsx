"use client";
import { useEffect, useRef } from "react";
import { useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { useDangerConfirm } from "@/components/admin/DangerConfirm";
import { useDeleteProfile } from "@/lib/queries/admin/youth";
import { queryKeys } from "@/lib/queries/keys";
import { motCompte, plural } from "@/lib/utils/format";

/** L'effacement d'un profil à la demande (#1966), puis le retour à la liste. */
export function DeleteProfile({
  profileId,
  name,
  notedSessions,
}: {
  profileId: number;
  name: string;
  notedSessions: number;
}) {
  const supprimer = useDeleteProfile();
  const confirmer = useDangerConfirm();
  const router = useRouter();
  const qc = useQueryClient();
  const efface = useRef(false);

  // Le détail effacé quitte le cache au démontage : plus tôt, la fiche encore
  // affichée le redemanderait et afficherait « Profil introuvable ».
  useEffect(
    () => () => {
      if (efface.current) qc.removeQueries({ queryKey: queryKeys.profile(profileId) });
    },
    [qc, profileId],
  );

  async function retirer() {
    if (
      !(await confirmer({
        titre: `Supprimer le profil de ${name} ?`,
        description:
          "Le profil, son journal, ses tests, ses groupes et ses présences sont effacés définitivement. Les notes de séance restent : relisez celles qui citent ce jeune." +
          (notedSessions > 0
            ? ` ${motCompte(notedSessions, "séance")} avec une note ${plural(notedSessions, "est listée", "sont listées")} sur la fiche : ${plural(notedSessions, "ouvrez-la", "ouvrez-les")} avant de supprimer, la liste disparaît avec le profil.`
            : ""),
      }))
    ) {
      return;
    }
    try {
      await supprimer.mutateAsync(profileId);
      efface.current = true;
      toast.success("Profil supprimé.");
      router.replace("/encadrement/jeunes");
    } catch (e) {
      toast.error((e as Error).message);
    }
  }

  return (
    <Button
      size="sm"
      variant="destructive"
      // Posé hors carte : l'anneau `destructive` n'y atteint pas 3:1.
      className="tcn-cible-tactile focus-visible:ring-ring"
      disabled={supprimer.isPending || supprimer.isSuccess}
      onClick={() => void retirer()}
    >
      Supprimer le profil
    </Button>
  );
}
