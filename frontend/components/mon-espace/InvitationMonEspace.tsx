"use client";

import Link from "next/link";
import { nomComplet, OPEN_PICKER_EVENT, useSelectedAthlete } from "@/components/layout/AthletePicker";
import { Card } from "@/components/tcn";
import type { SessionUser } from "@/lib/types";

const INTRO_MON_ESPACE =
  "Mon espace réunit vos chiffres et vos résultats. Il est réservé aux membres du club dont le compte est rattaché à leur fiche d'athlète.";

/**
 * Mon espace et la déclaration de bénévolat (#1976) sont réservés au membre
 * connecté dont le compte est rattaché à sa fiche (#1325) : le visiteur est invité à se connecter, le compte non rattaché
 * à trouver sa fiche (palette), puis « C'est moi » sur la fiche.
 */
export function InvitationMonEspace({
  session,
  intro = INTRO_MON_ESPACE,
}: {
  session: SessionUser | null;
  intro?: string;
}) {
  const demande = session?.athlete_claim ?? null;
  const retenu = useSelectedAthlete();
  // Un seul mot est souvent un identifiant (GitHub), qui ne trouverait personne.
  const mots = session?.display_name?.trim().split(/\s+/) ?? [];
  const texteDeDepart = mots.length >= 2 ? mots.join(" ") : "";
  return (
    <Card>
      <p style={{ margin: 0 }}>{intro}</p>
      <div style={{ marginTop: 14 }}>
        {session === null ? (
          <Link href="/login" className="tcn-cible-tactile inline-flex items-center font-semibold underline underline-offset-2">
            Se connecter
          </Link>
        ) : demande?.status === "pending" ? (
          <p role="status" style={{ margin: 0, color: "var(--tcn-text-muted)" }}>
            Votre demande de rattachement à la fiche de {nomComplet(demande.athlete)} est en attente : le club la valide. Revenez sur cette page pour connaître la réponse. Elle affichera vos résultats si la demande est validée.
          </p>
        ) : !session.is_member ? (
          <>
            <p style={{ margin: "0 0 8px", color: "var(--tcn-text-muted)" }}>Cette page est réservée aux adhérents du club.</p>
            <Link href="/mon-compte#demande-adhesion" className="tcn-cible-tactile inline-flex items-center font-semibold underline underline-offset-2">
              {session.member_request?.status === "pending"
                ? "Voir ma demande d'adhésion (en attente)"
                : "Demander à rejoindre le club"}
            </Link>
          </>
        ) : (
          <>
            {demande?.status === "rejected" && (
              <p style={{ margin: "0 0 8px", color: "var(--tcn-text-muted)" }}>Votre précédente demande a été refusée.</p>
            )}
            {retenu && retenu.id !== demande?.athlete.id && (
              <p style={{ margin: "0 0 8px" }}>
                <Link href={`/athletes/${retenu.id}`} className="ph-no-capture tcn-cible-tactile inline-flex items-center font-semibold underline underline-offset-2">
                  Continuer avec la fiche de {nomComplet(retenu)}
                </Link>
              </p>
            )}
            <button
              type="button"
              onClick={() => window.dispatchEvent(new CustomEvent(OPEN_PICKER_EVENT, { detail: texteDeDepart }))}
              className="tcn-cible-tactile inline-flex items-center text-left font-semibold text-accent-ink hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--tcn-orange)]"
            >
              Trouvez votre fiche, puis demandez le rattachement avec « C&apos;est moi » →
            </button>
            <p style={{ margin: "8px 0 0", fontSize: 13, color: "var(--tcn-text-muted)" }}>
              Pas encore de résultat publié ? Votre fiche apparaîtra avec le premier.
            </p>
          </>
        )}
      </div>
    </Card>
  );
}
