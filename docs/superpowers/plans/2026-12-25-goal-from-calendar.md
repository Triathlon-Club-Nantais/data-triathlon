# Objectif choisi dans le calendrier : plan d'implémentation (#2036)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** choisir une épreuve à venir du calendrier comme objectif de saison.

**Architecture:** une colonne opaque `calendar_race_id` sur `season_goals`, rendue
aux seules routes du compte. Côté front, une route `GET /calendar/races` rend
`fetchRaces()`, et la recherche d'épreuve du formulaire mêle calendrier et importées.

**Tech Stack:** FastAPI, SQLAlchemy 2.0 sync, Alembic, Pydantic v2, pytest ;
Next.js 16, React Query, vitest.

**Spec:** `docs/superpowers/specs/2026-12-25-goal-from-calendar-design.md` et le ticket #2036.

## Global Constraints

- Commandes backend depuis `backend/` (`uv run …`), front depuis `frontend/`.
- Couches `api → services → repositories → DB`.
- Une seule migration Alembic, `down_revision = "c2115a7e9d04"`.
- L'identifiant du calendrier est opaque : ni découpé, ni nettoyé, ni interprété.
- Rien de neuf dans la réponse de la fiche publique.
- Une panne du calendrier ne retarde ni ne casse Mon espace.
- Français, vouvoiement et le mot « épreuve » dans l'UI ; anglais pour identifiants, tests, logs.
- Pas de tiret de ponctuation (—, –) dans le code ni les textes produits.
- Commentaires seulement pour une raison que le code ne montre pas.
- Commits Conventional Commits, sans trailer et sans mention d'un assistant ou d'une IA.
- Pendant la tâche, tests ciblés seulement ; les suites complètes sont lancées une fois en fin de branche.

## Review Focus

1. `course_id` et `calendar_race_id` envoyés ensemble : l'épreuve importée gagne, l'identifiant est effacé (tâche 1).
2. Flux en panne : la recherche importée et la saisie libre marchent, l'écran le dit (tâche 2).
3. Modifier le temps visé d'un objectif du calendrier : identifiant, nom et date inchangés (tâche 2).
4. Changer pour une épreuve sans discipline unique : la discipline précédente ne reste pas (tâche 2).
5. Épreuve annulée, passée ou de la saison suivante : jamais proposée (tâche 2).

---

### Task 1: Colonne et API

