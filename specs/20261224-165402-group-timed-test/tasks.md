# Tasks: test chronométré de groupe

## US1 Saisie

- [x] T001 Tests `GroupTimedTest` : une ligne par inscrit, envoi des seules lignes remplies
  avec date et séance, durée illisible signalée et rien envoyé, « Compris » avant l'envoi,
  épreuve vide, claviers, garde de saisie, rien sans `jeunes:write`
- [x] T002 Tests du lien dans `AppelPresence` (avec et sans `jeunes:write`)
- [x] T003 Partager champ « Épreuve » et « Compris » depuis `ProfileMeasurements.tsx`
- [x] T004 `GroupTimedTest`, route, lien

## US2 Échec partiel

- [x] T005 Tests : durées non enregistrées nommées et gardées, réussites non renvoyées,
  réponse perdue relue (écrite : pas de renvoi ; absente : renvoi ; relecture impossible :
  rien), coupure réseau qui échoue sans attendre
- [x] T006 `useSendMeasurement` et états par ligne

## Finitions

- [x] T007 Doc `frontend/AGENTS.md` si une règle change ; lint, types, tests ciblés
- [x] T008 Essai navigateur 360 et 1280 px sur base SQLite jetable, échec partiel compris
