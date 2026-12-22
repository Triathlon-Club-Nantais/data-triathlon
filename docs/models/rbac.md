# RBAC : les tables

Renvoyé depuis `backend/app/models/AGENTS.md`.

## RBAC (#115) — quatre tables, deux colonnes

- **Organisation** — le club. Une ligne (`tcn`). Elle existe pour rendre
  `user_roles.organisation_id` **non nul**, ce qui supprime le piège des deux
  index d'unicité qu'imposerait une colonne nullable. Ne portera jamais de donnée
  sportive : `Course` est unique par `(name, event_date, event_type, is_relay)`,
  deux clubs important la même épreuve obtiennent la **même** ligne.
- **Role** — `UNIQUE(organisation_id, slug)` **et** un `Index` partiel unique sur
  `slug` `WHERE organisation_id IS NULL`. Les deux, parce que SQLite comme
  PostgreSQL tiennent deux `NULL` pour distincts : la contrainte seule laisse
  passer deux rôles globaux `admin`. L'index porte `sqlite_where=` **et**
  `postgresql_where=` — n'en donner qu'un produit un index *complet* sur l'autre
  moteur, ce qui interdirait silencieusement un même slug dans deux
  organisations. Et il vit dans `__table_args__`, pas seulement dans la
  migration : `conftest.py` construit le schéma par `create_all`.
- **RolePermission** — `permission_code` est une **chaîne sans clé étrangère**,
  sur le patron de `Course.event_type`. La liste de référence des codes vit dans
  `core/permissions.py` ; une table `permissions` serait un second inventaire, et
  son sync effacerait des attributions en production le jour où un module ne
  serait pas importé au démarrage.
- **UserRole** — `UNIQUE(user_id, role_id, organisation_id)` : c'est **elle** qui
  rend l'attribution idempotente sous concurrence, pas une lecture préalable, que
  deux exploitants simultanés franchiraient tous deux. `role_id` et non `role`,
  d'où un renommage gratuit. Pas d'`ondelete`, cascade ORM depuis `User.roles` —
  même raison qu'en #114.
- **`users` ne porte toujours aucune colonne de rôle**, et un test le vérifie sur
  le schéma appliqué.
