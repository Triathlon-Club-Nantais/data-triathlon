"use client";
import { useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { toast } from "sonner";
import type { AthleteSeasonActivity } from "@/lib/types";
import { AnnonceStatut, Button, Card, Input, VousChip } from "@/components/tcn";
import { useValidateSeason } from "@/lib/queries/admin/data";
import { ApiError } from "@/lib/api/client";
import { useSelectedAthlete } from "@/components/layout/AthletePicker";
import { trouverRang } from "@/lib/utils/rang";
import { foldAccents } from "@/lib/utils/text";
import { motCompte, plural } from "@/lib/utils/format";
import { SEUIL_RAPPEL_POSITION } from "@/lib/club";
import { SEXE_PARAM, SPORTS_PARAM, chezLesSexe, federalOnlyFromParam, genderFromSexeParam } from "@/lib/scope";
import { FieldLabel } from "@/components/layout/FieldLabel";
import { RetirerFiltreSexe } from "@/components/layout/RetirerFiltreSexe";
import { SexeToggle } from "@/components/layout/SexeToggle";
import { AthleteSortToggle, SORT_DEFAULT, SORT_PARAM, sortTypeFromParam } from "./AthleteSortToggle";
import { RappelPosition } from "./RappelPosition";

/**
 * Filtre en mémoire (#382) — même liste déjà chargée que le tri, pas d'aller-retour
 * réseau. Mot à mot comme `name_filter` côté API (#357) : chaque mot du terme doit
 * matcher nom+prénom, sans quoi « Jean Dupont » (ordre naturel) ne trouve rien.
 */
function filterAthletes(athletes: AthleteSeasonActivity[], query: string): AthleteSeasonActivity[] {
  const mots = foldAccents(query.trim()).split(/\s+/).filter(Boolean);
  if (mots.length === 0) return athletes;
  return athletes.filter((a) => {
    const cible = foldAccents(`${a.nom} ${a.prenom}`);
    return mots.every((mot) => cible.includes(mot));
  });
}

/** Statut de validation (#709, FR-014) — filtre client, comme le tri (research.md). */
type FiltreValidation = "tous" | "valides" | "non_valides" | "quota_met_unvalidated";

const EXPORT_STATUS: Record<Exclude<FiltreValidation, "tous">, string> = {
  valides: "validated",
  non_valides: "not_validated",
  quota_met_unvalidated: "quota_met_unvalidated",
};

/** Quota atteint (#1542, barème calculé par le serveur) mais saison pas encore validée. */
function isAwaitingValidation(a: AthleteSeasonActivity): boolean {
  return a.quota_met === true && a.season_validated === false;
}

function filterByValidation(
  athletes: AthleteSeasonActivity[],
  filtre: FiltreValidation,
): AthleteSeasonActivity[] {
  if (filtre === "valides") return athletes.filter((a) => a.season_validated === true);
  if (filtre === "non_valides") return athletes.filter((a) => a.season_validated === false);
  if (filtre === "quota_met_unvalidated") return athletes.filter(isAwaitingValidation);
  return athletes;
}

// Nom vide (import mal renseigné) en fin de tri, pas en tête (Edge Cases du
// spec) : sans ce garde-fou, "" précède tout nom non vide en localeCompare.
function byNomPrenom(a: AthleteSeasonActivity, b: AthleteSeasonActivity): number {
  const aVide = a.nom === "" ? 1 : 0;
  const bVide = b.nom === "" ? 1 : 0;
  if (aVide !== bVide) return aVide - bVide;
  return a.nom.localeCompare(b.nom, "fr") || a.prenom.localeCompare(b.prenom, "fr");
}

/** Tri en mémoire (#274) — la liste est déjà entièrement chargée, cf. research.md. */
function sortAthletes(
  athletes: AthleteSeasonActivity[],
  sort: ReturnType<typeof sortTypeFromParam>,
): AthleteSeasonActivity[] {
  if (sort === "nom") return [...athletes].sort(byNomPrenom);
  // Défaut : total réel d'épreuves décroissant (#709), égalité départagée par nom de famille.
  return [...athletes].sort((a, b) => b.total_count - a.total_count || byNomPrenom(a, b));
}

/**
 * Liste des athlètes actifs d'une saison (#274) — nom + nombre d'épreuves.
 * Scope/saison/discipline arrivent déjà filtrés depuis la page. Le tri et la
 * recherche (#382), eux, sont purement client — la liste est déjà entièrement
 * chargée (cf. `sortAthletes`/`filterAthletes`, mêmes limites que `research.md`).
 */
export function AthleteSeasonList({
  athletes,
  season = null,
  canValidate = false,
}: {
  athletes: AthleteSeasonActivity[];
  /** Saison affichée quand elle est unique : la validation en dépend. */
  season?: number | null;
  /** Pouvoir `athletes:season_validate` (#1953). Confort d'écran, l'API reste juge. */
  canValidate?: boolean;
}) {
  const sp = useSearchParams();
  const sort = sortTypeFromParam(sp.get(SORT_PARAM) ?? undefined);
  const gender = genderFromSexeParam(sp.get(SEXE_PARAM));
  const [query, setQuery] = useState("");
  // #709 — le statut de validation n'est significatif que sur une saison
  // unique (research.md D9) : l'API rend `season_validated` uniforme (`null`
  // pour tous, ou non-`null` pour tous) selon `seasons`, jamais mixte.
  const singleSeason = athletes[0]?.season_validated !== null;
  const [filtreValidation, setFiltreValidation] = useState<FiltreValidation>("tous");
  // Athlète retenu (#504) : lu inconditionnellement — un hook ne se cale pas
  // derrière le retour anticipé de la liste vide.
  const athleteRetenu = useSelectedAthlete();
  const router = useRouter();
  const validate = useValidateSeason();
  const [selected, setSelected] = useState<ReadonlySet<number>>(new Set());
  const [validating, setValidating] = useState(false);
  const [selectionSeason, setSelectionSeason] = useState(season);
  if (season !== selectionSeason) {
    setSelectionSeason(season);
    setSelected(new Set());
  }

  if (athletes.length === 0) {
    return (
      <Card padding={0} style={{ overflow: "hidden" }}>
        <div style={{ padding: 40, textAlign: "center", color: "var(--tcn-text-faint)", fontSize: 14 }}>
          Aucun athlète actif sur cette saison. Essayez une autre saison.
        </div>
      </Card>
    );
  }

  const duSexe = gender ? athletes.filter((a) => a.gender === gender) : athletes;
  const parNom = filterAthletes(duSexe, query);
  const filtered = filterByValidation(parNom, singleSeason ? filtreValidation : "tous");
  const sorted = sortAthletes(filtered, sort);
  const voirTous = <RetirerFiltreSexe label="Voir tous les athlètes" />;

  // Rang calculé sur la liste **complète** du sexe filtré, triée par volume et non filtrée
  // par la recherche — jamais sur `sort` : « 41ᵉ du club » promet un rang de
  // club, cohérent avec l'ordre de `club_roster` (backend, #581), toujours
  // trié par volume ; le laisser suivre le tri d'affichage ferait mentir le
  // mot « club » dès qu'on bascule sur le tri alphabétique (revue de code,
  // #504). Le rappel de `/club` lui-même reste générique, sans numéro de
  // rang : son roster arrive déjà plafonné côté SQL, `RosterApercu` n'a donc
  // pas de liste complète où chercher un rang au-delà de l'aperçu.
  const rangComplet = sortAthletes(duSexe, SORT_DEFAULT);
  const rang = athleteRetenu
    ? trouverRang(athleteRetenu.id, rangComplet.map((a) => a.id))
    : null;
  const rappelVisible = rang !== null && rang > SEUIL_RAPPEL_POSITION;

  const selectable = canValidate && season !== null && filtreValidation === "quota_met_unvalidated";
  // Seules les lignes affichées partent : une case masquée par la recherche ne valide rien.
  const selection = selectable ? sorted.filter((a) => selected.has(a.id)) : [];

  const allSelected = sorted.length > 0 && selection.length === sorted.length;

  // Les filtres de l'écran, rejoués par l'API sur la même requête que la liste.
  const exportParams = new URLSearchParams({
    seasons: season === null ? (sp.get("seasons") ?? "") : String(season),
    federal_only: String(Boolean(federalOnlyFromParam(sp.get(SPORTS_PARAM) ?? undefined))),
  });
  if (gender) exportParams.set("gender", gender);
  if (query.trim()) exportParams.set("q", query.trim());
  if (singleSeason && filtreValidation !== "tous") exportParams.set("status", EXPORT_STATUS[filtreValidation]);

  function toggle(id: number) {
    const next = new Set(selected);
    if (!next.delete(id)) next.add(id);
    setSelected(next);
  }

  // Les coches des lignes masquées restent en l'état.
  function toggleAll() {
    const next = new Set(selected);
    for (const a of sorted) {
      if (allSelected) next.delete(a.id);
      else next.add(a.id);
    }
    setSelected(next);
  }

  async function validateSelection() {
    if (validating || selection.length === 0) return;
    setValidating(true);
    const handled = new Set<number>();
    const already: string[] = [];
    const failed: string[] = [];
    let forbidden = false;
    // Une requête par athlète : chaque validation a sa ligne au journal.
    for (const a of selection) {
      const name = `${a.prenom} ${a.nom}`;
      try {
        await validate.mutateAsync({ athleteId: a.id, season: season! });
        handled.add(a.id);
      } catch (error) {
        const status = error instanceof ApiError ? error.status : null;
        if (status === 409) {
          already.push(name);
          handled.add(a.id);
        } else {
          failed.push(name);
          forbidden ||= status === 403;
        }
      }
    }
    const done = handled.size - already.length;
    if (done > 0) toast.success(`${motCompte(done, "saison")} ${plural(done, "validée")}.`);
    if (already.length > 0) toast.info(`Saison déjà validée pour ${already.join(", ")}.`);
    if (failed.length > 0) {
      toast.error(
        forbidden
          ? `Vous n'avez pas le droit de valider les saisons. Non validé : ${failed.join(", ")}.`
          : `Validation non enregistrée pour ${failed.join(", ")}. Réessayez dans un instant.`,
      );
    }
    setSelected((current) => new Set([...current].filter((id) => !handled.has(id))));
    setValidating(false);
    router.refresh();
  }

  return (
    <div className="space-y-3">
      <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", gap: 12 }}>
        <Input
          type="search"
          icon={<span>⌕</span>}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Rechercher un athlète (nom, prénom)"
          aria-label="Rechercher un athlète"
          containerStyle={{ maxWidth: 320, flex: 1 }}
        />
        <AthleteSortToggle />
        <div>
          <FieldLabel>Sexe</FieldLabel>
          <SexeToggle />
        </div>
        {singleSeason && (
          <div>
            <FieldLabel>Validation</FieldLabel>
            <div role="radiogroup" aria-label="Validation" style={{ display: "inline-flex", flexWrap: "wrap", gap: 8 }}>
              {(
                [
                  ["tous", "Toutes"],
                  ["valides", "Saison validée"],
                  ["non_valides", "Saison non validée"],
                  ["quota_met_unvalidated", "Quota atteint, à valider"],
                ] as [FiltreValidation, string][]
              ).map(([valeur, libelle]) => (
                <label
                  key={valeur}
                  className="tcn-cible-tactile"
                  style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: 13 }}
                >
                  <input
                    type="radio"
                    name="filtre-validation"
                    value={valeur}
                    checked={filtreValidation === valeur}
                    onChange={() => setFiltreValidation(valeur)}
                  />
                  {libelle}
                </label>
              ))}
            </div>
          </div>
        )}
      </div>
      {canValidate && (
        <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", justifyContent: "flex-end", gap: 12 }}>
          <AnnonceStatut texte={validating ? "Validation en cours…" : ""} />
          {selectable && (
            // Jamais `disabled` : le bouton perdrait le focus clavier (#644).
            <Button
              size="sm"
              onClick={validateSelection}
              aria-disabled={selection.length === 0 || validating}
              aria-busy={validating}
              style={{ opacity: selection.length === 0 || validating ? 0.55 : undefined }}
            >
              {validating ? "Validation en cours…" : `Valider la sélection (${selection.length})`}
            </Button>
          )}
          <a
            href={`/api/v1/admin/season-validations.csv?${exportParams}`}
            download
            aria-describedby="export-content"
            className="tcn-cible-tactile inline-flex items-center text-sm font-semibold text-accent-ink underline underline-offset-2"
          >
            Exporter la liste affichée (CSV)
          </a>
          <p id="export-content" style={{ flexBasis: "100%", textAlign: "right", fontSize: 12, color: "var(--tcn-text-faint)" }}>
            Le fichier reprend la liste affichée et ses filtres : {motCompte(sorted.length, "athlète")}.
          </p>
        </div>
      )}
      <RappelPosition
        visible={rappelVisible}
        epreuves={rang ? rangComplet[rang - 1].total_count : 0}
        rang={rang ?? 0}
        gender={gender}
        hrefAncre={athleteRetenu ? `#athlete-${athleteRetenu.id}` : "#"}
      />
      {/* WCAG 4.1.3 — la recherche change le contenu de la liste sans déplacer
          le focus : sans cette annonce, un lecteur d'écran ne signale ni le
          nombre de résultats ni le basculement vers l'état vide (revue #382). */}
      <p className="sr-only" role="status">
        {motCompte(sorted.length, "athlète")} {plural(sorted.length, "trouvé")}
      </p>
      {sorted.length === 0 ? (
        <Card padding={0} style={{ overflow: "hidden" }}>
          <div style={{ padding: 40, textAlign: "center", color: "var(--tcn-text-faint)", fontSize: 14 }}>
            {duSexe.length === 0 && gender ? (
              <>
                <p>Aucun athlète actif {chezLesSexe(gender)} sur cette saison.</p>
                {voirTous}
              </>
            ) : parNom.length === 0 ? (
              gender && filterAthletes(athletes, query).length > 0 ? (
                <>
                  <p>Aucun athlète ne correspond à « {query.trim()} » {chezLesSexe(gender)}.</p>
                  {voirTous}
                </>
              ) : (
                <>Aucun athlète ne correspond à « {query.trim()} ». Essayez un autre nom.</>
              )
            ) : (
              // #1542, #1562 : le nom trouve, c'est le filtre de statut qui a vidé
              // la liste. « Afficher tous » garde la recherche.
              <>
                <p>Aucun athlète ne correspond à ce statut sur cette saison.</p>
                <Button variant="secondary" size="sm" onClick={() => setFiltreValidation("tous")} style={{ marginTop: 12 }}>
                  Afficher tous
                </Button>
              </>
            )}
          </div>
        </Card>
      ) : (
        <Card padding={0} style={{ overflow: "hidden" }}>
          {selectable && (
            <label
              className="tcn-cible-tactile"
              style={{
                display: "flex",
                alignItems: "center",
                gap: 8,
                padding: "8px 16px",
                fontSize: 13,
                borderBottom: "1px solid var(--tcn-border-faint)",
              }}
            >
              <input
                type="checkbox"
                checked={allSelected}
                // `indeterminate` n'existe pas en attribut HTML.
                ref={(el) => {
                  if (el) el.indeterminate = selection.length > 0 && !allSelected;
                }}
                onChange={toggleAll}
                disabled={validating}
              />
              Tout sélectionner
            </label>
          )}
          {sorted.map((a) => {
            const moi = athleteRetenu?.id === a.id;
            const row = (
              <Link
                key={a.id}
                id={`athlete-${a.id}`}
                href={`/athletes/${a.id}`}
                className={moi ? "tcn-rowlink tcn-rowlink--moi" : "tcn-rowlink"}
                style={{
                  display: "flex",
                  flex: 1,
                  // Sans lui, un nom long pousse la ligne cochable hors de la carte.
                  minWidth: 0,
                  alignItems: "center",
                  justifyContent: "space-between",
                  padding: "14px 26px",
                  borderBottom: "1px solid var(--tcn-border-faint)",
                }}
              >
                <div style={{ display: "flex", flexWrap: "wrap", minWidth: 0, alignItems: "center", gap: 8, fontSize: 15, color: "var(--tcn-ink)", fontWeight: 700 }}>
                  <span>
                    <span data-testid="athlete-row-nom">{a.nom}</span>{" "}
                    <span style={{ fontWeight: 500, color: "var(--tcn-text-faint)" }}>{a.prenom}</span>
                  </span>
                  {moi && <VousChip />}
                  {singleSeason && a.season_validated && (
                    <span
                      style={{
                        fontSize: 11,
                        fontWeight: 700,
                        color: "var(--tcn-orange-deeper)",
                        border: "1px solid var(--tcn-orange)",
                        borderRadius: 6,
                        padding: "1px 6px",
                        whiteSpace: "nowrap",
                      }}
                    >
                      Saison validée
                    </span>
                  )}
                  {isAwaitingValidation(a) && (
                    <span
                      style={{
                        fontSize: 11,
                        fontWeight: 700,
                        color: "var(--tcn-success-text)",
                        border: "1px solid var(--tcn-success-border)",
                        borderRadius: 6,
                        padding: "1px 6px",
                        whiteSpace: "nowrap",
                      }}
                    >
                      Quota atteint
                    </span>
                  )}
                </div>
                <div style={{ textAlign: "right" }}>
                  <div
                    data-testid="athlete-row-total"
                    style={{ fontSize: 14, color: "var(--tcn-text-faint)", fontWeight: 600 }}
                  >
                    <span>{a.total_count}</span>{" "}
                    <span>{plural(a.total_count, "épreuve")}</span>
                  </div>
                  {(a.validated_count !== a.total_count ||
                    a.club_affiliated_count !== a.total_count) && (
                    // #709 — le détail n'apparaît que si les compteurs divergent
                    // (FR-004) : pas de bruit répété sur les 315 lignes du cas
                    // courant, où la donnée source est complète.
                    <div
                      data-testid="athlete-row-detail"
                      style={{ fontSize: 12, color: "var(--tcn-text-faint)" }}
                    >
                      dont {motCompte(a.validated_count, "résultat")} {plural(a.validated_count, "vérifié")} ·{" "}
                      {motCompte(a.club_affiliated_count, "affilié")} au club
                    </div>
                  )}
                </div>
              </Link>
            );
            if (!selectable) return row;
            return (
              <div key={a.id} style={{ display: "flex", alignItems: "stretch" }}>
                <label
                  className="tcn-cible-tactile"
                  style={{
                    display: "flex",
                    alignItems: "center",
                    paddingLeft: 16,
                    borderBottom: "1px solid var(--tcn-border-faint)",
                  }}
                >
                  <input
                    type="checkbox"
                    checked={selected.has(a.id)}
                    onChange={() => toggle(a.id)}
                    disabled={validating}
                    aria-label={`Sélectionner ${a.prenom} ${a.nom}`}
                  />
                </label>
                {row}
              </div>
            );
          })}
        </Card>
      )}
    </div>
  );
}
