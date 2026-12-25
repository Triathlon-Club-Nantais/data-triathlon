"use client";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/ui/empty-state";
import {
  useAddTrainingGroupMember,
  mayHaveBeenWritten,
  useProfile,
  useRemoveTrainingGroupMember,
  useSendLogEntry,
  useTrainingGroups,
  useUpdateProfile,
} from "@/lib/queries/admin/youth";
import { useUnsavedGuard } from "@/hooks/useUnsavedGuard";
import { useSession } from "@/lib/queries/auth";
import { messageDeRefus } from "@/lib/api/refus";
import { formatDate, localToday } from "@/lib/utils/date";
import { AddFromList } from "@/components/admin/AddFromList";
import { useDangerConfirm } from "@/components/admin/DangerConfirm";
import { calculerAge } from "@/lib/utils/age";
import { profilePurgeDate } from "@/lib/utils/season";
import { ProfileMeasurements } from "@/components/admin/jeunes/ProfileMeasurements";
import { DeleteLogEntry } from "@/components/admin/jeunes/DeleteLogEntry";
import { DeleteProfile } from "@/components/admin/jeunes/DeleteProfile";
import { ExportProfile } from "@/components/admin/jeunes/ExportProfile";
import { UnconfirmedSend } from "@/components/admin/jeunes/UnconfirmedSend";
import { EmergencyContact } from "@/components/admin/jeunes/EmergencyContact";
import { PresenceDuProfil } from "@/components/admin/jeunes/PresenceDuProfil";

const REFUS = { sujet: "jeunes", action: "consulter ce profil" };

/**
 * Détail d'un profil individuel (#867, epic #863) — informations
 * personnelles, journal de bord, et les deux formulaires d'édition, gardés
 * côté client par `jeunes:write` (patron #496, garde de confort seulement :
 * chaque écriture porte sa propre garde côté API).
 */
