"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { AnnonceStatut } from "@/components/tcn/AnnonceStatut";
import { Card } from "@/components/tcn/Card";
import { Eyebrow } from "@/components/tcn/Eyebrow";
import { Input } from "@/components/tcn/Input";
import { Skeleton } from "@/components/ui/skeleton";
import { useDebounce } from "@/hooks/useDebounce";
import { apiClient } from "@/lib/api/client";
import { canBeCompared, isNameless } from "@/lib/utils/duel";
import { ordinalFr } from "@/lib/utils/format";

const PAGE = 20;
const FIELD = "duel-recherche";

/**
 * Choix d'un arrivant dans le classement public de l'épreuve (#1959). Le choix vit dans
 * `?vs=` : c'est la page qui le relit et rend la comparaison, passée en `children`.
 */
export function DuelPicker({
  courseId,
  participationId,
  selected,
  children,
}: {
  courseId: number;
  participationId: number;
  selected?: number;
  children?: ReactNode;
}) {
  const pathname = usePathname();
  const [saisie, setSaisie] = useState("");
  const q = useDebounce(saisie.trim(), 300);
  const asked = q.length >= 2;

  return (
    <section aria-labelledby="titre-duel" style={{ marginBottom: 24 }}>
      <Card>
        <h2 id="titre-duel" style={{ margin: 0 }}>
          <Eyebrow>Comparer à un autre athlète</Eyebrow>
        </h2>
        <label
          htmlFor={FIELD}
          style={{ display: "block", margin: "12px 0 6px", fontSize: 13, fontWeight: 700, color: "var(--tcn-text-muted)" }}
        >
          Chercher un athlète arrivé sur cette épreuve
        </label>
        <Input
          id={FIELD}
          type="search"
          value={saisie}
          onChange={(e) => setSaisie(e.target.value)}
          placeholder="Nom ou prénom"
          autoComplete="off"
        />
        {asked && (
          <Candidates
            courseId={courseId}
            participationId={participationId}
            q={q}
            href={(id) => `${pathname}?vs=${id}`}
            selected={selected}
            onPick={() => {
              setSaisie("");
              document.getElementById(FIELD)?.focus();
            }}
          />
        )}
        {children}
        {selected != null && (
          <Link
            href={pathname}
            scroll={false}
            className="tcn-cible-tactile underline underline-offset-2"
            style={{ display: "inline-block", marginTop: 8, fontSize: 13 }}
          >
            Retirer la comparaison
          </Link>
        )}
      </Card>
    </section>
  );
}

function Candidates({
  courseId,
  participationId,
  q,
  href,
  selected,
  onPick,
}: {
  courseId: number;
  participationId: number;
  q: string;
  href: (id: number) => string;
  selected?: number;
  onPick: () => void;
}) {
  const search = useQuery({
    queryKey: ["duel-candidates", courseId, q],
    queryFn: () => apiClient.getCourse(courseId, { q, page_size: PAGE }),
  });
  // Les lignes en attente arrivent à part (`pending_participations`) : jamais lues ici.
  const found = (search.data?.participations ?? []).filter(
    (p) => p.id !== participationId && canBeCompared(p) && !isNameless(p),
  );
  const truncated = (search.data?.total ?? 0) > PAGE;
  const message = search.isError
    ? "La recherche n'a pas abouti. Réessayez dans un instant."
    : search.data && found.length === 0
      ? "Aucun athlète arrivé ne correspond à cette recherche."
      : truncated
        ? "Trop de réponses : précisez la recherche."
        : "";

  return (
    <>
      <AnnonceStatut texte={message || (found.length ? `${found.length} proposition(s).` : "")} />
      {search.isPending && <Skeleton className="mt-2 h-11 w-full" />}
      {message && <p style={{ margin: "8px 0 0", fontSize: 13, color: "var(--tcn-text-muted)" }}>{message}</p>}
      {found.length > 0 && (
        <ul
          style={{ listStyle: "none", margin: "8px 0 0", padding: 0, maxHeight: 240, overflowY: "auto" }}
        >
          {found.map((p) => (
            <li key={p.id} style={{ marginTop: 4 }}>
              <Link
                href={href(p.id)}
                scroll={false}
                onClick={onPick}
                aria-current={p.id === selected ? "true" : undefined}
                className="tcn-rowlink"
                style={{
                  display: "block",
                  minHeight: 44,
                  padding: "12px",
                  border: "1px solid var(--tcn-text-faint)",
                  borderRadius: "var(--tcn-radius-md)",
                  fontSize: 14,
                }}
              >
                <strong>
                  {p.athlete.prenom} {p.athlete.nom}
                </strong>
                {p.rank_overall != null && ` · ${ordinalFr(p.rank_overall)}`}
                {p.total_time && ` · ${p.total_time}`}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
