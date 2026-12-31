# Competitor (IRONMAN / 70.3)

**Competitor** (#54) est le moteur réel derrière `ironman.com` — d'où le nom du
provider — commun à toutes les épreuves IRONMAN / 70.3. La page « Results »
encastre une iframe `labs-v2.competitor.com` (Next.js, `__NEXT_DATA__`) : deux
sauts, page → uuid → JSON. Trois particularités structurantes :

- **une URL désigne une série, pas une édition** (21 éditions pour IRONMAN
  France) et le site n'expose aucune URL par année. On importe la dernière
  édition publiée — sauf si l'uuid de l'URL est lui-même celui d'une édition,
  auquel cas c'est celle-là. Cela donne un rattrapage par année que le site
  n'offre pas ;
- **`latestResults` de la page est amputé de l'Open Division** (62 athlètes sur
  1810 à IRONMAN France 2025) : on ne le réutilise jamais, le classement est
  redemandé au proxy `labs-v2.competitor.com/api/results-proxy?url=…` sans
  filtre de catégorie. `api.competitor.com` n'est **pas** joignable en direct
  (401, clé APIM) et le proxy n'accepte que `/web/results` ;
- **le lien de page suivante arrive déjà encodé** (mesuré le 23/12/2026, #1878) :
  son filtre se décode avant d'être réencodé pour le proxy, sinon 403 ; son
  `$skiptoken` se transmet tel quel, sinon 400 « Malformed XML ». La
  source pagine alors par 500, contre 2000 en juillet ;
- **403 dès la première page sur le runner GitHub du 21/12/2026** (#1878), alors
  que les passes des 07/12 et 14/12 y réussissaient et qu'elle répondait hors CI
  le 23/12. Même refus depuis la preview le 23/12 et sur le runner le 28/12.
  Cause non établie, et le refus ne se contourne pas : le test réel est sorti de
  la veille hebdomadaire, à lancer à la main
  (`uv run pytest -m integration -k competitor -n 0`) ;
- **la source ne publie aucun club** : une participation Competitor sort avec
  `club = ""` et n'est donc jamais marquée TCN. Limite assumée, pas un bug.

Pièges à ne pas réintroduire : `wtc_swimtime_formatted` (secondes) n'est pas
`wtc_swimtimeformatted` (durée) ; `wtc_ContactId.gendercode` est faux (77 lignes
sur 1585 mesurées) — le genre se lit sur la catégorie d'âge ; `athlete`/`bib`
sont fabriqués côté navigateur et absents des réponses du proxy.
Un nom vide ou masqué (« Anonymous », 70 dossards distincts sur la course 305)
reçoit avec son dossard l'identité « Anonyme <édition>-<dossard> » (#897).
Sondage (source de vérité, 7 épreuves) :
`docs/superpowers/specs/2026-07-26-competitor-ironman-sondage.md`.
Design : `docs/superpowers/specs/2026-07-26-competitor-ironman-design.md`.
