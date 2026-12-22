# Comptes et accès : les commandes

Renvoyé depuis `backend/app/cli/AGENTS.md`.

## `grant-role` — l'amorçage hors ligne (#115)

```bash
uv run python -m app.cli grant-role --email <adresse> --role admin [--organisation <slug>]
```

Sur une installation neuve, personne ne porte de rôle et les ressources qui les
distribuent en exigent un. C'est la sortie de boucle, et le seul rattrapage si
l'installation se retrouve sans administrateur par un chemin que l'application ne
contrôle pas.

Pas de `--json` : ce n'est pas un batch, il n'y a pas de bilan à piper. Rapport
sur **stdout**, journaux sur stderr, comme le reste. Codes de sortie : `0` pour
l'attribution **et** pour « rien à faire » (relancer par acquit de conscience ne
doit pas ressembler à un échec), `2` pour toute erreur d'usage — adresse
inconnue, adresse **ambiguë**, slug de rôle inconnu, rôle propre à une autre
organisation.

**Elle ne crée ni utilisateur ni rôle.** Un utilisateur naît d'une connexion
réussie et autorisée ; composer un rôle est un geste d'administration qui passe
par l'API. L'adresse ambiguë n'est pas un cas d'école : `users.email` n'est pas
unique, délibérément (#114), et trancher au hasard rouvrirait ce que ce choix
ferme — la commande rend donc la liste des candidats et refuse d'agir.

**Deux contournements délibérés, à ne pas prendre pour des oublis** : elle
n'applique pas la non-amplification (sans session, il n'y a pas d'acteur dont
comparer les pouvoirs — l'accès au serveur *est* le privilège) et n'est pas
soumise à l'invariant du dernier administrateur (elle ne fait qu'accorder, donc
elle ne peut pas verrouiller).

## `allow-email` — autoriser une adresse (#170)

```bash
uv run python -m app.cli allow-email --email <adresse>
```

La liste des adresses autorisées à ouvrir une session vit en base et s'édite
depuis `/admin/acces`. Cette commande est la **voie d'amorçage**, jumelle de
`grant-role` : sur une base neuve la liste est vide, donc personne ne peut se
connecter, donc personne ne peut ouvrir l'écran qui inscrirait la première
adresse.

Idempotente. Codes de sortie : `0` (inscrite **ou** déjà présente), `2` sur une
adresse mal formée — rien n'est alors écrit. Pas de `--json` : ce n'est pas un
batch. La validation passe par le **même service** que la ressource HTTP
(`services/auth/allowed_emails.validate_email`), deux notions de « adresse
valide » divergeant au premier ajustement. Et par le service, **pas** par le DTO
`AllowedEmailCreate`, qui reste en `str` délibérément : une contrainte Pydantic
sur le champ ferait rendre à FastAPI son 422 par défaut, dont le `detail` est une
liste d'objets et le message anglais — soit FR-010 et la forme
`{"detail": "<chaîne>"}` rompues d'un coup.

Elle mentionne les comptes qu'elle **rouvre** (« 2 compte(s) réactivé(s) ») :
retirer une adresse désactive les comptes qui la portent, et la réinscrire les
réactive. Sans ce compte rendu, « rien à faire » ne se distinguerait pas de
« j'ai rouvert deux accès ».

**Elle ne retire pas**, et ce n'est pas un oubli : le retrait vit dans l'écran,
où il est gardé par l'invariant du dernier administrateur. Une commande de
retrait sans cet invariant serait un verrou à distribuer, et l'erreur qu'elle
rendrait possible — se fermer soi-même l'accès — n'a pas de rattrapage plus
simple que celui qu'elle prétendrait offrir.

**Elle ne crée pas d'utilisateur.** L'amorçage complet tient en trois gestes :
`allow-email`, une **connexion** par le navigateur (c'est elle qui crée le
compte), puis `grant-role --role admin`.

## `set-site-code` — le code d'accès sans session (#929)

```bash
uv run python -m app.cli set-site-code --code <code>   # 12 à 200 caractères, sinon code 2
uv run python -m app.cli set-site-code                 # génère un code, l'affiche une seule fois
```

Même service que l'écran `/admin/acces` (`site_access.replace_password`) : le
secret de session tourne, donc les sessions ouvertes sont fermées. La ligne
`site_access_config` n'a alors pas d'auteur (`updated_by_user_id` NULL), et
l'écran affiche le code comme posé, sans « par … ». Sert à consulter le seed
démo sans application OAuth.

