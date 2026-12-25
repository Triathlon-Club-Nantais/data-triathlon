# Objectif choisi dans le calendrier : design (#2036)

Le ticket #2036 fixe la demande et ses huit critères ; ce document ne porte que
les choix qu'il laissait ouverts.

## Données

- Colonne `season_goals.calendar_race_id`, `String(200)`, nullable, sans index ni
  clé étrangère : l'identifiant vient d'un site tiers, il est opaque.
- L'identifiant n'a de sens que pour une épreuve cible non importée. Il est mis à
  `None` pour un temps, un nombre, ou quand `course_id` est fourni : l'épreuve
  importée porte déjà son nom et sa date.
- Le `PUT` remplace tout, comme pour les autres champs : le front renvoie
  l'identifiant pour le conserver, l'omet pour l'effacer.
- `SeasonGoalRead` sert aussi la fiche publique. Le champ vit donc sur une
  sous-classe `MySeasonGoalRead`, réservée aux routes du compte : la réponse
  publique ne change pas.

## Route du front

- `GET /calendar/races` (`frontend/app/calendar/races/route.ts`) rend les `Race` de
  `fetchRaces()`, 503 si le flux est illisible. Pas de garde d'accès : le flux est
  déjà public chez sa source, et la réponse ne porte aucune donnée du club.
- Appelée à l'ouverture de la recherche d'épreuve, jamais au chargement de Mon espace.

## Recherche

- Une saisie, une liste : d'abord les épreuves du calendrier (à venir), puis les
  importées. Le calendrier se filtre dans le navigateur avec `filterRaces`.
- Huit épreuves du calendrier au plus, comme la recherche importée. Au-delà,
  l'écran invite à préciser le nom.
- Une panne d'une source laisse l'autre utilisable, et l'écran le dit.

## Discipline

Préremplie seulement si `kind` correspond à une discipline du site et que chaque
partie de `formats` (séparée par des virgules) porte une seule et même taille, connue du site
pour cette discipline. « XS Open, Jeunes 1 et 2 » laisse donc le choix à
l'adhérent. « Bike & Run » n'a pas de taille côté site : toujours prérempli.
Sinon la discipline est vidée, pour ne pas garder celle d'une épreuve précédente.

L'import ne lit pas toujours la taille (jamais pour un aquathlon) : un objectif
« Aquathlon S » accepte donc aussi, à la date de l'épreuve, un résultat importé
sous « Aquathlon ».
