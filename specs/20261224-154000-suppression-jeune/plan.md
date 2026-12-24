# Implementation Plan: Supprimer une entrée du journal ou un profil jeune

**Branch**: `feat/youth-deletion` | **Date**: 2026-12-24 | **Spec**: [spec.md](spec.md)

## Summary

`profile_service.erase_profile` reprend la boucle de `retention_service` (présences, appartenances, profil ; journal et tests par la cascade ORM) et la purge l'appelle. `delete_profile` et `delete_log_entry` l'entourent d'une trace (`audit.record`, `entity_type="youth_profile"`, actions `youth_profile.delete` et `youth_profile.log_entry_delete`). Routes `DELETE /admin/profiles/{id}` et `DELETE /admin/profiles/{id}/log-entries/{entry_id}` en 204. Front : deux composants `DeleteProfile` et `DeleteLogEntry` sous `components/admin/jeunes/`, posés d'une ligne dans `ProfileDetail` ; libellés du journal.

## Technical Context

Python 3.13, FastAPI ; Next.js 16 · aucune dépendance · aucune migration · pytest, vitest

## Constitution Check

| # | Principe | Statut | Justification |
|---|----------|--------|---------------|
| I | Langue | ✅ | Code en anglais, interface en français. |
| II | Couches | ✅ | Requêtes en repository, règle en service. |
| III | TDD | ✅ | Tests d'abord. |
| IV | Contrats | ✅ | Deux routes nouvelles, aucune modifiée. |
| V | Neutralité | N/A | |
| VI | Simplicité | ✅ | Réutilise la purge, `audit.record`, `useDangerConfirm`. |
