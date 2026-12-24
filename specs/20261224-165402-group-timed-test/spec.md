# Feature Specification: Saisir un test chronométré pour un groupe

**Feature Branch**: `feat/group-timed-test`
**Created**: 2026-12-24
**Status**: Draft
**Input**: issue #2051

## User Scenarios & Testing

### User Story 1 (P1) : une épreuve, une durée par participant

Au bord du bassin, sur téléphone, un encadrant ouvre la séance, saisit l'épreuve une
fois, puis une durée en face de chaque participant, et enregistre le tout.

**Acceptance Scenarios** :

1. **Given** une séance avec des participants et `jeunes:write`, **When** il saisit
   l'épreuve et des durées puis enregistre, **Then** chaque ligne remplie devient un test
   daté du jour de la séance et rattaché à elle.
2. **Given** une ligne vide, **Then** elle est ignorée.
3. **Given** une durée illisible, **Then** sa ligne la signale et rien n'est envoyé.
4. **Given** une durée lisible, **Then** la durée comprise s'affiche sur la ligne avant l'envoi.

### User Story 2 (P1) : échec partiel

1. **Given** un envoi dont une partie échoue, **Then** l'écran nomme les durées non
   enregistrées et garde leur saisie.
2. **Given** ce nouvel essai, **Then** les durées déjà enregistrées ne repartent pas.
3. **Given** une réponse perdue (réseau, 5xx), **When** il réessaie, **Then** la fiche est
   relue avant tout renvoi et un test déjà écrit n'est pas écrit deux fois.

### Edge Cases

- Sans `jeunes:write`, ni lien ni formulaire.
- Saisie non enregistrée : quitter demande confirmation.
- Un jeune désinscrit entre-temps : sa saisie reste visible, le serveur refuse et la ligne le dit.
- La liste des jeunes illisible : pas de saisie (on ne chronomètre pas des numéros).

## Requirements

- **FR-001** : accès depuis l'appel de la séance, réservé à `jeunes:write`.
- **FR-002** : une épreuve (mêmes suggestions que la fiche) pour toutes les lignes.
- **FR-003** : une ligne par inscrit, triée par nom, avec deux champs « min » (clavier
  numérique) et « s » (clavier décimal), analysés comme la durée de la fiche.
- **FR-004** : lignes vides ignorées ; illisible signalé ; « Compris : … » avant l'envoi.
- **FR-005** : échec partiel nommé, saisie gardée, pas de renvoi des réussites ni de doublon.
- **FR-006** : cibles de 44 px à 360 px ; aucune saisie tenue par le cache de requêtes.
- **FR-007** : aucun classement ni barème ; API et schéma inchangés.
- **FR-008** : quitter pendant un envoi arrête les envois suivants ; après un refus, la séance est relue.

## Success Criteria

- **SC-001** : 16 durées se saisissent sur un seul écran, épreuve saisie une fois.
- **SC-002** : aucun doublon après un échec partiel suivi d'un nouvel essai.

## Clarifications

Choix retenus sans blocage, à confirmer par le propriétaire :

- Tous les inscrits sont listés, absents compris (marqués « Absent ») : une ligne vide est ignorée.
- La date est celle de la séance, sans champ.
- Deux champs « min » et « s » : aucun clavier de téléphone n'offre à la fois les chiffres
  et « : ». Plus d'une heure se saisit en minutes (62 min 05 s).
- Une durée illisible bloque tout l'envoi, plutôt que d'enregistrer une partie.
- Point d'entrée : l'appel de la séance seulement.
- Relecture après réponse perdue : même règle que #2062 (même épreuve, séance, date et
  durée = déjà écrit). Un rechargement de page oublie ce doute.
