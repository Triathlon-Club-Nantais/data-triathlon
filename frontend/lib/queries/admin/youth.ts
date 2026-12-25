import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiClient } from "@/lib/api/client";
import { rendreNullSi404 } from "@/lib/api/null-si-404";
import { queryKeys } from "../keys";
import { localToday } from "@/lib/utils/date";
import type { TrainingRecurrenceInput } from "@/lib/types";

// ── Calendrier des entraînements jeunes (#868, epic #863) ───────────────────

export function useTrainingSessions() {
  return useQuery({
    queryKey: queryKeys.trainingSessions(),
    queryFn: () => apiClient.listTrainingSessions(),
  });
}

/** Les comptes qu'on peut noter comme encadrants (#1957), réservés à `jeunes:write`. */
export function useTrainingCoaches(enabled: boolean) {
  return useQuery({
    queryKey: queryKeys.trainingCoaches(),
    queryFn: () => apiClient.listTrainingCoaches(),
    enabled,
  });
}

/**
 * Le détail d'un entraînement, chargé **à l'ouverture** de sa fiche.
 *
 * `enabled` plutôt qu'un appel au montage, même patron que `useGroup` : un
 * calendrier de vingt séances ne doit pas demander vingt listes de
 * participants que personne ne regardera.
 */
export function useTrainingSession(sessionId: number | null) {
  return useQuery({
    queryKey: queryKeys.trainingSession(sessionId ?? 0),
    queryFn: () => apiClient.getTrainingSession(sessionId as number).catch(rendreNullSi404),
    enabled: sessionId !== null,
  });
}

export function useCreateTrainingSession() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (entrainement: {
      date: string;
      start_time?: string | null;
      location?: string | null;
      session_type?: string | null;
      group_ids?: number[];
      coach_ids?: number[];
    }) => apiClient.createTrainingSession(entrainement),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.trainingSessions() }),
  });
}

export function useUpdateTrainingSession() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      champs,
    }: {
      id: number;
      champs: {
        date?: string;
        start_time?: string | null;
        location?: string | null;
        session_type?: string | null;
        note?: string;
        group_ids?: number[];
        coach_ids?: number[];
      };
    }) => apiClient.updateTrainingSession(id, champs),
    onSuccess: (_donnees, { id, champs }) => {
      qc.invalidateQueries({ queryKey: queryKeys.trainingSessions() });
      qc.invalidateQueries({ queryKey: queryKeys.trainingSession(id) });
      // La fiche liste les séances à relire (#2138).
      if (champs.note !== undefined) qc.invalidateQueries({ queryKey: ["admin-profile"] });
    },
  });
}

/** Un appel change les taux d'assiduité des groupes et des fiches de profil (#1364). */
function perimerAssiduite(qc: ReturnType<typeof useQueryClient>) {
  qc.invalidateQueries({ queryKey: queryKeys.trainingGroups() });
  qc.invalidateQueries({ queryKey: ["admin-profile"] });
}

export function useDeleteTrainingSession() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiClient.deleteTrainingSession(id),
    onSuccess: (_donnees, id) => {
      qc.removeQueries({ queryKey: queryKeys.trainingSession(id) });
      qc.invalidateQueries({ queryKey: queryKeys.trainingSessions() });
      perimerAssiduite(qc);
    },
  });
}

export function useAddTrainingParticipant() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      sessionId,
      profileId,
      present,
    }: {
      sessionId: number;
      profileId: number;
      present?: boolean;
    }) => apiClient.addTrainingParticipant(sessionId, profileId, present),
    onSuccess: (_donnees, { sessionId }) => {
      qc.invalidateQueries({ queryKey: queryKeys.trainingSessions() });
      qc.invalidateQueries({ queryKey: queryKeys.trainingSession(sessionId) });
      perimerAssiduite(qc);
    },
  });
}

export function useRemoveTrainingParticipant() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ sessionId, profileId }: { sessionId: number; profileId: number }) =>
      apiClient.removeTrainingParticipant(sessionId, profileId),
    onSuccess: (_donnees, { sessionId }) => {
      qc.invalidateQueries({ queryKey: queryKeys.trainingSessions() });
      qc.invalidateQueries({ queryKey: queryKeys.trainingSession(sessionId) });
      perimerAssiduite(qc);
    },
  });
}

