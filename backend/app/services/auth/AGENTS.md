# Authentification (#114)
Socle SSO : ouvrir une session par délégation à un fournisseur d'identité, sans
jamais détenir de mot de passe, **et laisser le site public strictement intact**.
Né pour le back-office, ouvert aux adhérents depuis #1322.
Spec, plan et tâches : `specs/20260801-145428-auth-socle-sso/` ; le sondage
`docs/superpowers/specs/2026-08-01-auth-librairies-sondage.md` **prime** sur eux.

## Où lire quoi

Ce fichier se charge dès qu'un fichier de `backend/app/services/auth/` est lu : il ne porte que les
invariants, pièges et interdits. Le détail vit ailleurs, lu sur renvoi. Lire la
page de la ligne concernée **avant** de toucher à ce qu'elle nomme.

| Avant de toucher à | Lire |
| --- | --- |
| Réglages `AUTH_*`, avertissement de démarrage, garde `/admin` du front | `docs/auth/configuration.md` |
| Révocation et purge des sessions, connexion ouverte, retour de parcours en multi-worktree | `docs/auth/sessions-et-connexion.md` |
| Rôles, pouvoirs, inventaire des routes publiques, `grant-role`, groupes, adhérents | `docs/auth/autorisation.md` |
| Suppression de compte, `last_seen_at`, purge des inactifs | `docs/auth/suppression-comptes.md` |
| `allowed_emails` | `docs/auth/liste-autorisation.md` |
| `groups`, `user_groups` | `docs/auth/groupes.md` |
| `member_emails`, statut adhérent | `docs/auth/membres.md` |

**Trois tables**, aucune existante modifiée. `users` (identité applicative),
`identities` (un moyen de se connecter), `user_sessions` (la preuve qu'un
navigateur agit pour un utilisateur). Trois invariants qu'on ne « corrige » pas :

- **`users.email` n'est pas unique** — une identité externe inconnue crée
  **toujours** un nouvel utilisateur, même si l'adresse est déjà en base.
  Apparier sur l'adresse rouvrirait la prise de contrôle par pré-inscription ;
- la **seule** clé de résolution est le couple `(provider, subject)` — ni
  l'adresse, ni le login du fournisseur, qui se renomme et redevient
  enregistrable par un tiers ;
- **`users` ne porte aucun rôle**, et n'en portera pas. Le rôle de #115 est
  relatif à une **organisation** — on est administrateur *d'un club*, pas
  administrateur tout court — et vivra dans une association
  `(user, organisation, role)`. Un scalaire `role` posé ici serait à défaire par
  une migration destructive au premier utilisateur ayant deux rôles dans deux
  clubs. C'est le même raisonnement qui place le futur mot de passe sur
  `identities` : ce qui est relatif à un tiers ne se met pas en colonne sur
  `users`. Un test le vérifie sur le schéma appliqué, pas seulement sur le modèle.

**Jeton opaque, empreinte en base.** Le cookie porte `secrets.token_urlsafe(32)`
(43 caractères) ; la base n'en garde que le SHA-256. Aucun sel, aucun KDF : ce
que bcrypt compense — faible entropie et dictionnaire — n'existe pas ici, et un
KDF coûterait à **chaque** requête authentifiée. C'est la **garde de longueur**
(`session.TOKEN_MIN_LENGTH`) qui rend SHA-256 nu suffisant, pas l'algorithme :
le jour où un code court entrerait dans la même colonne, elle deviendrait
cassable hors ligne. Une session est acceptée **si et seulement si** elle existe,
n'a pas expiré, et que son utilisateur est actif — la troisième condition est une
**jointure**, jamais un cache.

