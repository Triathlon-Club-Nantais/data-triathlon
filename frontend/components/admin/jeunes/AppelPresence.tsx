"use client";
import { useState, type ReactNode } from "react";
import Link from "next/link";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { AnnonceStatut } from "@/components/tcn";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { PageHeader } from "@/components/layout/PageHeader";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { AddFromList } from "@/components/admin/AddFromList";
import { AjouterNoteJeuneDialog } from "@/components/admin/jeunes/AjouterNoteJeuneDialog";
import { AppelFin } from "@/components/admin/jeunes/AppelFin";
import { EmergencyContact } from "@/components/admin/jeunes/EmergencyContact";
import { NoteSeanceForm } from "@/components/admin/jeunes/NoteSeanceForm";
import {
  useAddTrainingParticipant,
  useTrainingSession,
  useProfiles,
  useSetPresence,
} from "@/lib/queries/admin/youth";
import { useSession } from "@/lib/queries/auth";
import { ApiError, apiClient } from "@/lib/api/client";
import { messageDeRefus } from "@/lib/api/refus";
import { queryKeys } from "@/lib/queries/keys";
import type { TrainingSessionDetail } from "@/lib/types";
import { formatDate } from "@/lib/utils/date";
import { motCompte, plural } from "@/lib/utils/format";
import { foldAccents } from "@/lib/utils/text";

// `sujet` au masculin pluriel : « consulter les … », « Les … n'ont pas pu être chargés ».
const REFUS = { sujet: "relevés de présence", action: "consulter l'appel" };

const parNom = (a: string, b: string) => a.localeCompare(b, "fr", { sensitivity: "base" });

type Note = { texte?: string; envoi?: boolean; douteux?: string };

/**
 * Ce qu'une lecture doit contenir pour lever un doute : la valeur envoyée sans réponse ;
 * `null` si deux valeurs différentes sont parties (seul un envoi réussi tranche) ;
 * `"ecrit"` si le serveur a confirmé un ajout pas encore relu.
 */
type Doute = boolean | "ecrit" | null;

/**
 * État qui survit à la sortie de l'écran, dans le cache React Query : en mémoire
 * seule (appareils partagés, données de mineurs), vidé avec la session.
 */
function useMemoire<T>(queryKey: readonly unknown[], initiale: T) {
  const client = useQueryClient();
  const { data } = useQuery({ queryKey, queryFn: () => initiale, initialData: initiale, enabled: false, gcTime: Infinity });
  // Rien n'est recréé une fois la mémoire vidée : un envoi en vol n'y réécrit pas.
  const ecrire = (modifier: (actuelle: T) => T) =>
    client.setQueryData<T>(queryKey, (actuelle) => (actuelle === undefined ? undefined : modifier(actuelle)));
  return [data ?? initiale, ecrire] as const;
}

const avec = (map: ReadonlyMap<number, boolean>, cle: number, valeur?: boolean) => {
  const copie = new Map(map);
  if (valeur === undefined) copie.delete(cle);
  else copie.set(cle, valeur);
  return copie;
};

/**
 * L'appel de début (#869) — un jeune par carte, deux gestes : présent ou
 * absent. Mobile-first, patron `CalendrierEntrainements.tsx` (cartes, pas de
 * tableau) : c'est l'écran le plus susceptible d'être ouvert depuis un
 * téléphone, au bord d'un bassin ou d'un plateau d'entraînement.
 *
 * Ajouter un jeune non inscrit le pointe présent **au même geste**
 * (`present: true` passé à `useAddTrainingParticipant`, research.md D4) —
 * inscrire puis pointer séparément exposerait le geste de l'encadrant à deux
 * requêtes, sur un réseau mobile incertain.
 *
 * Bascule vers l'appel de fin (US2) via `Tabs` : la remontée de ce panneau à chaque
 * activation réinitialise `AppelFin`, ce qui **est** le comportement voulu
 * (FR-007, aucun état conservé côté serveur). Chaque activation relit aussi la
 * liste, un autre encadrant a pu y ajouter un jeune.
 */
