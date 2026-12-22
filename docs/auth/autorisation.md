# Autorisation : compléments

Renvoyé depuis `backend/app/services/auth/AGENTS.md`.

**`roles.is_superuser` referme la seule objection sérieuse** à ce partage : « une
fonctionnalité livrée mardi n'est administrable que si quelqu'un pense à cocher
son pouvoir ». Un rôle superutilisateur franchit tout pouvoir, présent **et à
venir** — le semis ne lui colle donc aucun code, lui donner ceux du jour le
figerait au jour d'aujourd'hui.

**Ce que le filet ne prouve plus.** `tests/test_auth/test_public_routes_still_open.py`
a changé de nature : il exige que toute ressource sous `/api/v1/admin/` soit
gardée ou **déclarée publique nommément**, et que les fermetures hors préfixe
(`POST`/`DELETE /participations`) le soient aussi. Il établit qu'une ressource
exige *un* pouvoir — jamais *qui* le porte : la composition est une donnée
d'exploitation, et c'est le prix assumé de l'édition sans redéploiement.

**`grant-role` contourne délibérément deux règles** : la non-amplification (sans
session, il n'y a pas d'acteur dont comparer les pouvoirs — l'accès au serveur
*est* le privilège) et l'invariant du dernier administrateur (elle ne fait
qu'accorder). Voir `docs/cli/comptes-et-acces.md`.

# Liste d'autorisation en base (#170) et groupes d'appartenance (#197)

Deux epics indépendantes, chacune sa propre table (`allowed_emails` ;
`groups`/`user_groups`), toutes deux hors de la décision d'accès de #115 —
détail, invariants et pièges mesurés dans `docs/auth/liste-autorisation.md` et
`docs/auth/groupes.md`.

La liste des **adresses d'adhérents** (#1334, `member_emails`) est une troisième
table, distincte d'`allowed_emails` : elle dit qui est adhérent, jamais qui
entre au back-office. Le statut adhérent qui en dérive (#1322,
`services/membership.py`) dispense du code du site et n'accorde aucun pouvoir.
Règles d'import, saison qui compte, statut et purge : `docs/auth/membres.md`.
