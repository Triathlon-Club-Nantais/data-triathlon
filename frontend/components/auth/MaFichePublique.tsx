"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useId, useRef, useState } from "react";
import { AnnonceStatut, Button, Card, Input } from "@/components/tcn";
import { Skeleton } from "@/components/ui/skeleton";
import { apiClient } from "@/lib/api/client";
import { queryKeys } from "@/lib/queries/keys";
import type { PublicPageSettings } from "@/lib/types";
import { formatDate } from "@/lib/utils/date";

const CIBLE = { className: "tcn-cible-tactile", style: { display: "flex", alignItems: "center", gap: 8 } } as const;
const MASQUES = [
  ["hide_best_times", "Masquer mes records"],
  ["hide_progression", "Masquer ma progression"],
  ["hide_comparison", "Masquer la comparaison"],
] as const;
const NB_LIENS = 3;
/** Cadre de `tcn/Input` pour un `<select>` natif, que `.tcn-input` seule laisse nu. */
const CADRE_SELECT = {
  width: "100%",
  padding: "13px 16px",
  background: "var(--tcn-fill)",
  border: "1.5px solid var(--tcn-text-faint)",
  borderRadius: "var(--tcn-radius-xl)",
  color: "var(--tcn-text)",
  fontFamily: "var(--tcn-font-body)",
} as const;

/** « Ma fiche publique » (#1692) : ce que mon compte rattaché montre sur sa fiche d'athlète. */
export function MaFichePublique({ athleteId }: { athleteId: number }) {
  const reglages = useQuery({
    queryKey: queryKeys.publicPageSettings(),
    queryFn: () => apiClient.getPublicPageSettings(),
    retry: false,
  });
  if (reglages.isPending) {
    return (
      <Card aria-busy>
        <Titre />
        <Skeleton style={{ height: 120, marginTop: 12 }} />
      </Card>
    );
  }
  if (reglages.error) {
    return (
      <Card>
        <Titre />
        <p role="alert" style={{ margin: "8px 0 0" }}>
          {reglages.error.message} Rechargez la page, ou réessayez dans un instant.
        </p>
      </Card>
    );
  }
  return <Formulaire athleteId={athleteId} initial={reglages.data} />;
}

function Titre() {
  return (
    <h2 style={{ fontFamily: "var(--tcn-font-display)", fontSize: 22, fontWeight: 400, color: "var(--tcn-ink)", margin: 0 }}>
      Ma fiche publique
    </h2>
  );
}