**Files:**
- Modify: `backend/app/models/season_goal.py`, `backend/app/schemas/season_goal.py`, `backend/app/services/season_goals.py` (`_fields`), `backend/app/api/v1/auth.py` (routes d'objectifs), `backend/app/schemas/account_export.py`
- Create: une migration dans `backend/alembic/versions/`
- Test: `backend/tests/test_services/test_season_goals.py`, `backend/tests/test_api/test_season_goals_api.py`, `backend/tests/test_api/test_my_export_api.py`, `backend/tests/test_api/test_athletes_api.py`, `backend/tests/test_migrations.py`

**Interfaces:**
- Produces: `SeasonGoal.calendar_race_id: str | None` ; `SeasonGoalWrite.calendar_race_id: str | None = Field(None, min_length=1, max_length=200)` ; `MySeasonGoalRead(SeasonGoalRead)` avec `calendar_race_id: str | None` et son `of(progress)` ; `ExportedSeasonGoal.calendar_race_id: str | None`.

- [ ] **Step 1: Tests en échec**
  - service : création `kind="race"`, `race_name`, `race_date`, `calendar_race_id="2027-05-15-angers"` : la colonne vaut `"2027-05-15-angers"` ;
  - service : `update` avec le même identifiant le conserve ; `update` sans identifiant le met à `None` ;
  - service : `course_id` et `calendar_race_id` ensemble : `calendar_race_id is None`, `course_id` gardé ;
  - service : `kind="count"` avec `calendar_race_id` : `None` ;
  - API : `POST` puis `GET` des objectifs du compte rendent `calendar_race_id` ; chaîne vide ou de 201 caractères : 422 ;
  - API publique : l'objectif public de la fiche n'a pas la clé `calendar_race_id` ;
  - export : l'objectif exporté porte `calendar_race_id` ;
  - migration : ajouter `"calendar_race_id"` à l'ensemble de `test_season_goals_table_up_and_down`.
- [ ] **Step 2: Vérifier l'échec** : `uv run pytest tests/test_services/test_season_goals.py tests/test_api/test_season_goals_api.py tests/test_api/test_my_export_api.py tests/test_api/test_athletes_api.py -n 0`, échecs sur les nouveaux tests seulement.
- [ ] **Step 3: Implémenter.** Colonne `String(200)` nullable avec un commentaire « identifiant opaque, seule clé qui survit à un report de date ». `_fields` écrit toujours la clé `calendar_race_id`. `MySeasonGoalRead` remplace `SeasonGoalRead` dans `auth.py` seulement.
- [ ] **Step 4: Migration** (`uv run alembic revision --autogenerate`), relue à la main : `add_column` et `drop_column`, rien d'autre.
- [ ] **Step 5: Vérifier** : la commande du step 2, puis `uv run pytest tests/test_migrations.py --migrations -k "season_goals" -n 0`, `uv run alembic heads` (une tête), `uv run ruff check .`. Tout vert.
- [ ] **Step 6: Commit** `feat(goals): keep the calendar race id on a season goal (#2036)`

### Task 2: Route, recherche et formulaire

**Files:**
- Create: `frontend/app/calendar/races/route.ts` et `route.test.ts`, `frontend/lib/queries/calendar.ts`
- Modify: `frontend/lib/calendar/races.ts`, `frontend/lib/queries/keys.ts`, `frontend/lib/types.ts`, `frontend/components/dashboard/SeasonGoals.tsx`, `frontend/components/guide/guide-content.membre.ts` (entrées « objectifs » et « calendrier »), `docs/frontend/calendrier.md`
- Test: `frontend/lib/calendar/races.test.ts`, `frontend/components/dashboard/SeasonGoals.test.tsx`

**Interfaces:**
- Consumes: `calendar_race_id` en lecture (routes du compte) et en écriture (Task 1).
- Produces:
  - `GET(): Promise<Response>` : 200 et `Race[]` en JSON, 503 sans corps si `fetchRaces()` rend `null` ;
  - `raceEventType(race: Pick<Race, "kind" | "formats">): string | null` dans `races.ts` ;
  - `goalCandidates(races: Race[], query: string, now: Date): Race[]` dans `races.ts` : à venir (`parisDay(now)`), `seasonOf(date) === currentSeason(now)`, `status !== "annule"`, filtrées par `filterRaces` ;
  - `useCalendarRaces(enabled: boolean)` dans `lib/queries/calendar.ts` : `useQuery<Race[]>` sur `fetch("/calendar/races")`, réponse non `ok` levée en erreur, `retry: false`, `staleTime` d'une heure ;
  - `SeasonGoal.calendar_race_id?: string | null` (absent de la fiche publique), ajouté au `Partial<Pick<…>>` de `SeasonGoalWrite`.

- [ ] **Step 1: Tests en échec, bibliothèque et route**
  - `raceEventType` : `("Triathlon", "XS Light Open et relais")` → `"triathlon-xs"` ; `("Triathlon", "S support D3, S Open · ½ finale France D3")` → `"triathlon-s"` ; `("Aquathlon", "S Open")` → `"aquathlon-s"` ; `("Bike & Run", "S Open")` → `"bike-run"` ; `null` pour `("Triathlon", "S, M")`, `("Triathlon", "XS Open, Jeunes 1 et 2")`, `("Triathlon", "XXL")`, `("Triathlon", "")`, `("Endurathlon", "Enduro L")`, `("Swimrun", "XS")` ;
  - `goalCandidates`, avec `now` au 2026-12-25 : garde une épreuve du 2027-08-31 ; écarte le 2027-09-01, le 2026-12-24 et une épreuve annulée ; filtre par nom sans accent ;
  - route : 200 et la liste ; 503 si `fetchRaces` rend `null` (`vi.mock("@/lib/calendar/fetch-races")`).
- [ ] **Step 2: Vérifier l'échec** : `npx vitest run lib/calendar app/calendar`.
- [ ] **Step 3: Implémenter la bibliothèque, la route et le hook.** La taille possible se vérifie contre `EVENT_TYPE_OPTIONS`, sans seconde liste.
- [ ] **Step 4: Tests en échec, formulaire** (flux simulé par `vi.stubGlobal("fetch", …)`, horloge ou dates relatives à `currentSeason()` pour rester vert en toute saison)
  - Mon espace ouvert et formulaire « Un temps à battre » : `/calendar/races` n'est pas appelée ; elle l'est une fois « Une épreuve cible » choisie ;
  - choisir une épreuve du calendrier envoie `{ kind: "race", event_type, target: null, major: false, public: false, race_name, race_date, calendar_race_id }`, sans `course_id` ;
  - la même recherche liste une ligne « à venir » et une ligne « importée », chacune avec sa date ;
  - la discipline est préremplie pour « S Open », vide et modifiable pour « S, M », y compris après une épreuve qui l'avait remplie ;
  - modifier le temps visé d'un objectif du calendrier renvoie les mêmes `calendar_race_id`, `race_name` et `race_date` ;
  - changer pour une épreuve importée ou une saisie libre n'envoie pas `calendar_race_id` ;
  - 503 : le texte « Le calendrier est indisponible : seules les épreuves importées sont proposées. » s'affiche, la recherche importée et la saisie libre marchent ;
  - erreur de `listCourses` : l'épreuve du calendrier reste proposée, l'alerte s'affiche, « Aucune épreuve » n'est pas affirmé ;
  - aucun résultat : « Aucune épreuve de la saison ne correspond. » ;
  - neuf épreuves du calendrier trouvées : huit lignes et « Précisez le nom pour voir les autres. » ;
  - onglet vide de la saison en cours : lien « Voir les épreuves à venir » vers `/calendrier` ; absent sur une saison passée.
- [ ] **Step 5: Vérifier l'échec** : `npx vitest run components/dashboard/SeasonGoals.test.tsx`.
- [ ] **Step 6: Implémenter le formulaire.** `connue` devient une union :
  `{ source: "course"; id: number; name: string } | { source: "calendar"; id: string; name: string; date: string } | null`, initialisée depuis `course_id`, sinon `calendar_race_id`. `libre` n'est vrai au départ que sans les deux. La discipline n'est verrouillée que pour `source: "course"`. L'épreuve du calendrier choisie affiche son nom et sa date. Les lignes se lisent `Nom, date (à venir, S Open)` et `Nom, date (importée, Triathlon M)`. L'annonce `aria-live` garde ses textes et compte les deux sources. Les résultats importés s'affichent sans attendre le calendrier.
- [ ] **Step 7: Textes.** Guide « objectifs » : la recherche porte sur les épreuves à venir du calendrier et sur les importées. `docs/frontend/calendrier.md` : la route, son appelant, l'identifiant opaque.
- [ ] **Step 8: Vérifier** : `npx vitest run lib/calendar app/calendar components/dashboard components/mon-espace components/guide`, `npx tsc --noEmit`, `npm run lint`. Tout vert.
- [ ] **Step 9: Commit** `feat(goals): pick a season goal from the race calendar (#2036)`
