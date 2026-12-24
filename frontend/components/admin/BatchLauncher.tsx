"use client";
import { useState } from "react";
import { toast } from "sonner";
import { useDangerConfirm } from "@/components/admin/DangerConfirm";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { providerLabel } from "@/lib/labels";
import { useBatchRuns, useLaunchBatch, useProviders } from "@/lib/queries/batches";
import { useSession } from "@/lib/queries/auth";
import type { RescrapeLaunch } from "@/lib/types";

/** Valeur du choix « tous les fournisseurs » : `""` n'est pas une valeur de Select. */
const TOUS = "all";

/**
 * Lancement d'une reprise filtrée (#47).
 *
 * **Aucun champ pour la base visée.** Elle vient du réglage de l'instance : un
 * champ ici permettrait à l'administration de la preview d'écrire chez les
 * adhérents, et le backend refuse d'ailleurs un `target` reçu du client.
 *
 * **Le fournisseur se choisit dans une liste, mais le front n'en tient aucune.**
 * Elle vient de `GET /scrape/providers`, donc du même registre que la
 * validation du lancement : impossible de proposer un nom que le batch
 * refuserait, ou d'ignorer un provider ajouté depuis (la copie en dur qu'avait
 * le front avait divergé, cf. `ProviderDetector`). Le 422 reste utile : il
 * nomme le fautif si l'API refuse malgré tout.
 */
export function BatchLauncher() {
  const session = useSession();
  const peutLire = session.data?.permissions.includes("batch:read") ?? false;
  // N'interroger la liste que si la session sait la lire : sinon l'écran
  // afficherait un bloc en 403 à la place de l'état courant.
  const { data: runs } = useBatchRuns(peutLire);
  const { data: providers } = useProviders();
  const lancer = useLaunchBatch();
  const confirmer = useDangerConfirm();

  const [provider, setProvider] = useState(TOUS);
  const [olderThan, setOlderThan] = useState("");
  const [limit, setLimit] = useState("");
  const [dryRun, setDryRun] = useState(false);

  const enCours = (runs ?? []).some((run) =>
    ["pending", "running"].includes(run.state),
  );

  const soumettre = async (evenement: React.FormEvent) => {
    evenement.preventDefault();
    // Entrée dans un champ soumet encore le formulaire quand le bouton est inactif.
    if (enCours || lancer.isPending) return;
    // Les champs vides ne partent pas : `older_than: 0` serait refusé par la
    // borne, et « Tous » n'est pas un fournisseur.
    const options: RescrapeLaunch = { mode: "rescrape", dry_run: dryRun };
    if (provider !== TOUS) options.provider = provider;
    if (olderThan.trim()) options.older_than = Number(olderThan);
    if (limit.trim()) options.limit = Number(limit);

    const sansLimite = !options.provider && !options.older_than && !options.limit;
    if (
      sansLimite &&
      !dryRun &&
      !(await confirmer({
        titre: "Reprendre toutes les épreuves ?",
        description:
          "Aucun filtre n'est posé : la reprise porte sur toutes les épreuves ayant une source active, relues auprès de leur fournisseur pour mettre à jour leurs résultats. Elle s'interrompt au bout de deux heures, même s'il en reste : un filtre permet de la borner. Les épreuves sans source active (saisies à la main, par exemple) ne sont pas concernées.",
        libelleAction: "Lancer la reprise",
        actionNeutre: true,
      }))
    ) {
      return;
    }

    lancer.mutate(options, {
      onSuccess: (reponse) =>
        toast.success(`Batch lancé (${reponse.correlation_id}).`),
      // Réaffiché **tel quel** : le backend nomme le fournisseur fautif, la
      // borne dépassée ou le batch déjà en cours. Le réécrire ici perdrait ce
      // qui rend l'erreur réparable.
      onError: (erreur: Error) => toast.error(erreur.message),
    });
  };

  return (
    <Card className="p-6">
      <form className="space-y-4" onSubmit={soumettre}>
        <div className="grid gap-4 sm:grid-cols-3">
          <div className="space-y-2">
            <Label htmlFor="batch-provider">Fournisseur</Label>
            <Select value={provider} onValueChange={(v) => setProvider(v as string)}>
              <SelectTrigger id="batch-provider" className="w-full">
                <SelectValue>
                  {(v) => (v === TOUS ? "Tous" : providerLabel(v as string))}
                </SelectValue>
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={TOUS}>Tous</SelectItem>
                {(providers ?? []).map((nom) => (
                  <SelectItem key={nom} value={nom}>
                    {providerLabel(nom)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="space-y-2">
            <Label htmlFor="batch-older-than">Ancienneté (jours)</Label>
            <Input
              id="batch-older-than"
              type="number"
              min={1}
              max={3650}
              value={olderThan}
              onChange={(e) => setOlderThan(e.target.value)}
              placeholder="Sans limite"
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor="batch-limit">Nombre maximum d&apos;épreuves</Label>
            <Input
              id="batch-limit"
              type="number"
              min={1}
              max={500}
              value={limit}
              onChange={(e) => setLimit(e.target.value)}
              placeholder="Sans limite"
            />
          </div>
        </div>

        <div className="flex items-center gap-2">
          <input
            id="batch-dry-run"
            type="checkbox"
            checked={dryRun}
            onChange={(e) => setDryRun(e.target.checked)}
            className="size-4"
          />
          <Label htmlFor="batch-dry-run">
            Simulation — lister les épreuves sans rien écrire
          </Label>
        </div>

        {/* `flex-wrap` : sous 400 px, la phrase se comprimait en colonne de six
            lignes à côté du bouton. Elle passe dessous. */}
        <div className="flex flex-wrap items-center gap-3">
          {/* Inactif mais focalisable : sinon le focus retombe sur la page après le lancement (#2074). */}
          <Button
            type="submit"
            disabled={enCours || lancer.isPending}
            focusableWhenDisabled
            className="max-sm:min-h-11 data-disabled:opacity-50"
          >
            {lancer.isPending ? "Lancement…" : "Lancer la reprise"}
          </Button>
          {enCours && (
            <p className="text-sm text-[var(--tcn-text-faint)]">
              Un batch est déjà en cours. Attendez sa fin pour en lancer un autre.
            </p>
          )}
          {/* Le garde-fou ne dépend plus **silencieusement** d'une lecture
              facultative : sans `batch:read`, `enCours` valait toujours `false`
              et rien ne le disait (ADM-2). Le lancement reste offert — c'est le
              pouvoir qui ouvre cet écran — mais à l'aveugle, et le serveur reste
              seul juge : il refuse un second lancement en 409. */}
          {!peutLire && !session.isPending && (
            <p className="text-sm text-[var(--tcn-text-faint)]">
              Impossible de savoir si un batch tourne déjà : le suivi demande le
              pouvoir « Consulter les batches ». Le serveur refusera un second
              lancement.
            </p>
          )}
        </div>
      </form>
    </Card>
  );
}
