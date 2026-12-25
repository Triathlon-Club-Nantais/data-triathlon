# « Ils préparent » sur la page Club : design (#1955)

Le ticket fixe la demande et ses quatre critères ; ce document ne porte que les
choix qu'il laissait ouverts.

## Consentement

- Une case par objectif, « Montrer au club que je prépare cette épreuve »,
  décochée par défaut (choix du 25/12/2026). Elle n'apparaît que pour une épreuve
  cible, et ne dépend pas de « Afficher sur ma fiche publique ».
- Colonne `season_goals.shared_with_club`, booléen, faux par défaut. Un temps ou
  un nombre d'épreuves la remet à faux, quoi qu'envoie le client.
- Le champ vit sur `MySeasonGoalRead` et sur l'export du compte, pas sur la
  réponse de la fiche publique.
- Décocher la case, supprimer l'objectif, se détacher de sa fiche ou supprimer son
  compte retire la personne de la carte : tout est relu à chaque appel.

## Qui n'apparaît jamais

- **Mineurs.** Une date de naissance de mineur connue du site écarte la personne : sur
  sa fiche, sa demande d'adhésion ou un profil de la section jeunes au même nom. Sans
  date sur la fiche, il faut au moins un résultat validé dans une catégorie adulte
  (Espoir, Senior, Master ou Vétéran), hors relais et duo parent et enfant, et aucun
  résultat dans une épreuve jeune, cadet ou junior, ni sous un libellé non reconnu comme adulte : deux
  homonymes d'une même famille partagent une fiche, et la liste des libellés de
  mineurs n'est jamais complète.
  Sans aucune preuve, la personne n'apparaît pas, même si elle a coché la case.
- **Fiche d'équipe.** Son libellé nomme des équipiers qui n'ont rien accepté.
- **Anciens adhérents.** Sans accès au site, ils ne pourraient plus décocher la case.
- **Personnes opposées.** Fiche anonymisée ou nom présent dans la liste des
  oppositions.
- **Fiche partagée par plusieurs comptes.** Même règle que la fiche publique : on
  ne sait pas qui parle.

L'écran le dit à côté de la case, sans quoi un adhérent sans catégorie connue ne
comprendrait pas son absence.

## Lecture

- `GET /club/upcoming-races`, derrière l'accès au site comme le reste de `/club` :
  une liste d'épreuves (`race_name`, `race_date`, `athletes`), de la plus proche à
  la plus lointaine, à partir du jour même. `athletes` porte `id`, `nom`, `prenom`.
- Regroupement par date et par nom, sans tenir compte des majuscules, des accents
  ni de la ponctuation. Le nom affiché est celui du premier objectif créé.
- Le temps visé et le caractère majeur ne sortent pas : le consentement porte sur
  l'épreuve.

## Écran

- Carte « Ils préparent » sur `/club`, absente s'il n'y a rien à montrer. Elle ne
  suit ni la saison, ni le sexe, ni la discipline choisis.
- Sa panne n'emporte pas la page.

## Écarté

- Un réglage unique du compte, l'inscription, le covoiturage et la messagerie.