/** Bascule le statut présent/absent d'un jeune déjà inscrit (#869, appel de
 * début). Ne crée jamais d'inscription — `useAddTrainingParticipant`
 * s'en charge. */
export function useSetPresence() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      sessionId,
      profileId,
      present,
    }: {
      sessionId: number;
      profileId: number;
      present: boolean;
    }) => apiClient.setTrainingParticipantPresence(sessionId, profileId, present),
    onSuccess: (_donnees, { sessionId }) => {
      qc.invalidateQueries({ queryKey: queryKeys.trainingSessions() });
      qc.invalidateQueries({ queryKey: queryKeys.trainingSession(sessionId) });
      perimerAssiduite(qc);
    },
  });
}

// ── Groupes d'entraînement et récurrences (#1291) ────────────────────────────

/** Une composition de groupe ou une récurrence change les inscrits des séances
 * à venir, la fiche des profils et les comptes de membres : tout se périme. */
function perimerJeunes(qc: ReturnType<typeof useQueryClient>) {
  for (const queryKey of [
    queryKeys.trainingGroups(),
    ["admin-training-group"],
    queryKeys.trainingRecurrences(),
    queryKeys.trainingSessions(),
    ["admin-training-session"],
    queryKeys.profiles(),
    ["admin-profile"],
  ]) {
    qc.invalidateQueries({ queryKey });
  }
}

export function useTrainingGroups() {
  return useQuery({
    queryKey: queryKeys.trainingGroups(),
    queryFn: () => apiClient.listTrainingGroups(),
  });
}

export function useTrainingGroup(groupId: number | null) {
  return useQuery({
    queryKey: queryKeys.trainingGroup(groupId ?? 0),
    queryFn: () => apiClient.getTrainingGroup(groupId as number).catch(rendreNullSi404),
    enabled: groupId !== null,
  });
}

export function useCreateTrainingGroup() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (name: string) => apiClient.createTrainingGroup(name),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.trainingGroups() }),
  });
}

export function useRenameTrainingGroup() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, name }: { id: number; name: string }) => apiClient.renameTrainingGroup(id, name),
    onSuccess: () => perimerJeunes(qc),
  });
}

export function useDeleteTrainingGroup() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiClient.deleteTrainingGroup(id),
    onSuccess: () => perimerJeunes(qc),
  });
}

export function useAddTrainingGroupMember() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ groupId, profileId }: { groupId: number; profileId: number }) =>
      apiClient.addTrainingGroupMember(groupId, profileId),
    onSuccess: () => perimerJeunes(qc),
  });
}

export function useRemoveTrainingGroupMember() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ groupId, profileId }: { groupId: number; profileId: number }) =>
      apiClient.removeTrainingGroupMember(groupId, profileId),
    onSuccess: () => perimerJeunes(qc),
  });
}

export function useTrainingRecurrences() {
  return useQuery({
    queryKey: queryKeys.trainingRecurrences(),
    queryFn: () => apiClient.listTrainingRecurrences(),
  });
}

/** L'aperçu d'une récurrence (FR-011) : désactivé tant que la période n'est pas saisie. */
export function useTrainingRecurrencePreview(champs: TrainingRecurrenceInput | null) {
  return useQuery({
    queryKey: ["admin-training-recurrence-preview", champs],
    queryFn: () => apiClient.previewTrainingRecurrence(champs as TrainingRecurrenceInput),
    enabled: champs !== null,
    retry: false,
  });
}

export function useCreateTrainingRecurrence() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (champs: TrainingRecurrenceInput) => apiClient.createTrainingRecurrence(champs),
    onSuccess: () => perimerJeunes(qc),
  });
}

export function useUpdateTrainingRecurrence() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, champs }: { id: number; champs: Partial<TrainingRecurrenceInput> }) =>
      apiClient.updateTrainingRecurrence(id, champs),
    onSuccess: () => perimerJeunes(qc),
  });
}

export function useDeleteTrainingRecurrence() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiClient.deleteTrainingRecurrence(id),
    onSuccess: () => perimerJeunes(qc),
  });
}

// ── Profils individuels (#867, epic #863) ────────────────────────────────────

export function useProfiles() {
  return useQuery({
    queryKey: queryKeys.profiles(),
    queryFn: () => apiClient.listProfiles(),
  });
}