export function AppelPresence({ sessionId }: { sessionId: number }) {
  const { data, isPending, isFetching, fetchStatus, error, refetch } = useTrainingSession(sessionId);
  const profils = useProfiles();
  const session = useSession();
  const setPresence = useSetPresence();
  const ajouter = useAddTrainingParticipant();
  const [jeuneNote, setJeuneNote] = useState<{ id: number; nom: string } | null>(null);
  const [onglet, setOnglet] = useState("debut");
  const [recherche, setRecherche] = useState("");
  const client = useQueryClient();
  const [notes, ecrireNotes] = useMemoire<Record<number, Note>>(queryKeys.appelLocal("notes"), {});
  const noter = (id: number, champs: Note) =>
    ecrireNotes((actuelles) => ({ ...actuelles, [id]: { ...actuelles[id], ...champs } }));
  // Dernier choix par jeune, affiché avant la réponse du serveur (#1923).
  const cleChoix = queryKeys.appelLocal("choix", sessionId);
  const [enCours, ecrireChoix] = useMemoire<ReadonlyMap<number, boolean>>(cleChoix, new Map());
  // La règle de l'écran : rien n'est tenu pour à jour sans une lecture du
  // serveur lancée après la fin de la dernière écriture (pointage, ajout, note)
  // et le dernier passage sur l'appel de fin. Leur nombre est dans la clé : la
  // lecture ne peut donc pas être partie avant.
  const cleSeance = queryKeys.trainingSession(sessionId);
  const cleDemandes = queryKeys.appelLocal("demandes", sessionId);
  const [demandes, compterDemandes] = useMemoire(cleDemandes, 0);
  const relire = () => compterDemandes((n) => n + 1);
  // Gardé à part : la lecture suivante repart sans erreur, l'alerte doit rester.
  const [ratee, noterRatee] = useMemoire(queryKeys.appelLocal("ratee", sessionId), false);
  // Jeunes dont l'état n'est pas sûr, levés par un envoi réussi ou par une lecture qui le contient.
  const [doutes, ecrireDoutes] = useMemoire<ReadonlyMap<number, Doute>>(
    queryKeys.appelLocal("doutes", sessionId),
    new Map(),
  );
  const lecture = useQuery({
    queryKey: queryKeys.appelLocal("lecture", sessionId, demandes),
    enabled: demandes > 0,
    staleTime: Infinity,
    gcTime: Infinity,
    queryFn: async () => {
      const perimee = () => client.getQueryData(cleDemandes) !== demandes;
      const seance = await apiClient.getTrainingSession(sessionId).catch((e) => {
        if (e instanceof ApiError && e.status === 404) return null;
        if (!perimee()) noterRatee(() => true);
        throw e;
      });
      // Avant d'annuler : périmée, elle couperait la lecture relancée au changement de compte.
      if (perimee()) return false;
      // Une lecture partie avant n'écrase pas celle-ci.
      await client.cancelQueries({ queryKey: cleSeance });
      // Une autre lecture est demandée entre-temps : celle-ci est périmée.
      if (perimee()) return false;
      client.setQueryData(cleSeance, seance);
      // Le serveur peut encore écrire après une réponse perdue : une lecture sans la valeur ne prouve rien.
      const lus = new Map(seance?.participants.map((participant) => [participant.profile_id, participant.present]));
      ecrireDoutes(
        (actuels) =>
          new Map(
            [...actuels].filter(
              ([id, doute]) => seance && doute !== "ecrit" && (doute === null || lus.get(id) !== doute),
            ),
          ),
      );
      noterRatee(() => false);
      return true;
    },
  });
  const aJour = !error && fetchStatus === "idle" && (demandes === 0 || lecture.data === true);
  const enLecture = isFetching || lecture.isFetching;
  let motif: string | undefined;
  if (fetchStatus === "paused" || lecture.fetchStatus === "paused") {
    motif = "Pas de réseau : la liste n'a pas pu être relue, rien n'est confirmé.";
  } else if ((error || ratee) && !enLecture) {
    motif = "La liste n'a pas pu être relue : rien n'est confirmé.";
  }
  const douteux = (id: number) => doutes.has(id) && !enCours.has(id);

  // Confort d'affichage seul : chaque écriture porte sa propre garde côté API.
  const peutEcrire = session.data?.permissions.includes("jeunes:write") ?? false;

  const participants = (data?.participants ?? []).map((participant) => ({
    ...participant,
    present: douteux(participant.profile_id)
      ? null
      : (enCours.get(participant.profile_id) ?? participant.present),
  }));
  const profilsParId = new Map((profils.data ?? []).map((profil) => [profil.id, profil]));
  const idsInscrits = new Set(participants.map((participant) => participant.profile_id));
  const ajoutables = (profils.data ?? []).filter((profil) => !idsInscrits.has(profil.id) && !enCours.has(profil.id));
  const presents = participants.filter((participant) => participant.present === true).length;
  const absents = participants.filter((participant) => participant.present === false).length;
  const aPointer = participants.filter((participant) => participant.present === null && !douteux(participant.profile_id)).length;
  // Jeunes en doute, présents dans la liste ou non (ajout resté sans réponse).
  const incertains = [...doutes.keys()].filter((id) => !enCours.has(id)).length;

  const nomDe = (id: number) => {
    const profil = profilsParId.get(id);
    return profil ? `${profil.first_name} ${profil.last_name}` : `Jeune n° ${id}`;
  };
  const nonConfirmes = [...new Set([...enCours.keys(), ...doutes.keys()])].map(nomDe);

  // Tri et filtre côté client : l'API rend l'ordre d'inscription (#1610).
  const terme = foldAccents(recherche.trim());
  const lignes = participants
    .map((participant) => {
      const profil = profilsParId.get(participant.profile_id);
      const nom = nomDe(participant.profile_id);
      return { participant, nom, cle: [profil?.last_name ?? nom, profil?.first_name ?? ""] };
    })
    .sort((a, b) => parNom(a.cle[0], b.cle[0]) || parNom(a.cle[1], b.cle[1]))
    .filter(({ nom }) => foldAccents(nom).includes(terme));

  /** Pointe un jeune, ou l'ajoute en le pointant (`ajout`) : même envoi, même doute. */
  async function envoyer(profileId: number, nom: string, present: boolean, ajout = false) {
    // Lu dans le cache, pas dans le rendu : l'envoi a pu partir d'un écran quitté depuis.
    const lire = () => client.getQueryData<ReadonlyMap<number, boolean>>(cleChoix)?.get(profileId);
    const envoiEnCours = lire() !== undefined;
    ecrireChoix((choix) => avec(choix, profileId, present));
    // Un seul envoi à la fois par jeune, sinon deux réponses croisées
    // laisseraient au serveur le premier choix : la boucle enverra celui-ci.
    if (envoiEnCours) return;
    // Posé hors de React, un par envoi : il tient aussi quand l'écran a été quitté.
    const retenir = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", retenir);
    const douter = (suivant: (actuel?: Doute) => Doute | undefined) =>
      ecrireDoutes((actuels) => {
        const copie = new Map(actuels);
        const doute = suivant(copie.get(profileId));
        if (doute === undefined) copie.delete(profileId);
        else copie.set(profileId, doute);
        return copie;
      });
    try {
      // `undefined` : la session a pris fin, la mémoire est vide, on s'arrête.
      for (let envoye = lire(); envoye !== undefined; envoye = lire()) {
        try {
          if (ajout) await ajouter.mutateAsync({ sessionId, profileId, present: envoye });
          else await setPresence.mutateAsync({ sessionId, profileId, present: envoye });
          ajout = false;
          const enregistre = envoye;
          const seance = client.getQueryData<TrainingSessionDetail | null>(cleSeance);
          const inscrit = seance?.participants.some((participant) => participant.profile_id === profileId);
          client.setQueryData<TrainingSessionDetail>(
            cleSeance,
            (actuelle) =>
              actuelle && {
                ...actuelle,
                participants: actuelle.participants.map((participant) =>
                  participant.profile_id === profileId ? { ...participant, present: enregistre } : participant,
                ),
              },
          );
          // Pas encore dans la liste (ajout) : en doute jusqu'à la lecture.
          douter(() => (inscrit ? undefined : "ecrit"));
          relire();
          if (lire() === envoye) return;
        } catch (e) {
          // Seul un 4xx prouve que rien n'a été écrit : réseau coupé ou 5xx, on
          // ne sait pas. Et il ne lève jamais le doute d'un envoi précédent.
          const refuse = e instanceof ApiError && e.status >= 400 && e.status < 500;
          if (!refuse) {
            douter((actuel) => (actuel === undefined || actuel === "ecrit" || actuel === envoye ? envoye : null));
          }
          relire();
          // Un choix différent attend : il part à son tour.
          if (lire() !== envoye) continue;
          const geste = ajout ? "Ajout de" : "Pointage de";
          const detail = ajout ? "" : ` (${envoye ? "présent" : "absent"})`;
          const message = `${geste} ${nom}${detail} non ${refuse ? "enregistré" : "confirmé"}. ${(e as Error).message}`;
          // `AddFromList` affiche lui-même le refus d'un ajout.
          if (ajout) throw new Error(message);
          toast.error(message);
          return;
        }
      }
    } finally {
      window.removeEventListener("beforeunload", retenir);
      ecrireChoix((choix) => avec(choix, profileId));
    }
  }

  const heureEtLieu = [data?.start_time?.slice(0, 5), data?.location].filter(Boolean).join(", ");

  let corps: ReactNode;
  // Sans la session, l'appel s'afficherait sans ses boutons, puis les cartes s'allongeraient.
  // `isFetched` et non `isPending`, qui revient à vrai quand une session illisible est relue
  // et démonterait les onglets avec leurs coches.
  if (isPending || !session.isFetched) {
    corps = <Skeleton className="h-40 w-full" />;
  } else if (error && !data) {
    corps = <EmptyState {...messageDeRefus(error, REFUS)} />;
  } else if (!data) {
    corps = (
      <EmptyState
        title="Séance introuvable"
        description="Cette séance n'existe pas, ou n'existe plus."
      />
    );
  } else {
    corps = (
      <>
        {/* Session illisible : ce n'est pas une session sans pouvoirs, les boutons manquent sur une panne. */}
        {session.data === undefined && (
          <div role="alert" className="mb-4 flex flex-wrap items-center gap-2">
            <p className="text-sm">Le pointage est indisponible : vos droits n&apos;ont pas pu être lus.</p>
            <Button size="sm" variant="outline" className="tcn-cible-tactile" disabled={session.isFetching}
              onClick={() => void session.refetch()}
            >
              Réessayer
            </Button>
          </div>
        )}
        {(error || ratee) && (
          <div role="alert" className="mb-4 flex flex-wrap items-center gap-2">
            <p className="text-sm">La liste n&apos;a pas pu être actualisée.</p>
            <Button size="sm" variant="outline" className="tcn-cible-tactile" disabled={enLecture}
              onClick={() => void (lecture.isError ? lecture.refetch() : refetch())}
            >
              Réessayer
            </Button>
          </div>
        )}
        {/* Hors des onglets : le compteur reste sous les yeux pendant les deux appels. */}
        <p aria-live="polite" className="mb-4 text-lg font-medium empty:hidden">
          {participants.length > 0 &&
            `${motCompte(presents, "présent")} sur ${participants.length}, ` +
            `${motCompte(absents, "absent")}` +
            (incertains > 0 ? `, ${incertains} non ${plural(incertains, "confirmé")}` : "") +
            (aPointer > 0 ? `, ${aPointer} à pointer` : "")}
        </p>
        {/* Sur l'appel de début seul : y basculer depuis l'appel de fin perdrait ses coches. */}
        {onglet === "debut" && data.note && (
          <a href="#note-de-seance" className="tcn-cible-tactile mb-4 inline-flex items-center text-sm underline underline-offset-2">
            Voir la note de séance
          </a>
        )}
        <Tabs
          value={onglet}
          onValueChange={(valeur) => {
            setOnglet(valeur);
            if (valeur === "fin") relire();
          }}
        >
          <TabsList className="w-full max-md:group-data-horizontal/tabs:h-[52px]">
            <TabsTrigger value="debut">Appel de début</TabsTrigger>
            <TabsTrigger value="fin">Appel de fin</TabsTrigger>
          </TabsList>

          {/* `keepMounted` : la note en cours de saisie survit au changement d'onglet (#1900). */}
          <TabsContent value="debut" keepMounted className="space-y-4 pt-4">
            {participants.length === 0 ? (
              <EmptyState
                {...(nonConfirmes.length > 0
                  ? { title: "Liste non confirmée", description: `Pointage non confirmé : ${nonConfirmes.join(", ")}.` }
                  : { title: "Aucun jeune inscrit", description: "Ajoutez un jeune pour commencer l'appel." })}
              />
            ) : (
              <>
                <div className="space-y-1.5">
                  <Label htmlFor="appel-rechercher-jeune">Rechercher un jeune</Label>
                  <Input
                    id="appel-rechercher-jeune"
                    type="search"
                    className="tcn-cible-tactile"
                    value={recherche}
                    onChange={(e) => setRecherche(e.target.value)}
                  />
                </div>
                <AnnonceStatut
                  texte={terme ? `${motCompte(lignes.length, "jeune")} sur ${participants.length}` : ""}
                />
                {lignes.length === 0 ? (
                  <div className="flex flex-wrap items-center gap-2">
                    <p className="text-[var(--tcn-text-faint)] text-sm">
                      Aucun jeune ne correspond à « {recherche.trim()} ».
                    </p>
                    <Button size="sm" variant="outline" className="tcn-cible-tactile" onClick={() => setRecherche("")}>
                      Effacer la recherche
                    </Button>
                  </div>
                ) : (
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    {lignes.map(({ participant, nom }) => {
                      return (
                        <Card key={participant.profile_id} className="gap-2 p-3">
                          <div className="flex items-center justify-between gap-2">
                            <span className="min-w-0">
                              <span className="font-medium">{nom}</span>
                              <span className="block text-[var(--tcn-text-faint)] text-xs">
                                {participant.category ?? "Catégorie inconnue"}
                                {/* Sur cette ligne : ailleurs, le contact se replierait et les boutons bougeraient sous le doigt. */}
                                {enCours.has(participant.profile_id) && <span> · Enregistrement…</span>}
                                {douteux(participant.profile_id) && <span> · Non confirmé</span>}
                              </span>
                              {participant.emergency_contact && (
                                <span className="block break-words text-sm">
                                  <span className="text-[var(--tcn-text-faint)]">
                                    Contact d&apos;urgence :{" "}
                                  </span>
                                  <EmergencyContact text={participant.emergency_contact} />
                                </span>
                              )}
                            </span>
                            {/* Avec le droit d'écrire, le bouton choisi dit déjà l'état. */}
                            {!peutEcrire && participant.present === true && <Badge>Présent</Badge>}
                            {!peutEcrire && participant.present === false && (
                              <Badge variant="secondary">Absent</Badge>
                            )}
                          </div>
                          {peutEcrire && (
                            // `aria-pressed` : l'état choisi ne se lisait qu'à la couleur (#1013).
                            <div className="flex gap-2" role="group" aria-label={`Présence de ${nom}`}>
                              <Button
                                size="sm"
                                variant={participant.present === true ? "default" : "outline"}
                                className="tcn-cible-tactile flex-1"
                                aria-pressed={participant.present === true}
                                onClick={() => envoyer(participant.profile_id, nom, true)}
                              >
                                Présent
                              </Button>
                              <Button
                                size="sm"
                                variant={participant.present === false ? "default" : "outline"}
                                className="tcn-cible-tactile flex-1"
                                aria-pressed={participant.present === false}
                                onClick={() => envoyer(participant.profile_id, nom, false)}
                              >
                                Absent
                              </Button>
                            </div>
                          )}
                          <div className="flex gap-2">
                            {/* Accès profil (FR-010) : jamais gardé par
                                `peutEcrire`, c'est une navigation, pas une
                                écriture — un porteur de `jeunes:read` seul y a
                                droit comme au reste de l'appel. */}
                            <Link
                              href={`/encadrement/jeunes/${participant.profile_id}?appel=${sessionId}`}
                              className={buttonVariants({ variant: "ghost", size: "sm", className: "tcn-cible-tactile" })}
                            >
                              Voir le profil
                            </Link>
                            {peutEcrire && (
                              <Button
                                size="sm"
                                variant="ghost"
                                className="tcn-cible-tactile"
                                onClick={() => setJeuneNote({ id: participant.profile_id, nom })}
                              >
                                {notes[participant.profile_id]?.texte?.trim() ? "Reprendre la note" : "Ajouter une note"}
                              </Button>
                            )}
                          </div>
                        </Card>
                      );
                    })}
                  </div>
                )}
              </>
            )}

            {peutEcrire && (
              <div className="space-y-1.5">
                <AddFromList
                  label="Ajouter un jeune"
                  placeholder="Choisir un jeune…"
                  options={ajoutables.map((profil) => ({
                    value: profil.id,
                    label: `${profil.first_name} ${profil.last_name}`,
                  }))}
                  success="Jeune ajouté et pointé présent."
                  onAdd={(profileId) => envoyer(profileId, nomDe(profileId), true, true)}
                />
                {profils.error && (
                  <p className="text-[var(--tcn-text-faint)] text-xs">
                    La liste des jeunes n&apos;a pas pu être chargée : ajouter un
                    jeune n&apos;est pas possible pour l&apos;instant.
                  </p>
                )}
              </div>
            )}

            <div id="note-de-seance" className="scroll-mt-20">
              <NoteSeanceForm sessionId={sessionId} note={data.note} peutEcrire={peutEcrire} onEnregistree={relire} />
            </div>
          </TabsContent>

          <TabsContent value="fin" className="pt-4">
            <AppelFin participants={participants} profils={profils.data ?? []} nonConfirmes={nonConfirmes} aJour={aJour} motif={motif} />
          </TabsContent>
        </Tabs>

        {jeuneNote && (
          <AjouterNoteJeuneDialog
            profileId={jeuneNote.id}
            jeuneNom={jeuneNote.nom}
            texte={notes[jeuneNote.id]?.texte ?? ""}
            onTexteChange={(texte) => noter(jeuneNote.id, { texte })}
            envoi={notes[jeuneNote.id]?.envoi ?? false}
            onEnvoi={(envoi) => noter(jeuneNote.id, { envoi })}
            douteux={notes[jeuneNote.id]?.douteux}
            onDoute={(douteux) => noter(jeuneNote.id, { douteux })}
            open
            // Par jeune : un envoi qui aboutit tard ne ferme pas la note d'un autre.
            onOpenChange={(ouvert) =>
              !ouvert && setJeuneNote((actuel) => (actuel?.id === jeuneNote.id ? null : actuel))
            }
          />
        )}
      </>
    );
  }

  return (
    <div className="space-y-10">
      <PageHeader
        title={data ? `Appel du ${formatDate(data.date)}` : "Appel"}
        description={heureEtLieu || undefined}
        backHref="/encadrement/jeunes/calendrier"
        backLabel="Retour au calendrier"
      />
      <div>{corps}</div>
    </div>
  );
}
