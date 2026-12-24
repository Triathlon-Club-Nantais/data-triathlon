# Feature Specification: Supprimer une entrée du journal ou un profil jeune

**Feature Branch**: `feat/youth-deletion`

**Created**: 2026-12-24

**Status**: Draft

**Input**: Issue #1966. Le journal de bord n'accepte que des ajouts et aucune route ne supprime un profil : seule la purge de rétention le fait. Une demande d'effacement impose une intervention en base.

## Clarifications

### Session 2026-12-24

- Q: Quel pouvoir ? → A: `jeunes:write` pour les deux gestes, seul pouvoir d'écriture de l'espace. Pas de nouveau pouvoir.
- Q: Supprimer l'entrée d'un autre encadrant ? → A: oui, comme pour un test chronométré.
- Q: Les notes de séance qui nomment le jeune ? → A: non effacées : elles portent sur la séance entière, sans lien vers un profil, et peuvent citer d'autres jeunes. La confirmation demande de les relire. La purge les vide à son échéance (#1965).
- Q: Que consigne le journal d'administration ? → A: le geste, l'auteur, l'identifiant du profil, et celui de l'entrée. Jamais le texte ni le nom du jeune.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Retirer une note versée par erreur (Priority: P1)

**Independent Test**: deux entrées sur un profil ; en supprimer une après confirmation ; l'autre reste.

1. **Given** une entrée, **When** un porteur de `jeunes:write` confirme sa suppression, **Then** elle disparaît et le journal d'administration porte le geste.
2. **Given** l'identifiant d'une entrée d'un autre profil, **Then** 404, rien n'est supprimé.
3. **Given** une session sans `jeunes:write`, **Then** 401 ou 403, aucun bouton.

### User Story 2 - Effacer un profil (Priority: P1)

**Independent Test**: profil avec journal, test, groupe et présences ; le supprimer ; plus aucune ligne ne le porte, les séances et les groupes restent, l'écran revient à la liste.

1. **Given** ce profil, **When** la suppression est confirmée, **Then** profil, journal, tests, appartenances et présences sont effacés, comme par la purge.
2. **Given** la suppression faite, **Then** l'écran revient à la liste sans message d'erreur.
3. **Given** « Renoncer », **Then** rien ne change.

## Requirements

- **FR-001** : une seule implémentation de l'effacement d'un profil, partagée avec la purge de rétention.
- **FR-002** : les deux gestes s'écrivent au journal d'administration dans la même transaction.
- **FR-003** : la politique de confidentialité et le guide disent qu'un profil s'efface à la demande.

## Hors périmètre

- Modifier le texte d'une entrée.
- Purger les notes de séance à la main.
