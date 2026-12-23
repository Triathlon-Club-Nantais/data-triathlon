# Ouvrir la connexion en local

Pour se connecter et ouvrir le back-office sur un poste de développement. Les
réglages sont détaillés dans [Configuration de l'authentification](configuration.md).

**Depuis le dépôt principal seulement, pas depuis un worktree** : une application
OAuth GitHub n'accepte qu'une URL de retour, port compris, et un second frontend
ne tourne pas sur `:3000`. Ne figez ni `AUTH_REDIRECT_BASE_URL` ni les
identifiants OAuth dans un `backend/.env` destiné aux worktrees, qui le recopient.

## 1. Créer une application OAuth GitHub

Sur <https://github.com/settings/developers>, **New OAuth App** :

| Champ | Valeur |
| --- | --- |
| Application name | `data-triathlon (local)` |
| Homepage URL | `http://127.0.0.1:3000` |
| Authorization callback URL | `http://127.0.0.1:3000/api/v1/auth/github/callback` |

Le retour vise l'**interface**, jamais le port du backend : sinon le cookie d'état
n'est pas renvoyé et la connexion échoue en `state_mismatch`. Notez le
**Client ID**, puis générez un **Client secret**.

## 2. Renseigner `backend/.env`

Le nom est exactement `backend/.env` (`.env.local` n'est pas lu par le backend).
Partez de `backend/.env.example` :

```env
AUTH_SESSION_SECRET_KEY=<au moins 32 caractères>
AUTH_GITHUB_CLIENT_ID=<Client ID>
AUTH_GITHUB_CLIENT_SECRET=<Client secret>
AUTH_REDIRECT_BASE_URL=http://127.0.0.1:3000
AUTH_COOKIE_SECURE=false
```

Pour générer la clé, depuis `backend/` :

```bash
uv run python -c "import secrets; print(secrets.token_urlsafe(64))"
```

## 3. Démarrer

```bash
cd backend
uv sync
uv run alembic upgrade head
uv run python scripts/dev_server.py
```

Dans un second terminal :

```bash
cd frontend
npm install
npm run dev
```

Le frontend doit écouter sur le port **3000**. Redémarrez le backend après toute
modification de `backend/.env`.

## 4. Autoriser son adresse, se connecter, devenir administrateur

Depuis `backend/`, avec l'adresse vérifiée de votre compte GitHub :

```bash
uv run python -m app.cli allow-email --email <adresse>
```

La liste ne conditionne plus la connexion (voir
[Liste d'autorisation](liste-autorisation.md)), mais elle départage l'adresse
retenue quand GitHub en certifie plusieurs.

Ouvrez ensuite `http://127.0.0.1:3000/login` et connectez-vous avec GitHub : c'est
cette connexion qui crée l'utilisateur. Puis donnez-lui le rôle administrateur :

```bash
uv run python -m app.cli grant-role --email <adresse> --role admin
```

Les pages publiques restent fermées par le code d'accès au site, sauf pour un
compte adhérent. Pour le poser : `uv run python -m app.cli set-site-code`.