export function ProfileDetail({ profileId }: { profileId: number }) {
  const { data, isPending, error } = useProfile(profileId);
  const session = useSession();
  const modifier = useUpdateProfile();
  const sendEntry = useSendLogEntry();
  const [sending, setSending] = useState(false);
  const [doubtful, setDoubtful] = useState<string>();
  const confirmer = useDangerConfirm();
  const [edition, setEdition] = useState(false);
  const [prenom, setPrenom] = useState("");
  const [nom, setNom] = useState("");
  const [naissance, setNaissance] = useState("");
  const [contact, setContact] = useState("");
  const [notes, setNotes] = useState("");
  const [membershipEnd, setMembershipEnd] = useState("");
  const [nouvelleEntree, setNouvelleEntree] = useState("");

  const peutEcrire = session.data?.permissions.includes("jeunes:write") ?? false;
  const canDeleteProfile = session.data?.permissions.includes("jeunes:delete") ?? false;

  const ficheModifiee =
    edition &&
    (
      [
        [prenom, data?.first_name],
        [nom, data?.last_name],
        [naissance, data?.birth_date],
        [contact, data?.emergency_contact],
        [notes, data?.notes],
        [membershipEnd, data?.membership_ended_on],
      ] as const
    ).some(([saisi, enregistre]) => saisi !== (enregistre ?? ""));
  useUnsavedGuard(
    ficheModifiee || nouvelleEntree.trim() !== "",
    "La saisie non enregistrée sur cette fiche sera perdue.",
  );

  function ouvrirEdition() {
    setPrenom(data?.first_name ?? "");
    setNom(data?.last_name ?? "");
    setNaissance(data?.birth_date ?? "");
    setContact(data?.emergency_contact ?? "");
    setNotes(data?.notes ?? "");
    setMembershipEnd(data?.membership_ended_on ?? "");
    setEdition(true);
  }

  async function enregistrer(evenement: React.SyntheticEvent) {
    evenement.preventDefault();
    if (!prenom.trim() || !nom.trim()) return;
    // La purge est irréversible : une date dont la purge est déjà échue (faute de frappe sur
    // l'année) supprimerait le profil, journal compris, au prochain batch hebdomadaire.
    // Sans le droit de suppression, le serveur refuse : pas de confirmation à demander.
    const purgeDue =
      canDeleteProfile &&
      membershipEnd !== "" &&
      membershipEnd !== data?.membership_ended_on &&
      profilePurgeDate(membershipEnd) <= localToday();
    if (
      purgeDue &&
      !(await confirmer({
        titre: "Supprimer ce profil à la prochaine purge ?",
        description: `Avec une fin d'adhésion au ${formatDate(membershipEnd)}, la saison de conservation est déjà écoulée : le profil, son journal et ses présences seront supprimés définitivement à la prochaine purge hebdomadaire.`,
        libelleAction: "Confirmer la fin d'adhésion",
      }))
    ) {
      return;
    }
    try {
      await modifier.mutateAsync({
        id: profileId,
        champs: {
          first_name: prenom.trim(),
          last_name: nom.trim(),
          ...(naissance ? { birth_date: naissance } : {}),
          emergency_contact: contact,
          notes,
          // Vide = toujours adhérent : `null` efface une fin saisie par erreur (#1158).
          membership_ended_on: membershipEnd || null,
        },
      });
      setEdition(false);
      toast.success("Profil mis à jour.");
    } catch (e) {
      toast.error((e as Error).message);
    }
  }

  async function ajouter(evenement: React.SyntheticEvent) {
    evenement.preventDefault();
    const text = nouvelleEntree.trim();
    if (sending || !text) return;
    setSending(true);
    try {
      const alreadyWritten = await sendEntry(profileId, text, doubtful);
      setDoubtful(undefined);
      setNouvelleEntree("");
      toast.success(alreadyWritten ? "Cette entrée était déjà dans le journal." : "Entrée ajoutée au journal.");
    } catch (e) {
      if (mayHaveBeenWritten(e)) setDoubtful(text);
      toast.error((e as Error).message);
    } finally {
      setSending(false);
    }
  }

  if (isPending) return <Skeleton className="h-64 w-full" />;
  if (error) return <EmptyState {...messageDeRefus(error, REFUS)} />;
  if (!data) {
    return (
      <EmptyState
        title="Profil introuvable"
        description="Ce profil n'existe pas, ou n'existe plus."
      />
    );
  }

  const age = calculerAge(data.birth_date);

  return (
    <div className="space-y-6">
      <Card className="space-y-3 p-4">
        <div className="text-lg font-bold">
          {data.first_name} {data.last_name}
        </div>
        <div className="text-[var(--tcn-text-faint)] text-sm">
          {age === null ? "Âge inconnu" : `${age} ans`} · {data.category ?? "Catégorie inconnue"}
        </div>

        {edition ? (
          <form onSubmit={enregistrer} className="space-y-3">
            <div className="space-y-1.5">
              <Label htmlFor="jeune-edition-prenom">Prénom</Label>
              <Input
                id="jeune-edition-prenom"
                required
                value={prenom}
                onChange={(e) => setPrenom(e.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="jeune-edition-nom">Nom</Label>
              <Input
                id="jeune-edition-nom"
                required
                value={nom}
                onChange={(e) => setNom(e.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="jeune-edition-naissance">Date de naissance</Label>
              {/* `required` une fois renseignée : l'API ne sait pas effacer
                  une date de naissance, un champ vidé serait ignoré. */}
              <Input
                id="jeune-edition-naissance"
                type="date"
                required={Boolean(data.birth_date)}
                value={naissance}
                onChange={(e) => setNaissance(e.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="jeune-contact">Contact d&apos;urgence</Label>
              <Input
                id="jeune-contact"
                value={contact}
                onChange={(e) => setContact(e.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="jeune-notes">Notes</Label>
              <Textarea
                id="jeune-notes"
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="jeune-fin-adhesion">Fin d&apos;adhésion</Label>
              <Input
                id="jeune-fin-adhesion"
                type="date"
                aria-describedby="jeune-fin-adhesion-aide"
                value={membershipEnd}
                onChange={(e) => setMembershipEnd(e.target.value)}
              />
              <p id="jeune-fin-adhesion-aide" className="text-[var(--tcn-text-faint)] text-xs">
                {membershipEnd
                  ? `Profil supprimé automatiquement à partir du ${formatDate(profilePurgeDate(membershipEnd))}.`
                  : "À renseigner quand le jeune quitte le club : son profil est supprimé à la fin de la saison suivante. Laissez vide tant qu'il est adhérent."}
              </p>
            </div>
            <div className="flex gap-2">
              <Button type="submit" disabled={modifier.isPending}>
                Enregistrer
              </Button>
              <Button type="button" variant="outline" onClick={() => setEdition(false)}>
                Annuler
              </Button>
            </div>
          </form>
        ) : (
          <>
            <div>
              <span className="font-medium">Contact d&apos;urgence : </span>
              {data.emergency_contact ? <EmergencyContact text={data.emergency_contact} /> : "—"}
            </div>
            <div>
              <span className="font-medium">Notes : </span>
              {data.notes || "—"}
            </div>
            {data.membership_ended_on && (
              <div>
                <span className="font-medium">Fin d&apos;adhésion : </span>
                {formatDate(data.membership_ended_on)}
                <span className="text-[var(--tcn-text-faint)] text-sm">
                  {" "}
                  (profil supprimé automatiquement à partir du{" "}
                  {formatDate(profilePurgeDate(data.membership_ended_on))})
                </span>
              </div>
            )}
            {peutEcrire && (
              <Button size="sm" variant="outline" className="tcn-cible-tactile" onClick={ouvrirEdition}>
                Modifier le profil
              </Button>
            )}
          </>
        )}
      </Card>

      {data.attendance && <PresenceDuProfil attendance={data.attendance} />}
      <GroupesDuProfil profileId={profileId} groupes={data.groups} peutEcrire={peutEcrire} />

      <Card className="space-y-3 p-4">
        <div id="jeune-journal" tabIndex={-1} className="text-lg font-bold">
          Journal de bord
        </div>

        {peutEcrire && (
          <form onSubmit={ajouter} className="space-y-2">
            <Label htmlFor="jeune-nouvelle-entree">Nouvelle entrée</Label>
            <Textarea
              id="jeune-nouvelle-entree"
              value={nouvelleEntree}
              readOnly={sending}
              onChange={(e) => setNouvelleEntree(e.target.value)}
              placeholder="Ce qui vaut la peine d'être noté après une séance."
            />
            {doubtful !== undefined && !sending && <UnconfirmedSend />}
            <Button type="submit" size="sm" className="max-sm:min-h-11" disabled={sending}>
              Ajouter au journal
            </Button>
          </form>
        )}

        {!data.log_entries?.length ? (
          <p className="text-[var(--tcn-text-faint)] text-sm">
            Aucune entrée pour l&apos;instant.
          </p>
        ) : (
          <ul className="space-y-3">
            {(data.log_entries ?? []).map((entree) => (
              <li key={entree.id} className="border-t pt-3 first:border-t-0 first:pt-0">
                <div className="flex items-center justify-between gap-2">
                  <div className="text-[var(--tcn-text-faint)] text-xs">
                    {formatDate(entree.entry_date)}
                    {entree.created_by_name ? ` — ${entree.created_by_name}` : ""}
                  </div>
                  {peutEcrire && (
                    <DeleteLogEntry
                      profileId={profileId}
                      entryId={entree.id}
                      entryDate={entree.entry_date}
                      entryText={entree.text}
                    />
                  )}
                </div>
                <div id={`jeune-entree-${entree.id}`} className="whitespace-pre-wrap text-sm">
                  {entree.text}
                </div>
              </li>
            ))}
          </ul>
        )}
      </Card>

      {data.measurements !== null && (
        <ProfileMeasurements
          profileId={profileId}
          measurements={data.measurements}
          peutEcrire={peutEcrire}
        />
      )}

      <ExportProfile profileId={profileId} sessionsWithNote={data.sessions_with_note ?? []} />

      {canDeleteProfile && (
        <DeleteProfile
          profileId={profileId}
          name={`${data.first_name} ${data.last_name}`}
          notedSessions={data.sessions_with_note?.length ?? 0}
        />
      )}
    </div>
  );
}

/** Les groupes du profil (#1291), avec ajout et retrait depuis la fiche (FR-018). */
function GroupesDuProfil({
  profileId,
  groupes,
  peutEcrire,
}: {
  profileId: number;
  groupes: { id: number; name: string }[];
  peutEcrire: boolean;
}) {
  const tous = useTrainingGroups();
  const ajouter = useAddTrainingGroupMember();
  const retirer = useRemoveTrainingGroupMember();
  const idsActuels = new Set(groupes.map((groupe) => groupe.id));
  const ajoutables = (tous.data ?? []).filter((groupe) => !idsActuels.has(groupe.id));

  async function agir(geste: () => Promise<unknown>, succes: string) {
    try {
      await geste();
      toast.success(succes);
    } catch (e) {
      toast.error((e as Error).message);
    }
  }

  return (
    <Card className="space-y-3 p-4">
      <div className="text-lg font-bold">Groupes</div>
      {groupes.length === 0 ? (
        <p className="text-[var(--tcn-text-faint)] text-sm">Membre d&apos;aucun groupe.</p>
      ) : (
        <ul className="divide-border divide-y">
          {groupes.map((groupe) => (
            <li key={groupe.id} className="flex items-center justify-between gap-2 py-2">
              <span>{groupe.name}</span>
              {peutEcrire && (
                <Button
                  size="sm"
                  variant="ghost"
                  className="tcn-cible-tactile"
                  aria-label={`Retirer du groupe ${groupe.name}`}
                  onClick={() =>
                    agir(() => retirer.mutateAsync({ groupId: groupe.id, profileId }), "Retiré du groupe.")
                  }
                >
                  Retirer
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {peutEcrire && (
        <AddFromList
          label="Ajouter à un groupe"
          placeholder="Choisir un groupe…"
          options={ajoutables.map((groupe) => ({ value: groupe.id, label: groupe.name }))}
          actionName="Ajouter au groupe"
          success="Ajouté au groupe."
          onAdd={(groupId) => ajouter.mutateAsync({ groupId, profileId })}
        />
      )}
    </Card>
  );
}