function Formulaire({ athleteId, initial }: { athleteId: number; initial: PublicPageSettings }) {
  const ids = useId();
  const qc = useQueryClient();
  const [masques, setMasques] = useState({
    hide_best_times: initial.hide_best_times,
    hide_progression: initial.hide_progression,
    hide_comparison: initial.hide_comparison,
  });
  const [liens, setLiens] = useState(() => Array.from({ length: NB_LIENS }, (_, i) => initial.links[i] ?? ""));
  const [epingle, setEpingle] = useState(initial.pinned_participation_id);
  const [annonce, setAnnonce] = useState("");
  // Compte les modifications : un envoi ne confirme que ce qu'il a emporté.
  const version = useRef(0);

  // Pas de filtre : toute la carrière, comme la fiche publique.
  const carriere = useQuery({
    queryKey: ["mon-espace", "fiche-publique-resultats", athleteId],
    queryFn: () => apiClient.getAthlete(athleteId),
    retry: false,
  });
  const resultats = (carriere.data?.participations ?? []).filter((p) => !p.is_pending_validation);

  const enregistrer = useMutation({
    mutationFn: () =>
      apiClient.savePublicPageSettings({
        ...masques,
        links: liens.map((l) => l.trim()).filter(Boolean),
        pinned_participation_id: epingle,
      }),
    onMutate: () => {
      setAnnonce("");
      return version.current;
    },
    onSuccess: (_reglages, _variables, envoyee) => {
      if (version.current === envoyee) setAnnonce("Réglages enregistrés.");
      return qc.invalidateQueries({ queryKey: queryKeys.publicPageSettings() });
    },
  });

  return (
    <Card>
      <Titre />
      <p style={{ margin: "8px 0 0", fontSize: 13, color: "var(--tcn-text-muted)" }}>
        Masquer un bloc n&apos;efface rien : vos résultats restent publics et permettent de le recalculer. Votre fiche reste trouvable comme adversaire dans la comparaison d&apos;une autre fiche. « Masquer ma progression » et « Masquer la comparaison » agissent aussi sur les pages de résultat : la première y retire la comparaison à l&apos;édition précédente, la seconde toute comparaison avec vous.{" "}
        <Link href={`/athletes/${athleteId}`} className="underline underline-offset-2">Voir ma fiche</Link>
      </p>
      {initial.shared && (
        <p style={{ margin: "8px 0 0", fontSize: 13 }}>
          Plusieurs comptes sont rattachés à votre fiche : vos liens, votre objectif et votre résultat épinglé n&apos;y sont pas affichés.
        </p>
      )}
      <form
        onChange={() => { version.current += 1; setAnnonce(""); }}
        onSubmit={(e) => { e.preventDefault(); if (!enregistrer.isPending) enregistrer.mutate(); }}
        // Colonne à plancher nul : sinon le `<select>` prend la largeur de son plus long intitulé et élargit tous les champs hors de la carte.
        style={{ marginTop: 16, display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: 12, maxWidth: 420 }}
      >
        {MASQUES.map(([cle, libelle]) => (
          <label key={cle} {...CIBLE}>
            <input type="checkbox" checked={masques[cle]} onChange={(e) => setMasques({ ...masques, [cle]: e.target.checked })} />
            {libelle}
          </label>
        ))}
        <p id={`${ids}-sites`} style={{ margin: 0, fontSize: 13, color: "var(--tcn-text-muted)" }}>
          Profils Strava, Garmin Connect, Polar Flow ou Suunto, en https.
        </p>
        {liens.map((lien, i) => (
          <div key={i} style={{ display: "grid", gap: 4 }}>
            <label htmlFor={`${ids}-lien-${i}`} style={{ fontWeight: 600 }}>Lien {i + 1}</label>
            <Input
              id={`${ids}-lien-${i}`}
              aria-describedby={`${ids}-sites`}
              type="url"
              maxLength={200}
              placeholder="https://www.strava.com/athletes/…"
              value={lien}
              onChange={(e) => setLiens(liens.map((l, j) => (j === i ? e.target.value : l)))}
            />
          </div>
        ))}
        <label htmlFor={`${ids}-epingle`} style={{ fontWeight: 600 }}>Résultat épinglé</label>
        <select
          id={`${ids}-epingle`}
          className="tcn-input"
          style={CADRE_SELECT}
          // Sans la liste, l'épingle enregistrée n'aurait pas d'option et le choix afficherait « Aucun ».
          disabled={!carriere.data}
          value={epingle === null ? "" : String(epingle)}
          onChange={(e) => setEpingle(e.target.value === "" ? null : Number(e.target.value))}
        >
          <option value="">Aucun</option>
          {resultats.map((p) => (
            <option key={p.id} value={p.id}>
              {p.course.name}{p.course.event_date ? `, ${formatDate(p.course.event_date)}` : ""}
            </option>
          ))}
        </select>
        {carriere.error && (
          <p style={{ margin: 0, fontSize: 13 }}>
            Vos résultats n&apos;ont pas pu être chargés : le résultat épinglé reste inchangé.
          </p>
        )}
        {enregistrer.error && (
          <p role="alert" style={{ margin: 0, color: "var(--tcn-danger)", fontSize: 13 }}>{enregistrer.error.message}</p>
        )}
        <AnnonceStatut texte={annonce} />
        <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 12 }}>
          <Button type="submit" aria-disabled={enregistrer.isPending || undefined}>Enregistrer</Button>
          <span aria-hidden="true" style={{ fontSize: 14, fontWeight: 600 }}>{annonce}</span>
        </div>
      </form>
    </Card>
  );
}
