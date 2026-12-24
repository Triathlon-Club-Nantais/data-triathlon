#!/usr/bin/env bash
# Contrôle le site publié après un déploiement (#1951).
#
# Un statut 200 ne prouve rien : une page restreinte sans session rend le
# formulaire du code, et une page streamée en échec part aussi en 200. Chaque
# page doit donc porter un texte que ni l'un ni l'autre n'a. Les journaux d'un
# dépôt public sont publics : ni contenu de page, ni chemin (il porte un
# identifiant), ni code d'accès.
#
# Entrées (environnement) :
#   SITE_URL          URL publique du site ; vide, rien n'est contrôlé
#   SITE_ACCESS_CODE  code d'accès du site ; vide, seules les pages publiques le sont
#   WAIT_SECONDS      durée des reprises, pour tout le script (défaut : 240)
#   POLL_SECONDS      intervalle entre deux essais (défaut : 10)
set -euo pipefail

if [ -z "${SITE_URL:-}" ]; then
  echo "::warning::Site publié non contrôlé : secret AUTH_REDIRECT_BASE_URL absent de cet environment."
  exit 0
fi

base=${SITE_URL%/}
wait_seconds="${WAIT_SECONDS:-240}"
poll_seconds="${POLL_SECONDS:-10}"
# Hors de l'environnement des sous-processus : le code ne part que par stdin.
code=${SITE_ACCESS_CODE:-}
unset SITE_ACCESS_CODE

gate="Accès réservé aux adhérents"
jar=$(mktemp)
body=$(mktemp)
trap 'rm -f "$jar" "$body"' EXIT
deadline=$(( SECONDS + wait_seconds ))

fetch() { # chemin [options curl] : remplit $status et $body
  : >"$body"
  status=$(curl -s -o "$body" -w '%{http_code}' --connect-timeout 10 --max-time 30 \
    -b "$jar" -c "$jar" "${@:2}" "$base$1") || status=000 # réponse coupée : curl rend quand même 200
}

fail() { # contrôle, motif
  echo "::error::Contrôle du site publié : $1, $2 (HTTP $status)."
  exit 1
}

retry_or_fail() { # contrôle, motif
  [ "$SECONDS" -lt "$deadline" ] || fail "$1" "$2"
  sleep "$poll_seconds"
}

check_page() { # libellé, chemin, texte attendu
  local html reason
  while :; do
    fetch "$2"
    # Sans les `<script>` : les données React peuvent porter le texte d'une page non rendue.
    html=$(perl -0pe 's/<script\b.*?<\/script>//gs' "$body")
    if [ "$status" != 200 ]; then
      reason="statut inattendu"
    elif [[ $3 != "$gate" && $html == *"$gate"* ]]; then
      reason="formulaire du code au lieu de la page"
    elif [[ $html != *"$3"* ]]; then
      reason="texte attendu absent"
    else
      echo "ok : $1"
      return
    fi
    retry_or_fail "$1" "$reason"
  done
}

find_id() { # libellé, chemin d'API, filtre jq : remplit $id
  while :; do
    fetch "$2"
    if [ "$status" = 200 ] && id=$(jq -er "$3 | numbers" "$body" 2>/dev/null); then
      return
    fi
    retry_or_fail "$1" "aucun identifiant rendu par l'API"
  done
}

check_page "connexion (/login)" /login "Espace adhérent"

if [ -z "$code" ]; then
  check_page "formulaire du code sur l'accueil" / "$gate"
  echo "::warning::Secret SITE_ACCESS_CODE absent de cet environment : seules les pages publiques sont contrôlées."
  exit 0
fi

while :; do
  fetch /api/v1/site-access/session -H 'Content-Type: application/json' --data-binary @- \
    < <(printf %s "$code" | jq -Rs '{password: .}')
  case "$status" in
    204) break ;;
    # Réessayer n'y changerait rien, et la route est plafonnée par adresse.
    401 | 403 | 422 | 429) fail "ouverture de session" "refusée" ;;
  esac
  retry_or_fail "ouverture de session" "en échec"
done

check_page "accueil" / "Dernières épreuves"
check_page "résultats (/resultats)" /resultats "Toutes les épreuves"
find_id "recherche d'une épreuve" "/api/v1/courses/events?page_size=1" '.items[0].id'
check_page "fiche épreuve" "/courses/$id" "Résultats complets"
find_id "recherche d'un athlète" "/api/v1/athletes?page_size=1" '.[0].id'
check_page "fiche athlète" "/athletes/$id" "Toutes les épreuves"