/**
 * Le détail d'un profil, journal compris, chargé **à l'ouverture** de l'écran
 * de détail — patron `useGroup`.
 */
export function useProfile(profileId: number | null) {
  return useQuery({
    queryKey: queryKeys.profile(profileId ?? 0),
    queryFn: () => apiClient.getProfile(profileId as number).catch(rendreNullSi404),
    enabled: profileId !== null,
  });
}

export function useCreateProfile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (profil: {
      first_name: string;
      last_name: string;
      birth_date?: string | null;
      emergency_contact?: string;
      notes?: string;
    }) => apiClient.createProfile(profil),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.profiles() }),
  });
}

export function useUpdateProfile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      champs,
    }: {
      id: number;
      champs: {
        first_name?: string;
        last_name?: string;
        birth_date?: string | null;
        emergency_contact?: string;
        notes?: string;
        membership_ended_on?: string | null;
      };
    }) => apiClient.updateProfile(id, champs),
    onSuccess: (_donnees, { id }) => {
      qc.invalidateQueries({ queryKey: queryKeys.profiles() });
      qc.invalidateQueries({ queryKey: queryKeys.profile(id) });
      // La fin d'adhésion change les inscrits des séances à venir (#1967).
      qc.invalidateQueries({ queryKey: queryKeys.trainingSessions() });
      qc.invalidateQueries({ queryKey: ["admin-training-session"] });
    },
  });
}

/** L'entrée est datée du jour **local** : laissée au serveur, elle prendrait
 * sa date UTC, la veille pour une note saisie après minuit à Paris. */
export function useAddProfileLogEntry() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, text, key }: { id: number; text: string; key: string }) =>
      apiClient.addProfileLogEntry(id, text, localToday(), key),
    onSuccess: (_donnees, { id }) => {
      qc.invalidateQueries({ queryKey: queryKeys.profile(id) });
    },
  });
}

export function useDeleteProfileLogEntry() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, entryId }: { id: number; entryId: number }) =>
      apiClient.deleteProfileLogEntry(id, entryId),
    onSuccess: (_donnees, { id }) => {
      qc.invalidateQueries({ queryKey: queryKeys.profile(id) });
    },
  });
}

/** Le détail du profil effacé n'est pas périmé ici : la fiche encore montée le
 * redemanderait. `DeleteProfile` le retire du cache en se démontant. */
export function useDeleteProfile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiClient.deleteProfile(id),
    onSuccess: (_donnees, id) => {
      // La note d'appel en cours de saisie sur ce jeune (`AppelPresence`) part avec lui.
      qc.setQueryData<Record<number, unknown>>(queryKeys.appelLocal("notes"), (notes) => {
        if (!notes) return notes;
        const reste = { ...notes };
        delete reste[id];
        return reste;
      });
      for (const queryKey of [
        queryKeys.profiles(),
        queryKeys.measurementEvents(),
        queryKeys.trainingGroups(),
        ["admin-training-group"],
        queryKeys.trainingSessions(),
        ["admin-training-session"],
      ]) {
        qc.invalidateQueries({ queryKey });
      }
    },
  });
}

/** Seul un 4xx prouve que rien n'a été écrit. */
export function mayHaveBeenWritten(error: unknown) {
  return !(error instanceof ApiError && error.status >= 400 && error.status < 500);
}

// `randomUUID` n'existe pas hors HTTPS (essai sur un téléphone du réseau local).
const newSendKey = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, "0")).join("");

/**
 * Envoi au journal qui relit avant de renvoyer un texte resté sans réponse sûre (#2062) :
 * sans cela, une réponse perdue donne une entrée en double. Rend vrai s'il était déjà écrit.
 * La relecture ne voit pas une écriture encore en cours : le nouvel essai reprend la clé du
 * premier envoi, sous laquelle le serveur n'écrit qu'une fois (#2115).
 */