## `revoke-sessions` — la révocation d'urgence (#169)

```bash
uv run python -m app.cli revoke-sessions --all [--yes]
uv run python -m app.cli revoke-sessions --email <adresse>
```

**Deux besoins avaient été fondus, et c'est ce que cette commande sépare.**
Purger les sessions *expirées* reste opportuniste (`session.open_for`), et un
ordonnanceur y serait du théâtre — le dépôt n'en a aucun. Révoquer *en urgence*
n'arrive jamais, sauf le jour où : la procédure d'avant supposait d'ouvrir `psql`
sur Supabase à la main, sous stress, en production.

Deux cibles **exclusives** l'une de l'autre — deux modes, pas des filtres à
composer, même parti pris que `rescrape-db` —, et **aucune n'est le défaut** : un
`revoke-sessions` nu qui déconnecterait tout le club serait le pire des défauts
imaginables (code 2). `--yes` ne garde que `--all` : fermer les sessions d'une
personne se répare par une reconnexion, celles de tout le club non, et c'est le
seul des deux gestes qui déconnecte aussi celui qui le lance. Un refus interactif
sort en **0** avec « Annulé. » — annuler n'est pas une panne, précédent
`reset_db.py`. Sans terminal (cron, CI, `< /dev/null`), `--all` sans `--yes`
sort en **1** sur l'`Abort` de Click : rien n'est écrit, et un batch qui ne
confirme pas doit s'entendre dire qu'il n'a rien fait.

Pas de `--json` : ce n'est pas un batch. Le bilan compte **deux unités**, et
chaque nom le dit : « N session(s) fermée(s) sur M compte(s) ». Les deux ne
comptent que le **vivant** — session non expirée, compte actif, soit le filtre
exact de `session.resolve` —, alors que la suppression, elle, emporte aussi les
lignes mortes. L'écart est délibéré : les effacer est de l'hygiène gratuite, les
annoncer serait un mensonge. Faute d'ordonnanceur, une base réelle est pleine de
lignes expirées, et « 5 sessions fermées » quand une seule était vivante
empêcherait de répondre à la seule question qu'on se pose en incident.

**Une adresse qu'aucun compte ne porte est une erreur d'usage** (code 2), et une
adresse mal formée aussi — par `allowed_emails.validate_email`, le **même**
service que l'écran et qu'`allow-email`. « 0 session fermée » reste un compte
rendu juste pour `--all` et pour une adresse connue sans session ouverte ; sur
une faute de frappe, il confondrait « rien à fermer » et « vous avez mal tapé »,
au moment exact où l'exploitant a besoin de croire ce qu'il lit. Même refus que
`grant-role`, sur la même liste rendue par `find_by_email`.

**Sur `--email`, elle prend tous les comptes portant l'adresse.** `users.email`
n'est pas unique (#114, FR-003) : là où `grant-role` refuse de trancher entre les
candidats et rend la liste, la révocation les prend tous — sous incident, en
épargner un serait l'erreur coûteuse.

**Elle ne désactive aucun compte**, et c'est ce qui la distingue du retrait d'une
adresse autorisée (#170). Le retrait ferme par la **jointure** (`is_active =
False`) et laisse les lignes de `user_sessions` : une réinscription dans la
fenêtre de TTL ressuscite les jetons exacts, appareil oublié compris. La
révocation **supprime** les lignes et laisse les comptes ouverts — on coupe des
jetons, on ne met personne dehors, et les intéressés se reconnectent.

**Elle a un jumeau dans le back-office** (pouvoir `sessions:revoke`), et la
redondance est le but : le back-office est ergonomique là où l'exploitant est
déjà connecté, la CLI reste praticable le jour où c'est justement du back-office
qu'on se méfie. Le jumeau porte les **deux** portées, et les deux vivent dans
`/admin/acces` : « Fermer les sessions » par ligne pour une adresse, une carte
en bas de page pour tout le club. Même cible que la CLI — l'écran liste des
**adresses**, pas des comptes, et frappe donc tous ceux qui la portent. Un
second écran pour un unique bouton aurait coûté une entrée de navigation de
plus.

**Ordre d'exploitation à connaître** : une adresse retirée disparaît de la
liste, donc ses sessions ne sont plus fermables depuis l'écran. Fermer d'abord,
retirer ensuite — ou passer par la CLI, qui n'a pas besoin que l'adresse soit
encore autorisée.
