# Tasks: Supprimer une entrée du journal ou un profil jeune

## Backend

- [x] T001 Tests API : entrée supprimée (204, l'autre reste), 404 (autre profil, inconnue), 401/403, trace sans contenu ni nom
- [x] T002 Tests API : profil supprimé avec journal, test, groupe et présences ; séances et groupes restent ; 404, 401/403, trace
- [x] T003 `profile_repository` (entrée), `profile_service.erase_profile`/`delete_profile`/`delete_log_entry`, purge branchée, routes, commentaires des modèles

## Frontend

- [x] T004 Tests `DeleteProfile` et `DeleteLogEntry` : confirmation, appel, retour à la liste, renoncement, masqués sans `jeunes:write` ; libellés du journal
- [x] T005 Client API, hooks, composants, pose dans `ProfileDetail`, libellés

## Finitions

- [x] T006 Politique de confidentialité, guide, docs
- [x] T007 Essai navigateur 360 et 1280 px, revues
