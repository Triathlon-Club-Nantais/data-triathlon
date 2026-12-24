# Implementation Plan: Exporter un profil jeune

**Branch**: `feat/youth-export` | **Date**: 2026-12-24 | **Spec**: [spec.md](spec.md)

## Summary

`GET /admin/profiles/{id}/export` (`jeunes:read`) rend un schéma `ProfileExport` construit par `profile_service.export_profile`, qui écrit `youth_profile.export` au journal. Une requête nouvelle : les présences du profil avec leur séance, toutes saisons. Front : composant `ExportProfile` (lien de téléchargement, comme « Télécharger mes données ») posé sur la fiche. De `account_export` sont reprises la forme (schéma Pydantic, pièce jointe) et la règle : aucune donnée d'une autre personne.

## Technical Context

Python 3.13, FastAPI ; Next.js 16 · aucune dépendance · aucune migration · pytest, vitest

## Constitution Check

| # | Principe | Statut | Justification |
|---|----------|--------|---------------|
| I | Langue | ✅ | |
| II | Couches | ✅ | Requête en repository, assemblage en service. |
| III | TDD | ✅ | Tests d'abord. |
| IV | Contrats | ✅ | Route nouvelle. |
| V | Neutralité | N/A | |
| VI | Simplicité | ✅ | Un lien, une route, pas de format autre que JSON. |
