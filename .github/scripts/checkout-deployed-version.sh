#!/usr/bin/env bash
# Place l'arbre sur la version déployée avant un batch de production (#1929).
# Aucun repli sur `main` : toute incertitude fait échouer le job.
#
# Entrées (environnement) :
#   VERSION_URL    `/api/v1/version` de la production
#   RUNNER_TEMP    reçoit `cli-commands`, les commandes que le workflow de `main` appelle
#   ATTEMPTS       essais (défaut : 8), le backend pouvant être endormi
#   DELAY_SECONDS  pause entre deux essais (défaut : 15)
set -euo pipefail

: "${VERSION_URL:?}" "${RUNNER_TEMP:?}"
attempts="${ATTEMPTS:-8}"

# Lu avant la bascule : ensuite, le fichier présent est celui de l'ancien tag.
grep -oE -- '-m app\.cli [a-z][a-z-]*' .github/workflows/batch.yml \
  | awk '{print $3}' | sort -u > "$RUNNER_TEMP/cli-commands"

version=""
for ((attempt = 1; attempt <= attempts; attempt++)); do
  version=$(curl -sS --fail-with-body --connect-timeout 10 --max-time 90 "$VERSION_URL" \
    | jq -r '.version // empty') && [ -n "$version" ] && break
  version=""
  echo "Version déployée illisible (essai $attempt/$attempts)."
  if [ "$attempt" -lt "$attempts" ]; then sleep "${DELAY_SECONDS:-15}"; fi
done
[ -n "$version" ] || { echo "::error::Version déployée illisible sur $VERSION_URL : batch annulé."; exit 1; }

# Valeur venue du réseau : `%q` l'empêche d'émettre une commande de workflow.
[[ "$version" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] \
  || { printf '::error::Version déployée inattendue (%q) : batch annulé.\n' "${version:0:40}"; exit 1; }
git rev-parse -q --verify "refs/tags/$version^{commit}" >/dev/null \
  || { echo "::error::Tag $version introuvable dans le dépôt : batch annulé."; exit 1; }
git merge-base --is-ancestor "refs/tags/$version" origin/main \
  || { echo "::error::Le tag $version n'est pas sur main : batch annulé."; exit 1; }

echo "Batch exécuté avec la version déployée : $version"
git checkout --quiet --detach "refs/tags/$version"
