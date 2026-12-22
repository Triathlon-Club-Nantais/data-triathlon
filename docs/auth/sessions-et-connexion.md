# Sessions et connexion

Renvoyé depuis `backend/app/services/auth/AGENTS.md`.

Trois points que le code ne dit pas :

- **L'hygiène est une procédure, la révocation d'urgence est un outil** (#169).
  Les deux avaient été fondus, et l'argument « le dépôt n'a aucun ordonnanceur,
  une commande que personne ne lance ferait croire à une hygiène qui n'existe
  pas » ne couvrait que le premier. Il tient toujours pour lui : les sessions
  **expirées** sont purgées opportunément, à l'ouverture d'une session, pour le
  seul utilisateur concerné, et un cron y serait du théâtre. Le second n'arrive
  jamais, sauf le jour où — et la procédure supposait alors d'ouvrir `psql` sur
  Supabase à la main, sous stress, en production. `session.revoke_all` /
  `revoke_for_email` sont désormais livrés par **deux** chemins, délibérément
  redondants : `python -m app.cli revoke-sessions` (`docs/cli/comptes-et-acces.md`) et
  `POST /admin/sessions/revoke` (pouvoir `sessions:revoke`), tous deux à deux
  portées — tout, ou une adresse. Le back-office est ergonomique là où l'exploitant
  est déjà connecté ; la CLI reste praticable le jour où c'est justement du
  back-office qu'on se méfie.
  **Révoquer et retirer ne sont pas le même geste**, et c'est ce que #170
  attendait : retirer une adresse pose `is_active = False` et ferme par la
  **jointure**, sans effacer une ligne — une réinscription dans la fenêtre de TTL
  ressuscite les jetons exacts. Révoquer **supprime** les lignes et ne désactive
  personne : on coupe des jetons, les comptes restent ouverts, chacun se
  reconnecte. Fermer *une adresse* durablement se fait des deux côtés :
  `revoke-sessions --email` en CLI, « Fermer les sessions » par ligne dans
  `/admin/acces`. **Même cible des deux côtés, l'adresse** : cet écran liste des
  autorisations, pas des comptes, et `users.email` n'étant pas unique, le geste
  frappe tous ceux qui la portent. **Corollaire d'exploitation** : une adresse
  retirée quitte la liste, donc ses sessions ne sont plus fermables depuis
  l'écran — fermer d'abord, retirer ensuite, ou passer par la CLI, à qui
  l'autorisation est indifférente.
  **`sessions:revoke` n'a aucun plafond, et c'est le seul pouvoir du dépôt dans
  ce cas.** `allowed_emails:manage` vaut « fermer n'importe quel compte » mais
  bute sur `preserving_admins` ; ici rien n'est retiré, aucun code ne
  change de mains, donc ni la non-amplification, ni l'invariant du dernier
  administrateur, ni `assert_may_distribute_superuser` ne sont sur le chemin. Un
  porteur non superutilisateur qui répète le geste tient tout le monde dehors, y
  compris le dernier administrateur, et **aucune CLI ne retire rien**
  (`grant-role` n'accorde, `allow-email` n'inscrit) : reprendre la main
  passerait par la base. Le plafond réel est qu'une révocation *unique* est
  auto-réparatrice — les comptes restent actifs, chacun se reconnecte. Le reste
  suppose un porteur de confiance, ce qui est le modèle de menace du dépôt ;
  scinder le pouvoir n'y changerait rien, seule une garde de non-amplification
  sur la révocation le ferait, qu'aucun besoin exprimé ne réclame.
- **La connexion est ouverte à toute adresse certifiée (#1322).** La liste
  d'autorisation ne refuse plus personne : une adresse certifiée hors liste
  ouvre un compte **sans rôle**, que les gardes laissent dehors (403 sur toute
  ressource à pouvoir, code du site exigé s'il n'est pas adhérent). Restent
  refusés : l'adresse non certifiée (`email_unverified`) et le compte désactivé
  (`account_not_allowed`, qui ne veut plus dire que cela). La création d'un
  compte sans rôle est journalisée au niveau info, par son identifiant et sans
  l'adresse. L'adresse retenue sur le compte suit FR-016
  (`membership.retained_email`) : la première certifiée inscrite à la liste
  d'autorisation, sinon la première qui compte dans la liste d'adhérents,
  sinon la principale. Le retour de parcours mène à `/admin` pour qui
  administre (`permissions.administers`), à `/` sinon. Le plafond de débit de
  `/auth/{provider}/authorize` borne la création de comptes en masse, et un
  compte sans rôle ni statut adhérent n'ouvre rien.
  Consigner les tentatives **en base** reste écarté (#170) : ce serait la seule
  écriture pilotée par un visiteur non authentifié, sans plafond, sur de la
  donnée personnelle de tiers (`specs/20260801-145428-auth-socle-sso/data-model.md`,
  §Ce qu'aucune table n'enregistre).
- **Une rotation de `AUTH_SESSION_SECRET_KEY` ne ferme aucune session.** Le
  jeton de session est **opaque et vérifié en base**, il n'est pas signé : la clé
  ne signe que le jeton d'état, donc une rotation n'interrompt que les parcours
  de connexion en cours. Croire l'inverse ferait tenir une fuite pour colmatée.
- **Le piège multi-worktree.** Une application OAuth GitHub n'accepte **qu'une
  seule** URL de retour, port compris, et `next dev` d'un second worktree
  atterrit sur `:3001` sans le dire. L'authentification n'est donc utilisable que
  depuis l'espace de travail principal. Corollaire pour `backend/.env`, que
  `.worktreeinclude` recopie : n'y figez ni `AUTH_REDIRECT_BASE_URL` ni les
  identifiants OAuth. Le retour vise l'**interface**
  (`<origine>/api/v1/auth/github/callback`) et jamais le backend — le cookie
  d'état est posé sur l'origine de l'interface, et un retour pointant sur le port
  du backend ferait échouer **tout** parcours en `state_mismatch`.
