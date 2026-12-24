"use client";
import { useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { AnnonceStatut } from "@/components/tcn";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/ui/empty-state";
import { useCreateProfile, useProfiles } from "@/lib/queries/admin/youth";
import { useSession } from "@/lib/queries/auth";
import { messageDeRefus } from "@/lib/api/refus";
import { calculerAge } from "@/lib/utils/age";
import { motCompte } from "@/lib/utils/format";
import { foldAccents } from "@/lib/utils/text";

/**
 * Liste des profils individuels (#867, epic #863) — cartes seules, sans
 * double-arbre grille/cartes (#461) : l'usage principal est le téléphone
 * (research.md D3 de la feature), une grille desktop n'a pas de valeur
 * ajoutée sur un écran à quelques champs.
 */
const REFUS = { sujet: "jeunes", action: "consulter les profils" };

const INCONNUE = "Catégorie inconnue";
/** Libellés de `services/fftri_category.py`, du plus jeune au plus âgé, pour le filtre. */
const ORDRE_CATEGORIES = [
  "Moins de 6 ans",
  "Mini-poussin",
  "Poussin",
  "Pupille",
  "Benjamin",
  "Minime",
  "Cadet",
  "Junior",
  "Senior",
  INCONNUE,
];

export function ProfilesList() {
  const { data, isPending, error } = useProfiles();
  const session = useSession();
  const router = useRouter();
  const creer = useCreateProfile();
  const [prenom, setPrenom] = useState("");
  const [nom, setNom] = useState("");
  const [naissance, setNaissance] = useState("");
  // Filtre par catégorie FFTri (#1291) : aide à constituer un groupe.
  const [categorie, setCategorie] = useState("");
  const [recherche, setRecherche] = useState("");
  const champRecherche = useRef<HTMLInputElement>(null);

  // Confort d'affichage seul : chaque ressource porte sa garde côté API
  // (patron #496 — `GroupsTable`).
  const peutEcrire = session.data?.permissions.includes("jeunes:write") ?? false;

  async function soumettre(evenement: React.SyntheticEvent) {
    evenement.preventDefault();
    if (!prenom.trim() || !nom.trim()) return;
    try {
      await creer.mutateAsync(
        {
          first_name: prenom.trim(),
          last_name: nom.trim(),
          ...(naissance ? { birth_date: naissance } : {}),
        },
        // Le contact d'urgence ne se saisit que sur la fiche. Rappel du seul appel :
        // React Query le tait si l'écran a été quitté entre-temps.
        { onSuccess: (profil) => router.push(`/encadrement/jeunes/${profil.id}`) },
      );
      setPrenom("");
      setNom("");
      setNaissance("");
      toast.success("Profil créé.");
    } catch (e) {
      toast.error((e as Error).message);
    }
  }

  const presentes = new Set((data ?? []).map((profil) => profil.category ?? INCONNUE));
  const categories = ORDRE_CATEGORIES.filter((libelle) => presentes.has(libelle));
  const terme = foldAccents(recherche.trim());
  const affiches = (data ?? []).filter(
    (profil) =>
      (!categorie || (profil.category ?? INCONNUE) === categorie) &&
      foldAccents(`${profil.first_name} ${profil.last_name}`).includes(terme),
  );

  return (
    <div className="space-y-4">
      {peutEcrire && (
        <form onSubmit={soumettre} className="flex flex-wrap items-end gap-2">
          <div className="space-y-1.5">
            <Label htmlFor="jeune-prenom">Prénom</Label>
            <Input
              id="jeune-prenom"
              className="w-40"
              required
              value={prenom}
              onChange={(e) => setPrenom(e.target.value)}
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="jeune-nom">Nom</Label>
            <Input
              id="jeune-nom"
              className="w-40"
              required
              value={nom}
              onChange={(e) => setNom(e.target.value)}
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="jeune-naissance">Date de naissance</Label>
            <Input
              id="jeune-naissance"
              type="date"
              className="w-40"
              value={naissance}
              onChange={(e) => setNaissance(e.target.value)}
            />
          </div>
          <Button type="submit" disabled={creer.isPending}>
            Créer le profil
          </Button>
        </form>
      )}

      {isPending ? (
        <Skeleton className="h-40 w-full" />
      ) : error ? (
        <EmptyState {...messageDeRefus(error, REFUS)} />
      ) : !data || data.length === 0 ? (
        <EmptyState
          title="Aucun jeune référencé"
          description="Un profil rassemble le contact d'urgence et le journal de bord d'un jeune. Créez-en un pour commencer."
        />
      ) : (
        <div className="space-y-3">
          <div className="space-y-1.5 sm:max-w-xs">
            <Label htmlFor="jeunes-recherche">Rechercher un jeune</Label>
            <Input
              ref={champRecherche}
              id="jeunes-recherche"
              type="search"
              className="tcn-cible-tactile"
              value={recherche}
              onChange={(e) => setRecherche(e.target.value)}
            />
          </div>
          <AnnonceStatut texte={terme ? `${motCompte(affiches.length, "jeune")} sur ${data.length}` : ""} />
          {categories.length > 1 && (
            <div className="space-y-1.5 sm:max-w-xs">
              <Label htmlFor="jeunes-categorie">Catégorie</Label>
              <select
                id="jeunes-categorie"
                className="border-input h-9 w-full rounded-md border bg-transparent px-2 text-sm"
                value={categorie}
                onChange={(e) => setCategorie(e.target.value)}
              >
                <option value="">Toutes les catégories</option>
                {categories.map((libelle) => (
                  <option key={libelle} value={libelle}>
                    {libelle}
                  </option>
                ))}
              </select>
            </div>
          )}
          {affiches.length === 0 && (
            <div className="flex flex-wrap items-center gap-2">
              <p className="text-[var(--tcn-text-faint)] text-sm">
                Aucun jeune ne correspond à « {recherche.trim()} »{categorie && " dans cette catégorie"}.
              </p>
              <Button
                size="sm"
                variant="outline"
                className="tcn-cible-tactile"
                onClick={() => {
                  setRecherche("");
                  champRecherche.current?.focus();
                }}
              >
                Effacer la recherche
              </Button>
            </div>
          )}
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {affiches.map((profil) => {
              const age = calculerAge(profil.birth_date);
              return (
                <Link key={profil.id} href={`/encadrement/jeunes/${profil.id}`}>
                  <Card className="p-4 transition-colors hover:bg-[var(--tcn-orange-08)]">
                    <div className="font-medium">
                      {profil.first_name} {profil.last_name}
                    </div>
                    <div className="text-[var(--tcn-text-faint)] text-sm">
                      {age === null ? "Âge inconnu" : `${age} ans`} ·{" "}
                      {profil.category ?? INCONNUE}
                    </div>
                  </Card>
                </Link>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
