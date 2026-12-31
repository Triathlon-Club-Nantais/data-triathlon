"use client";
import { useState } from "react";
import { toast } from "sonner";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/ui/empty-state";
import { useAdminUsers, useGrantRole, useRevokeRole } from "@/lib/queries/admin/roles";
import { useSession } from "@/lib/queries/auth";
import { useRolesAttribuables } from "@/lib/roles";
import { QUEUE_CARDS_BELOW_44REM, QUEUE_FOCUS, useQueueFocus } from "@/components/admin/queue-cards";
import { AddFromList } from "@/components/admin/AddFromList";
import { useDangerConfirm } from "@/components/admin/DangerConfirm";
import { messageDeRefus } from "@/lib/api/refus";
import { formatDate } from "@/lib/utils/date";
import { motCompte } from "@/lib/utils/format";
import { foldAccents } from "@/lib/utils/text";
import type { AdminUser, SessionRole } from "@/lib/types";

/**
 * Ce que dit un refus ici : sans distinction, l'écran laisserait croire que
 * **personne** n'a de compte, c'est-à-dire que le club n'a aucun administrateur.
 */
const REFUS = { sujet: "utilisateurs", action: "consulter les utilisateurs" };

export function UserRolesTable() {
  const { data, isPending, error } = useAdminUsers();
  // `users:read` ouvre la liste ; les deux écritures — `POST` et
  // `DELETE /admin/users/{id}/roles` — exigent `roles:assign`, attribuable
  // séparément. `useRolesAttribuables` répond déjà à la question, pour les deux
  // guichets qui la posent : la poser une seconde fois ici les ferait diverger.
  const { roles, accordable, peutAttribuer } = useRolesAttribuables();
  const attribuer = useGrantRole();
  const retirer = useRevokeRole();
  const confirmerLeDanger = useDangerConfirm();
  const session = useSession();
  const [recherche, setRecherche] = useState("");
  const [file, refocus] = useQueueFocus();

  async function oter(utilisateur: AdminUser, role: SessionRole) {
    // Un retrait de rôle ôte des pouvoirs : il se confirme, nommément, comme le
    // retrait d'une adresse autorisée dont la gravité est comparable (#499,
    // ADM-9). Il partait jusqu'ici au premier clic, sans annulation.
    //
    // L'avertissement se borne à ce que le front sait avec certitude — « c'est
    // vous ». Le serveur, lui, refuse par un 409 que l'organisation perde son
    // dernier administrateur actif (`admin_roles.py:182`) : ce prédicat-là est
    // le sien, le recalculer ici le ferait diverger au premier ajustement.
    const cEstMoi = session.data?.id === utilisateur.id;
    if (
      !(await confirmerLeDanger({
        titre: `Retirer le rôle « ${role.name} » à « ${utilisateur.display_name} » ?`,
        description:
          "Les pouvoirs que ce rôle lui donnait ne s'appliqueront plus dès la requête suivante.",
        avertissement: cEstMoi ? (
          <>
            <strong>Ce rôle est le vôtre.</strong> Vous pourriez perdre l&apos;accès à cet écran.
          </>
        ) : undefined,
        libelleAction: "Retirer le rôle",
      }))
    ) {
      return;
    }
    try {
      await retirer.mutateAsync({ userId: utilisateur.id, roleId: role.id });
      toast.success(`Rôle « ${role.name} » retiré à ${utilisateur.display_name}.`);
      // La croix qui portait le focus disparaît avec le rôle.
      refocus();
    } catch (e) {
      // Le 409 du dernier administrateur porte son message côté serveur, déjà
      // en français ; le front le rend tel quel plutôt que d'en inventer un
      // second, et la liste reste inchangée.
      toast.error((e as Error).message);
    }
  }

  if (isPending) return <Skeleton className="h-40 w-full" />;
  if (error) return <EmptyState {...messageDeRefus(error, REFUS)} />;
  if (!data || data.length === 0) {
    return (
      <EmptyState
        title="Aucun utilisateur"
        description="Un compte naît de la première connexion réussie d'une adresse vérifiée."
      />
    );
  }

  const terme = foldAccents(recherche.trim());
  const visibles = data.filter((utilisateur) =>
    foldAccents(`${utilisateur.display_name} ${utilisateur.email}`).includes(terme),
  );

  return (
    <div className="space-y-4">
      {/* Un écran privé de ses deux contrôles ressemble à un écran cassé : la
          phrase dit lequel des deux manque, plutôt que de laisser deviner.
          Même formulation que `RolePermissionsEditor`, même libellé de pouvoir
          que l'inventaire de `core/permissions.py`. */}
      {!peutAttribuer && (
        <p className="text-sm text-[var(--tcn-text-faint)]">
          Cet écran est en consultation : attribuer ou retirer un rôle demande le pouvoir
          « Attribuer les rôles ».
        </p>
      )}
      <div className="space-y-1.5">
        <Label htmlFor="recherche-utilisateur">Rechercher un utilisateur</Label>
        <Input
          id="recherche-utilisateur"
          type="search"
          className="tcn-cible-tactile"
          placeholder="Nom ou adresse"
          value={recherche}
          onChange={(e) => setRecherche(e.target.value)}
        />
      </div>
      <p role="status" className="text-sm">
        {motCompte(visibles.length, "utilisateur")}
        {terme && ` sur ${data.length}`}
      </p>
      <div
        ref={file}
        tabIndex={-1}
        role="group"
        aria-label="Rôles des utilisateurs"
        className={QUEUE_FOCUS}
      >
        <Card className="@container p-0">
          <Table role="table" className={QUEUE_CARDS_BELOW_44REM}>
            <TableHeader role="rowgroup">
              <TableRow role="row">
                <TableHead role="columnheader">Utilisateur</TableHead>
                <TableHead role="columnheader">Rôles</TableHead>
                {peutAttribuer && <TableHead role="columnheader">Attribuer</TableHead>}
                <TableHead role="columnheader">Inscrit le</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody role="rowgroup">
              {visibles.length === 0 && (
                <TableRow role="row">
                  <TableCell role="cell" colSpan={peutAttribuer ? 4 : 3} className="text-[var(--tcn-text-faint)]">
                    <div className="flex flex-wrap items-center gap-2">
                      <span>Aucun utilisateur ne correspond à cette recherche.</span>
                      <Button size="sm" variant="outline" className="tcn-cible-tactile" onClick={() => setRecherche("")}>
                        Effacer la recherche
                      </Button>
                    </div>
                  </TableCell>
                </TableRow>
              )}
              {visibles.map((utilisateur) => {
                const disponibles = roles.filter(
                  (role) => !utilisateur.roles.some((porte) => porte.id === role.id),
                );
                return (
                  <TableRow role="row" key={utilisateur.id}>
                    {/* Les cellules `ui/table` ne passent pas à la ligne : une longue adresse poussait « Attribuer » hors écran. */}
                    <TableCell role="cell" className="whitespace-normal wrap-anywhere @min-[44rem]:min-w-44">
                      <div className="flex items-center gap-2 @max-[44rem]:flex-wrap">
                        <div>
                          <div className="font-medium">{utilisateur.display_name}</div>
                          <div className="text-[var(--tcn-text-faint)] text-xs">
                            {utilisateur.email}
                          </div>
                        </div>
                        {!utilisateur.is_active && (
                          // Effet d'un retrait de la liste d'autorisation (#170) :
                          // le compte et ses rôles survivent, la connexion non.
                          <Badge variant="destructive">Désactivé</Badge>
                        )}
                        {utilisateur.is_system_account && (
                          <Badge variant="outline">Compte système</Badge>
                        )}
                      </div>
                    </TableCell>
                    <TableCell role="cell" className="whitespace-normal">
                      <span className="text-[var(--tcn-text-faint)] block text-xs @min-[44rem]:hidden">Rôles</span>
                      {utilisateur.roles.length === 0 ? (
                        <span className="text-[var(--tcn-text-faint)]">—</span>
                      ) : (
                        <div className="flex flex-wrap gap-1">
                          {utilisateur.roles.map((role) => (
                            // 28 px au moins : le badge grandit avec la croix — sans
                            // quoi `overflow-hidden` (badge, `h-5` par défaut) la
                            // retaillerait à sa taille d'origine, 16 px (#479).
                            <Badge
                              key={role.id}
                              variant="secondary"
                              // En cartes, la croix prend 44 px et le libellé passe à la ligne.
                              className="h-auto min-h-7 max-w-full shrink gap-1 pr-1 whitespace-normal @max-[44rem]:min-h-11 @max-[44rem]:pr-0"
                            >
                              {role.name}
                              {peutAttribuer && (
                                <Button
                                  size="icon-xs"
                                  variant="ghost"
                                  // `ghost` au repos, `destructive` au survol et
                                  // au focus : c'est la seule exception à la
                                  // règle de couleur (#499), et elle tient à la
                                  // densité — une croix par badge, plusieurs
                                  // badges par ligne. En rouge permanent, plus
                                  // rien ne ressort du tableau ; là, le rouge
                                  // arrive au moment où l'on vise.
                                  className="rounded-full p-0 text-xs @max-[44rem]:w-11 @max-[44rem]:min-w-11 hover:bg-destructive/10 hover:text-destructive focus-visible:bg-destructive/10 focus-visible:text-destructive"
                                  aria-label={`Retirer le rôle ${role.name} de ${utilisateur.display_name}`}
                                  onClick={() => oter(utilisateur, role)}
                                >
                                  ×
                                </Button>
                              )}
                            </Badge>
                          ))}
                        </div>
                      )}
                    </TableCell>
                    {peutAttribuer && (
                      // « Attribuer » garde sa largeur : la liste prend le reste et montre le rôle choisi.
                      // Liste bornée : sinon le plus long nom de rôle élargit tout le tableau.
                      <TableCell role="cell" className="@max-[44rem]:[&_button]:flex-none! [&_select]:w-48">
                        {utilisateur.is_system_account ? (
                          // Le serveur refuse tout rôle à ce compte (#1112) : le
                          // dire avant le clic plutôt que de proposer un geste en 409.
                          <span className="text-[var(--tcn-text-faint)] text-sm">
                            Aucun rôle possible
                          </span>
                        ) : (
                          <AddFromList
                            label={`Attribuer un rôle à ${utilisateur.display_name}`}
                            hideLabel
                            placeholder="Choisir un rôle…"
                            options={disponibles.map((role) => ({
                              value: role.id,
                              label: role.name,
                              disabled: !accordable(role),
                            }))}
                            action="Attribuer"
                            actionName={`Attribuer le rôle choisi à ${utilisateur.display_name}`}
                            success={(roleId) =>
                              `Rôle « ${roles.find((role) => role.id === roleId)?.name} » attribué à ${utilisateur.display_name}.`
                            }
                            onAdd={(roleId) => attribuer.mutateAsync({ userId: utilisateur.id, roleId })}
                          />
                        )}
                      </TableCell>
                    )}
                    <TableCell role="cell">
                      <span className="@min-[44rem]:hidden">Inscrit le </span>
                      {formatDate(utilisateur.created_at)}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </Card>
      </div>
    </div>
  );
}