**Le registre vit dans `services/auth/idp/`**, et le nom est délibéré : « provider »
désigne déjà un **chronométreur** partout ailleurs (`PendingProvider`,
`--provider`, `PROVIDER_LABELS`, `GET /scrape/detect`). Employer le même mot
créerait un second sens et un second `registry.py` homonyme. Le contrat
`IdentityProvider` **n'énumère aucun mécanisme** : `authorize()` rend un
`round_trip` opaque que le flux signe sans le lire, ce qui permettra à OIDC d'y
ranger son `nonce` sans toucher au contrat, au flux, ni au fournisseur GitHub.
Chaque fournisseur déclare son `audience` (`member` ou `admin`), qui choisit son
bloc sur `/login` (#1666) : `entra` est `member`, `github` est `admin`.
Une doublure de test ne s'enregistre **jamais** au niveau module — elle
existerait en production, et `is_configured()` est un garde de configuration,
pas un garde de sécurité.

**Aucune route existante n'est protégée** — c'est le périmètre de #115 —, et la
garde `frontend/app/admin/layout.tsx` est **d'interface seulement** : elle évite
d'exposer un écran inutilisable, elle ne protège aucune donnée. Deux tests le
verrouillent : l'un parcourt l'inventaire des routes et refuse tout 401/403,
l'autre interdit une dépendance globale sur l'application et sur les routers
existants. La protection future se posera **route par route**, jamais par un
`dependencies=` global qui fermerait le site public sans qu'on le voie.

**Cette règle est spécifique au RBAC (#115), pas à toute garde transverse.**
Le mot de passe d'accès au site (#509) pose bien un `dependencies=` global,
sur l'inclusion de chaque sous-router (`app/api/v1/router.py`) — délibérément,
pour la raison inverse : fermer le site public dans son ensemble est
exactement son but, pas un accident à éviter. Les deux gardes sont
orthogonales : un **pouvoir** ne dispense pas du code du site, et
réciproquement. Une seule dispense existe, depuis #1322 : la session d'un
compte **adhérent** (`membership.is_member`, statut dérivé à chaque requête de
la liste des adresses d'adhérents) ouvre le site sans le cookie. Elle n'est
vérifiée qu'**à défaut** de cookie valide (le cookie ne coûte que la lecture de
la configuration, la session et le statut trois requêtes), y compris sans code
configuré, et la garde reste fail-closed pour tout le reste. Un cookie de site posé à la
connexion a été écarté : deux sources de vérité, et un retrait de la liste
sans effet pendant les 90 jours du cookie. Rationale complète dans le commentaire de
`app/api/v1/router.py` et dans
`docs/superpowers/specs/2026-08-20-mot-de-passe-site-design.md`.

**Toute sortie HTTP du parcours passe par `core.http.guarded_transport()`.**
`OAuth2Client` d'Authlib hérite de `httpx.Client`, donc `transport=` y descend
nativement. Le détecteur AST de `tests/test_core_http.py` a été **étendu** pour
le voir — il était aveugle aux liaisons d'`authlib.integrations.httpx_client` et
à `httpx.HTTPTransport`, soit la première sortie HTTP qui aurait échappé au
filet de #101, à l'endroit exact où circulent un `client_secret` et un code
d'autorisation. `services/auth/idp/github.py` et `entra.py` sont, avec
`core/http.py`, les seuls fichiers de son allowlist (`_FABRIQUES`), et chaque
exemption est doublée d'un test positif : nominative, jamais un motif de dossier.

**Second fournisseur : Entra External ID (#1323)**, slug `entra`, libellé
« Google ou code par e-mail », audience `member` (bloc adhérent de `/login`). OIDC par code + PKCE, `nonce` rangé dans le
`round_trip` comme le contrat l'avait prévu, sans toucher au flux ni à GitHub.
`authorize()` construit ses points de terminaison depuis le sous-domaine et le
tenant : la découverte n'est lue qu'au retour, puis gardée une heure avec le
JWKS (un `kid` inconnu déclenche **un** rafraîchissement, jamais une boucle).
L'`id_token` passe par `joserfc` (signature RS256) puis `CodeIDToken`
d'Authlib (émetteur lu dans la découverte, audience **passée explicitement**,
sans quoi elle n'est pas vérifiée, nonce, expiration) ; tout échec rend
`provider_error`, un réseau injoignable `provider_unavailable`. **Règle
`xms_edov`** : Entra n'émet pas `email_verified`, l'adresse n'est certifiée que
si `email` est présent **et** que `xms_edov` vaut exactement `true` ou que
`idp` vaut exactement `google.com` ; sinon `email_unverified`, jamais accepté
par défaut. `xms_edov` dit que le propriétaire du **domaine** est vérifié : il
vaut `false` pour une adresse gmail.com (constaté sur la preview, FR-021), d'où
la liste `VERIFYING_IDPS` des fournisseurs fédérés qui ne délivrent qu'une
adresse vérifiée. **Clé de résolution : `oid`**,
jamais `sub` : `sub` est propre à l'inscription d'application, et la recréer
rendrait orphelins tous les comptes sans recours (l'appariement par adresse est
interdit). Un `oid` absent est un `provider_error`. La découverte elle-même est
bornée au tenant : émetteur et `jwks_uri` en `https://*.ciamlogin.com` portant
l'identifiant du tenant, par suffixe d'hôte et non par égalité, l'hôte exact de
l'émetteur variant selon les tenants. Ce que le tenant réel émet reste
à constater avant production (FR-021) : infrastructure et procédure dans
`infra/entra-external-id/AGENTS.md`.

**L'ordre du retour de parcours est contractuel**, pas stylistique : validation
locale → effacement du cookie d'état → présence du `code` → réseau (FR-025). Le
limiteur de threads AnyIO est mesuré à **40** et toutes les routes du projet sont
`def` : un retour de parcours coûteux est un levier de déni de service **sur le
site public**. Un test vérifie qu'aucun octet ne part sur chacun des chemins
d'échec local. Tout échec **redirige** vers `/login?error=<code>`, où `<code>`
appartient à un ensemble **fermé** de cinq valeurs anglaises traduites par
l'interface — jamais un message du fournisseur ni une donnée d'entrée.

- **Une rotation de `AUTH_SESSION_SECRET_KEY` ne ferme aucune session.** Le
  jeton de session est **opaque et vérifié en base**, il n'est pas signé : la clé
  ne signe que le jeton d'état, donc une rotation n'interrompt que les parcours
  de connexion en cours. Croire l'inverse ferait tenir une fuite pour colmatée.

# Autorisation (#115)

Le socle ci-dessus dit *qui* agit ; celui-ci dit *ce qu'il peut faire*. Spec,
plan et tâches : `specs/20260804-214724-auth-rbac-roles/`.

**Le pouvoir est dans le code, le rôle est en base.** `core/permissions.py` tient
la **liste de référence** des treize codes (`<domaine>:<geste>`) ; `roles`,
`role_permissions` et `user_roles` tiennent la composition et l'attribution,
éditables à chaud. Les deux se confondent facilement, et l'ont été : le code
porté par un rôle *est* une donnée en base — ce qui n'existe pas, c'est une table
`permissions` listant les codes possibles. Précédent du dépôt :
`Course.event_type`, chaîne en base et nomenclature en Python. Ajouter un pouvoir
est donc un membre de plus dans `P`, **jamais une migration**.

Cinq choses à ne pas défaire :

- **L'ordre 401-avant-403 est structurel.** `require_permission` compose
  `current_user` : une requête sans session n'atteint jamais le contrôle de
  pouvoir. Ce n'est pas un `if` défensif qu'on pourrait inverser par
  inadvertance.
- **La non-amplification est bornée à l'inventaire** (FR-011), à l'octroi comme
  au retrait, et cette borne est la **condition de réversibilité**. Un code
  périmé n'est porté par personne — pas même un superutilisateur, dont les
  pouvoirs effectifs *sont* le catalogue : le comparer rendrait son rôle
  immodifiable, et `is_system` ou attribué, indélébile. Un nettoyage de code
  ordinaire suffirait à geler un rôle définitivement.
- **Comparer des codes ne suffit pas à garder le rôle superutilisateur** (#239).
  `admin` ne porte **aucun** code : la non-amplification n'avait rien à comparer
  et laissait un simple porteur de `roles:assign` distribuer l'administration
  entière — à quiconque et à lui-même. `assert_may_distribute_superuser` ferme
  l'attribution **et** le retrait : destituer un administrateur est un geste
  d'administrateur, et l'invariant du dernier ne garde que le *dernier*, pas
  l'avant-dernier. Toute nouvelle façon de faire changer un rôle de mains doit
  la rappeler — la garde des *attributs* (`assert_may_set_superuser`, FR-010) ne
  la couvre pas.
- **Un code hors catalogue n'accorde rien et ne casse rien** (FR-042). La garde
  demande « porte-t-il *ce* code ? », jamais « quels codes porte-t-il ? » : les
  lignes orphelines sont inertes par construction. L'API les range dans
  `stale_permissions` ; la purge est l'effet d'un `PATCH`, il n'existe aucune
  ressource dédiée.
- **L'invariant du dernier administrateur garde l'état, pas les chemins** — et il
  garde la **perte** du dernier, pas l'absence. `preserving_admins()`
  compare avant et après : sur une installation neuve personne n'est encore
  administrateur, et un invariant jugeant le seul état d'arrivée y refuserait
  *toute* opération, y compris sans rapport avec les superutilisateurs.
  409 et non 403 : l'appelant *est* administrateur, sa requête est bien formée,
  c'est le résultat qui est interdit.
- **Trois rôles sont semés, et ce semis ne se rejoue jamais** (FR-041) : `admin`
  (superutilisateur, aucun code), `validator` (`quality:override`), `moderator`
  (`pending_providers:read` **et** `:handle`, couplés — instruire sans pouvoir
  lire n'a pas de sens). Dès lors qu'un rôle est éditable à chaud, sa composition
  est une donnée d'exploitation : aucune migration ultérieure ne la réécrit.
  Ajouter un rôle *nouveau* par migration reste sans risque.

**`POST /admin/pending-providers` reste public**, et c'est ce qui interdit toute
garde par préfixe : le formulaire du site l'appelle en `.catch(() => {})` chez un
visiteur anonyme. Une garde de router supprimerait la fonctionnalité sans que
rien ne la nomme.

**Un point de reprise entoure l'écriture, jamais un `flush` d'après-coup.**
`role_repository.create` flushe lui-même : le `try/except IntegrityError` de
`create_role` enveloppait donc un `flush` sur une session déjà propre, et une
collision de slug sous concurrence sortait en **500** au lieu du 409 du contrat.
Corrigé en 2026-08 (revue de #197, dont le service jumeau portait le même
défaut), avec un test qui neutralise la lecture préalable pour atteindre la
contrainte. Le `SAVEPOINT` remplace aussi un `db.rollback()` qui emportait toute
la transaction en cours. Règle générale : **attraper l'`IntegrityError` là où
elle est levée**, c'est-à-dire autour de l'appel au repository.
