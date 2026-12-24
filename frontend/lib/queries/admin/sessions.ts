import { useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api/client";
import { queryKeys } from "../keys";

// ── Révocation d'urgence des sessions (#169) ─────────────────────────────────

/**
 * Ferme des sessions : toutes sans argument, celles d'une adresse sinon.
 *
 * Invalide la **session**, comme `useLogout`. On avait d'abord cru qu'il ne
 * fallait rien invalider, « tout refetch rendant 401 ». C'est faux là où ça
 * compte : `useSession` traduit un 401 en `null`, par contrat, et le refetch
 * donne donc l'état anonyme correct. Sans lui, la navigation client vers
 * `/login` laisse `AppNav` et `UserMenu` montés dans le layout racine, avec le
 * nom, l'avatar et tout le menu d'administration — un écran d'apparence
 * connectée, exactement ce qu'on cherche à éviter.
 *
 * Invalide aussi la liste des accès : `has_account` n'y bouge pas, mais une
 * portée d'adresse peut viser sa propre adresse, et la ligne doit se relire
 * dans le même état que la topbar.
 */
export function useRevokeSessions() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (email?: string) => apiClient.revokeSessions(email),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.session() });
      qc.invalidateQueries({ queryKey: queryKeys.allowedEmails() });
    },
  });
}
