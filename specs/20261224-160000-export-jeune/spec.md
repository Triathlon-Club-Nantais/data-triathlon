# Feature Specification: Exporter un profil jeune

**Feature Branch**: `feat/youth-export` (empilée sur `feat/youth-deletion`)

**Created**: 2026-12-24

**Status**: Draft

**Input**: Issue #1964. La politique de confidentialité promet une copie réutilisable des données, mais l'export existant part du compte connecté et un profil jeune n'est lié à aucun compte.

## Clarifications

### Session 2026-12-24

- Q: Les auteurs des entrées et des tests ? → A: exclus. Ce sont des tiers, et leur nom n'est pas nécessaire à la copie des données du jeune.
- Q: Les notes de séance ? → A: exclues. Elles portent sur la séance entière et peuvent citer d'autres jeunes. Les passages qui concernent le jeune se demandent au club, qui les relit.
- Q: Le texte libre (notes, journal, contact) ? → A: exporté tel quel ; l'écran demande de le relire avant de le transmettre.
- Q: Identifiants techniques ? → A: aucun.
- Q: Trace ? → A: chaque export s'écrit au journal d'administration (auteur, identifiant du profil), sans contenu ni nom. Le nom du fichier ne porte pas non plus le nom du jeune.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Répondre à une demande d'accès (Priority: P1)

**Independent Test**: profil avec contact, notes, journal, test, groupe et présences de deux saisons ; l'export les contient tous, et rien d'un autre jeune.

1. **Given** ce profil, **When** un porteur de `jeunes:read` l'exporte, **Then** il télécharge un JSON complet et le journal d'administration porte le geste.
2. **Given** une session sans `jeunes:read`, **Then** 401 ou 403, rien au journal.
3. **Given** un profil inconnu, **Then** 404.

## Requirements

- **FR-001** : identité, contact d'urgence, notes, journal, tests, groupes et présences de toutes les saisons.
- **FR-002** : réponse en pièce jointe, `Cache-Control: no-store`.
- **FR-003** : la politique de confidentialité indique comment demander la copie.

## Hors périmètre

- Un accès direct des parents au site.