export function useSendLogEntry() {
  const add = useAddProfileLogEntry();
  const client = useQueryClient();
  return async (profileId: number, text: string, doubtful?: string) => {
    const written =
      doubtful === text &&
      !!(await apiClient.getProfile(profileId)).log_entries?.some(
        (entry) => entry.text === text && entry.entry_date === localToday(),
      );
    if (written) {
      client.invalidateQueries({ queryKey: queryKeys.profile(profileId) });
      return written;
    }
    // Hors composant (la note d'appel se referme puis se rouvre), vidée avec la session, et
    // propre au jour : le même texte un autre jour est une autre entrée.
    const slot = queryKeys.appelLocal("send-key", profileId, localToday(), text);
    const key = (doubtful === text && client.getQueryData<string>(slot)) || newSendKey();
    client.setQueryData(slot, key);
    await add.mutateAsync({ id: profileId, text, key });
    client.removeQueries({ queryKey: slot });
    return written;
  };
}

type MeasurementBody = Parameters<typeof apiClient.addProfileMeasurement>[1];

export function useAddProfileMeasurement() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      ...body
    }: MeasurementBody & { id: number }) => apiClient.addProfileMeasurement(id, body),
    onSuccess: (_donnees, { id }) => {
      qc.invalidateQueries({ queryKey: queryKeys.profile(id) });
      qc.invalidateQueries({ queryKey: queryKeys.measurementEvents() });
    },
  });
}

const sameMeasurement = (a: MeasurementBody, b: MeasurementBody) =>
  a.event === b.event &&
  a.measured_on === b.measured_on &&
  a.duration_tenths === b.duration_tenths &&
  a.training_session_id === b.training_session_id;

/**
 * Envoi d'un test qui relit la fiche avant de renvoyer après une réponse perdue (règle de
 * `useSendLogEntry`). `doubts` porte les envois restés sans réponse sûre. `onFile` est le
 * test que le serveur détient : `body`, ou un de ces envois, et alors `body` n'est pas parti.
 */
export function useSendMeasurement() {
  const add = useAddProfileMeasurement();
  const client = useQueryClient();
  return async (
    profileId: number,
    body: MeasurementBody,
    doubts: MeasurementBody[],
  ): Promise<{ onFile?: MeasurementBody; doubts: MeasurementBody[]; error?: Error }> => {
    try {
      if (doubts.length > 0) {
        const { measurements } = await apiClient.getProfile(profileId);
        const isOnFile = (doubt: MeasurementBody) => !!measurements?.some((m) => sameMeasurement(m, doubt));
        // La saisie d'abord : deux envois en doute peuvent avoir été écrits tous les deux.
        const found =
          doubts.find((doubt) => sameMeasurement(doubt, body) && isOnFile(doubt)) ?? doubts.find(isOnFile);
        if (found) {
          client.invalidateQueries({ queryKey: queryKeys.profile(profileId) });
          return { onFile: found, doubts: doubts.filter((doubt) => !sameMeasurement(doubt, found)) };
        }
      }
    } catch (error) {
      return { doubts, error: error as Error };
    }
    try {
      await add.mutateAsync({ id: profileId, ...body });
      return { onFile: body, doubts: [] };
    } catch (error) {
      // Un refus peut venir d'une séance déplacée entre-temps : la relire avant le nouvel essai.
      if (body.training_session_id !== null) {
        client.invalidateQueries({ queryKey: queryKeys.trainingSession(body.training_session_id) });
      }
      return { doubts: mayHaveBeenWritten(error) ? [...doubts, body] : doubts, error: error as Error };
    }
  };
}

export function useDeleteProfileMeasurement() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, measurementId }: { id: number; measurementId: number }) =>
      apiClient.deleteProfileMeasurement(id, measurementId),
    onSuccess: (_donnees, { id }) => {
      qc.invalidateQueries({ queryKey: queryKeys.profile(id) });
      qc.invalidateQueries({ queryKey: queryKeys.measurementEvents() });
    },
  });
}

/** Les épreuves déjà saisies, proposées en suggestions du champ « Épreuve ». */
export function useMeasurementEvents() {
  return useQuery({
    queryKey: queryKeys.measurementEvents(),
    queryFn: () => apiClient.listMeasurementEvents(),
  });
}

/** Les séances du jour auxquelles ce jeune est inscrit, pour rattacher un test. */
export function useTrainingSessionsOn(profileId: number, date: string) {
  return useQuery({
    queryKey: queryKeys.trainingSessionsOn(profileId, date),
    queryFn: () => apiClient.listTrainingSessions({ profileId, date }),
    enabled: date !== "",
  });
}
