# Implementation Plan: test chronométré de groupe

**Branch**: `feat/group-timed-test` | **Spec**: [spec.md](./spec.md)

## Technical Context

Frontend seul (Next.js, TypeScript, React Query, Vitest). L'API existante suffit :
`GET /admin/training-sessions/{id}` (inscrits, date) et un
`POST /admin/profiles/{id}/measurements` par ligne, qui vérifie déjà la séance, le jour et
l'inscription ; `GET /admin/profiles/{id}` pour relire. **Aucune route, aucune migration.**

## Constitution Check

I (français visible, anglais technique) : oui. II : aucun backend. III : tests d'abord.
IV : contrats inchangés. V : sans objet. VI : un écran, pièces partagées avec la fiche.

## Structure

- `frontend/components/admin/jeunes/GroupTimedTest.tsx` (+ test) : l'écran.
- `frontend/app/encadrement/jeunes/appel/[id]/test/page.tsx` : la route.
- `frontend/components/admin/jeunes/ProfileMeasurements.tsx` : exporte le champ
  « Épreuve » et l'affichage « Compris », réutilisés.
- `frontend/lib/queries/admin/youth.ts` : `useSendMeasurement` (relit avant de renvoyer
  après une réponse sans certitude) ; envoi `networkMode: "always"` pour qu'une coupure
  échoue au lieu de rester en attente.
- `frontend/components/admin/jeunes/AppelPresence.tsx` : le lien.

## Décisions

Envois l'un après l'autre (serveur modeste, message par ligne). Saisie en état local ;
garde `useUnsavedGuard`. Route dédiée plutôt qu'un onglet de l'appel.
