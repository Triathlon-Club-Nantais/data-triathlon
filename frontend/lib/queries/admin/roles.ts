import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/lib/api/client";
import { queryKeys } from "../keys";
import type { RoleCreate, RoleUpdate } from "@/lib/types";

// ── Rôles des utilisateurs (#239) ────────────────────────────────────────────

export function useAdminUsers() {
  return useQuery({
    queryKey: queryKeys.adminUsers(),
    queryFn: () => apiClient.listAdminUsers(),
    // Même raison que `useRoles` : l'écran des groupes (#241) lit cette liste
    // pour choisir qui ajouter, alors que sa propre garde est `groups:assign`.
    // Un porteur de ce seul pouvoir prend un 403 ici, que trois essais ne
    // changeront pas.
    retry: false,
  });
}

/**
 * La liste des rôles, **partagée** par l'attribution (#239) et la composition
 * (#240). Une seconde clé donnerait deux caches de la même ressource, dont l'un
 * afficherait un nom ou un `holders` que l'autre vient de changer.
 */
export function useRoles() {
  return useQuery({
    queryKey: queryKeys.roles(),
    queryFn: () => apiClient.listRoles(),
    // `/admin/acces` lit l'inventaire pour son sélecteur alors que sa propre
    // garde est `allowed_emails:manage` : un porteur de ce seul pouvoir prend un
    // 403 ici. Le réessayer trois fois n'y changera rien.
    retry: false,
  });
}

/**
 * Les deux écritures invalident **aussi** `roles()` : `RoleRead.holders` compte
 * les porteurs, et l'écran voisin (#240) l'affiche.
 */
export function useGrantRole() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ userId, roleId }: { userId: number; roleId: number }) =>
      apiClient.grantRole(userId, roleId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.adminUsers() });
      qc.invalidateQueries({ queryKey: queryKeys.roles() });
    },
  });
}

export function useRevokeRole() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ userId, roleId }: { userId: number; roleId: number }) =>
      apiClient.revokeRole(userId, roleId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.adminUsers() });
      qc.invalidateQueries({ queryKey: queryKeys.roles() });
    },
  });
}

// ── Composition des rôles (#115, écran #240) ─────────────────────────────────

/**
 * L'inventaire des pouvoirs, **déjà regroupé par fonctionnalité** par le serveur.
 *
 * `staleTime: Infinity` : il est servi depuis le code Python
 * (`core/permissions.py`), sans table ni migration — il ne peut changer qu'au
 * déploiement, et le redemander pendant une session ne rendrait jamais rien de
 * neuf.
 *
 * `retry: false`, comme `useRoles` : un 403 est une réponse, pas une panne. Le
 * réessayer trois fois retarde d'autant le message d'accès refusé.
 */
export function useAdminPermissions() {
  return useQuery({
    queryKey: queryKeys.adminPermissions(),
    queryFn: () => apiClient.listPermissions(),
    staleTime: Infinity,
    retry: false,
  });
}

/**
 * Les trois gestes de composition périment **les rôles, la session et les
 * utilisateurs**.
 *
 * La session, parce que recomposer un rôle qu'on porte soi-même est le cas
 * nominal — c'est le seul rôle qu'un administrateur ait toujours sous la main.
 * Sans elle, `session.permissions` reste sur l'ancien état et la grille continue
 * de figer des cases que l'on porte désormais.
 *
 * Les utilisateurs, parce que `UserRolesTable` (#239) affiche le **nom** des
 * rôles attribués : c'est le symétrique exact de ce que font `useGrantRole` et
 * `useRevokeRole` sur `roles()` pour le compte de porteurs.
 */
function useRoleMutation<TVariables, TData>(
  mutationFn: (variables: TVariables) => Promise<TData>,
) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.roles() });
      qc.invalidateQueries({ queryKey: queryKeys.session() });
      qc.invalidateQueries({ queryKey: queryKeys.adminUsers() });
    },
  });
}

export function useCreateRole() {
  return useRoleMutation((body: RoleCreate) => apiClient.createRole(body));
}

export function useUpdateRole() {
  return useRoleMutation(({ id, champs }: { id: number; champs: RoleUpdate }) =>
    apiClient.updateRole(id, champs),
  );
}

export function useDeleteRole() {
  return useRoleMutation((id: number) => apiClient.deleteRole(id));
}
