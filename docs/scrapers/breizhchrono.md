# Breizh Chrono (`resultats.` et `live.`)

Breizh Chrono tourne sur le **même back-office que Klikego** : moteur de liste
partagé (`klikego_platform.build_heat_results` — data block `base64` + XOR de 14
champs, paginé par 50, DNF/DNS/DSQ compris) et page détail identique octet pour
octet, d'où `klikego.apply_detail` — à factoriser dans `klikego.py`, jamais à
dupliquer. Une `Course` = **un heat**, nommée `« <Épreuve> - <Heat> »`
(`course_name`) : sans ce suffixe, les six swimruns de Dinard 2025, tous classés
`swimrun`, ne formaient qu'une seule course (#308).

## Une ligne = 14 champs, et rien d'autre ne passe (#2024)

L'ordre est celui que le JavaScript de `course-result.jsp` déstructure
(`const [...] = ligne.split('|')`), relevé le 23/12/2026 et confronté aux données
des deux domaines :

| idx | champ | idx | champ |
| --- | --- | --- | --- |
| 0 | `dossard` | 7 | `classementSexe` (rang par sexe) |
| 1 | `diploma` | 8 | `club` (club ou ville) |
| 2 | `classement` (rang, `DNF`, `DNS`, `DSQ`) | 9 | `inter` |
| 3 | `classementCat` | 10 | `officiel` |
| 4 | `nom` | 11 | `reel` |
| 5 | `cat` | 12 | `endurance` |
| 6 | `sexe` | 13 | `photo` |

`inter` n'est rempli que sur une requête `inter=<checkpoint>`, qui laisse alors
vides `classementSexe`, `officiel` et `reel`. `endurance` et `photo` étaient
vides sur tous les heats sondés. `classementSexe` l'est sur les épreuves
anciennes (Trégastel `1295405190290-19`), qui sont elles aussi servies à 14
champs : l'ancien format à 12 champs n'est plus lu.

Le rang par sexe a été **inséré** au milieu de la ligne, ce qui a fait importer
des rangs comme clubs, sans erreur. `decode_data_block` lève désormais
`ScraperError` dès qu'une ligne n'a pas 14 champs : la manche échoue (fan-out :
`trace.failures`, import partiel) au lieu d'écrire des colonnes décalées. Seule
exception (#2231) : une ligne à 15 champs dont l'index 5 finit par « . » est
recollée en un nom d'équipe, si le même bloc contient au moins une ligne à 14
champs. Voir [`klikego.md`](klikego.md).

Les épreuves importées pendant la fenêtre restent fausses, et un rescrape forcé
ne suffit pas : quand la source ne publie pas de club, le vide n'écrase pas
l'ancienne valeur (`import_fields.merge_fields`), et le nombre reste sur la
participation et sur la fiche athlète. Vider d'abord ces clubs numériques puis
rescraper de force, ou supprimer l'épreuve puis la réimporter.

## Deux façades, un même moteur

Le provider matche le host `breizhchrono.com` (host exact ou vrai sous-domaine)
et route sur le sous-domaine :

- `resultats.breizhchrono.com/resultats-courses/{slug}-{event-id}/{heat}` — la
  forme nominale ; **sans** `{heat}`, tous les heats de l'épreuve sont importés ;
- `resultats.breizhchrono.com/bc/resultats/coureur.jsp?ref=&heat=&dossard=` — le
  `dossard` est **ignoré** (l'import reste le heat entier). L'URL ne porte pas
  le slug : il est lu, avec le libellé du heat, dans la nav inter-heats de la
  page du heat, que le site sert même sous un slug vide
  (`/resultats-courses/-{event-id}/{heat}`, mesuré à Dinard 2026). La
  `source_url` est donc la canonique, et le nom porte le heat comme au fan-out
  (#1140). Une URL nominale qui fixe un heat garde son nom d'avant, sans libellé,
  pour que ses épreuves déjà en base restent retrouvées par leur nom. C'est aussi
  l'adresse que le fan-out donne à ses épreuves « Événement - Heat » : le scraper
  propose donc le nom qualifié à côté du nom nu (`ScrapedResult.heat_qualified`),
  et `published_identity.name_heats` le retient quand la base connaît l'épreuve de
  cette adresse sous ce nom, correction d'un admin comprise (#2055). Sans cela son
  re-scrape et la bascule de source étaient refusés. Si la page ne lie pas ce heat, repli sur le
  slug vide, sans libellé. Une épreuve importée avant #1140 garde en source
  active la forme à slug vide : au rescrape suivant, la forme canonique prend la
  main et l'ancienne passe passive (`course_reconciliation.supersedes_active_source`),
  seule exception à « la première scrapée garde la main ». Le site
  publie la même fiche sous `live.breizhchrono.com/bc/resultats/coureur.jsp` :
  elle suit ce moteur classique, pas le moteur live, qui ne lit que `?reference=`
  (#1089) ;
- `live.breizhchrono.com/external/live5/{index,classements}.jsp?reference=` — et
  `&heat=` optionnel — vers `scrape_live_event_all`. La `reference` **est** la
  clé `ref` du data block ; sans elle, refus avant tout appel réseau. Le host
  live est comparé à l'**égalité**, jamais en sous-chaîne : un `in` routait aussi
  `live.breizhchrono.com.attaquant.tld` vers ce moteur (#432).

Les deux façades produisent des `Course` distinctes — noms et dates divergents,
jusqu'à 2 jours — que `services/course_reconciliation` rapproche par identifiant
de plateforme + slug de heat : **le** cas d'usage réel de la règle R (#289).

La racine `/resultats-courses/{slug}-{id}` ne porte jamais la liste des heats :
elle répond **302** vers l'un d'eux (mesuré à Mesquer 2026). Le 302 est lu
explicitement puis sa cible re-GETée — cette page embarque la même nav
inter-heats. Une racine en erreur (5xx rejoués par `get_page`) ou injoignable
fait **échouer** l'import, `classements.jsp` côté live comprise (#1920) : le repli
sur un heat vide importait un seul heat, sans libellé, présenté comme un succès.
Ce repli ne sert plus qu'à une racine 200 sans heat, l'événement inconnu.

`BreizhChronoProvider` est un `FanoutProvider` (issue #707), comme Klikego :
une URL **sans** heat déclenche `scrape_event_fanout`/`scrape_live_event_fanout`
(`cache_probe` par heat, `on_heat_start` pour la progression SSE, `FanoutTrace`
pour les 5 compteurs FR-008). Une URL qui fixe déjà un heat (`/…/{heat}`, ou
`?heat=` côté live/`coureur.jsp`) retombe sur le contrat historique
`scrape_event_all`/`scrape_live_event_all` — une seule sous-unité, pas de
fan-out à instrumenter — avec une trace synthétique 1-heat, même patron que
l'échappatoire `single_heat` des autres providers fan-out.

`_fetch_all_heats` exclut aussi les heats non-sportifs par préfixe de slug
(`_is_non_sport_heat` / `_NON_SPORT_HEAT_PREFIXES`) : sur les épreuves
éco-labellisées, Breizh Chrono publie un heat `classement-durable---…` qui
re-classe le MÊME peloton par empreinte carbone plutôt que par temps — pas un
heat sportif distinct. Non filtré, il s'importait comme une épreuve `triathlon`
à part entière avec des « finishers » fantômes, doublant les athlètes de la
vraie épreuve (#703, Trégastel 2026 — 352 finishers fantômes, épreuve id 840).
Sont exclus par le même mécanisme : `classement-general`, `challenge-*`,
`general-*`.

## Les splits fins ne couvrent que le club

Deux étages. Les splits **inter** (checkpoints du `<select name="inter">`) sont
collectés pour **tous** les participants. Les splits **fins**
(`resultat-participant.jsp`) ne sont demandés que pour les athlètes du TCN, via
`core.club.is_tcn` — jamais une liste locale (#76) : « RACING CLUB NANTAIS »
n'est pas le nôtre et ne déclenche aucune requête. Ils **priment** sur les inter,
donc les cinq slots sont remis à zéro avant `_parse_detail`, sans quoi un inter
grossier survivrait à un split fin absent du même segment. Une page détail sans
aucun split laisse les inter en place : `klikego.apply_detail` est partagée par
les deux fournisseurs (#1919). Le heat de chaque
requête est lu dans `raw_data["heat_slug"]`, indispensable dès que les résultats
couvrent plusieurs heats. D'où `breizhchrono` dans
`UNRELIABLE_SPLIT_PROVIDERS` : ses courses sont exclues des statistiques par
segment, un classement bâti sur les seuls membres du club se présenterait comme
complet.

## `reel` prime, `officiel` n'est qu'un repli (#1211)

Le classement publié (`clt`) suit `reel`, le temps puce : sur Frenchman L 2025
(départ par vagues, sondé le 06/10/2026), 0 inversion de l'ordre des rangs
contre `reel` sur 2 127 lignes, 1 030 contre `officiel`, qui compte depuis le
premier départ et s'en écarte jusqu'à 40 min. Même mesure côté Klikego, qui
partage `parse_data_row` : Frenchman 2026, 0 inversion contre `reel` sur chacun
des 15 heats (jusqu'à 1 103 contre `officiel` sur le L) ; Vierzon 2026, départ
groupé, les deux temps identiques sur tous les heats. `parse_data_row` retient donc
`reel.strip() or officiel.strip()`, et garde les deux dans `raw_data`
(`officiel`, `reel`) pour le contrôle. Le paragraphe suivant (#757) décrit
l'état d'avant, où `officiel` primait.

## `officiel` peut être vide : replier sur `reel` (#757)

Le data block partagé (`klikego_platform.parse_data_row`) porte deux champs de
temps d'arrivée : `officiel` (temps canon, décalé par la vague de départ) et
`reel` (chrono net). Le champ nominal est `officiel`, mais certaines épreuves
le publient **vide** et ne renseignent que `reel` — constaté en direct sur
Dinard 2024 (heat `triathlon-distance-olympique`, réf. `…-673`) et Audencia
2024 (heat `triathlon-m`, réf. `…-572`), alors que les mêmes heats côté 2025
(réf. `…-688`, `…-688`) publient `officiel` normalement. Sans repli, `clt`
(`classement`) reste un rang valide mais `total_time` ressort vide : `status`
part vide aussi (le token n'est pas DNF/DNS/DSQ), donc
`services/mapping.derive_status` (`STATUS_FINISHER if total_time else
STATUS_DNF`) reclasse en **DNF** un finisher pourtant classé — d'où des
centaines de participations DNF portant un `rank_overall` peuplé, et le
`rank_gap` massif qui en découle sur les finishers restants
(`services/quality.py`). `parse_data_row` retient donc `officiel.strip() or
reel.strip()`. Mesuré sur prod (2026-08-30) : Dinard 2024 passe de 10
finishers/940 DNF (`rank_gap=776`) à 933 finishers/17 DNF (`rank_gap` résiduel
1, comme la génération 2025) ; Audencia 2024 (`triathlon-m`) de 19
finishers/695 DNF (`rank_gap=674`) à 705 finishers/9 DNF, ranks 1..705 sans
trou.

Les éditions 2024 déjà en base restent polluées tant qu'un rescrape ne les a
pas repassées par le code corrigé — mise à jour **en place**
(`course_id`+`bib_number` inchangés, appariement par dossard dans
`import_service`), pas une purge : la correction ne touche qu'un champ dérivé
par ligne (`status`/`total_time`), pas l'identité de la `Course` (nom, date,
type, relais).

## Une page non 200 lève, elle ne termine rien (#943)

Sondage du 25/09/2026, Klikego et Breizh Chrono : la fin de pagination de
`course-result.jsp` est un **200 sans ligne** (page 40 d'un heat de 50 lignes),
un heat inconnu répond **302** vers un autre heat, un événement inconnu **500**.
Un non-200 n'est donc jamais une fin de données. `klikego_platform.get_page`
rejoue un 5xx (3 essais, espacés de 0,5 puis 1 s) puis lève `ScraperError`, sur la
pagination d'un heat, ses checkpoints `inter` et la page heat des deux
fournisseurs : le heat part dans `trace.failures` au lieu d'être importé
tronqué, sans splits inter, puis figé 30 jours par le cache TTL. Les pages
détail par participant gardent leur repli ; la page événement Klikego lève
depuis #1522 (voir plus bas).

La même page en 200 mais **sans** `<script id="data">`, ou au bloc illisible,
lève aussi (#1918) : à la dernière page le bloc est présent et vide, sondé
le 23/12/2026 sur les deux fournisseurs, et sur une recherche Klikego sans
résultat.

## Un échec simultané des trois tests du moteur n'est pas une dérive (#1517)

Le 16/10/2026, deux passes d'intégration consécutives ont fait échouer ensemble
Klikego Vierzon (`test_scrape_event_all_live[klikego]`), Breizh Chrono Mesquer
(`test_bc_mesquer_racine_302_fanoute_tous_les_heats`) et Dinard en live
(`test_bc_live_dinard_swimrun`). Re-sondé le même jour quelques heures plus
tard : les trois épreuves répondent 200 avec leurs heats (6 à Vierzon, 8 à
Mesquer), et la suite complète puis trois passes ciblées sont vertes. Ni course
retirée, ni format changé. Les trois passent par le même moteur JSP :
l'explication la plus plausible est une indisponibilité passagère de la
plateforme, que rien de capturé le 16/10 (ni trace, ni statut HTTP) ne permet
de confirmer.

- Avant de repointer un test Klikego ou Breizh Chrono, re-sonder plus tard :
  un échec qui touche **toutes** les épreuves du moteur à la fois vient de la
  plateforme, pas d'une épreuve.
- Une page d'événement Klikego inconnue répond **200** avec une page générique
  sans `<el-select name="heat">`. Le fan-out n'énumérait alors aucun heat et
  rendait une liste vide **sans** échec dans la trace, comme sur une page
  d'événement non 200. Corrigé par #1522 (section suivante).
- Seul `test_scrape_event_all_live` porte la trace dans son message d'échec.
  Les tests Breizh Chrono n'en ont pas d'utile : à Mesquer, une racine non 200
  lève (#1920), et une panne de heat aussi, comme sur Dinard en live (chemin
  mono-heat).

## Événement Klikego inconnu ou en panne : une erreur, pas un import vide (#1522)

Sondé le 16/10/2026 sur `www.klikego.com/resultats/{slug}/{id}` :

- un identifiant inconnu (`9999999999999-9`, ou `abc`, slug juste ou non)
  répond **200** avec la même page générique : titre « Inscriptions en ligne aux
  courses… », bandeau « Cette page n'est plus disponible sur Klikego », balise
  `gtag('event', 'page_404')`, et **aucun** `h1` ;
- un événement réel porte toujours son titre dans `h1.event-header-title`, y
  compris sans résultat publié (Course de Noël 2026, `1624160890633-7` : « Les
  résultats seront bientôt disponibles », aucun heat).

`klikego._fetch_event_page` passe donc par `klikego_platform.get_page` (les 5xx
rejoués, 3 essais, puis `ScraperError` comme tout non-200) et lève « Événement
Klikego introuvable » (`ValueError`, même famille que Sportinnovation, #1387)
quand la page n'a pas ce titre mais porte le marqueur `'page_404'`. Sans titre
ni marqueur, c'est la page qui a changé : `ScraperError` « structure
inattendue », pour ne pas envoyer l'utilisateur vérifier un lien juste. Un
événement réel sans heat publié reste un import vide sans échec. Le chemin
mono-heat, qui n'y lit que la date, tolère ces erreurs et importe sans date. Fixtures : `backend/tests/fixtures/klikego/`
(`unknown-event.html`, `no-results-yet-event.html`).

Côté Breizh Chrono, une racine inconnue (`/resultats-courses/foo-99999`, 200 générique) n'y
liste aucun heat, le repli sur le heat vide interroge alors `course-result.jsp`,
qui répond 500, et l'échec arrive dans `trace.failures`. Côté live, l'inconnu
répond 500 dès `classements.jsp`, comme une panne : l'import lève (#1920).
Mesuré le même jour.

## Dates, types, relais

`klikego_platform.parse_page_date` cherche une date dans le **HTML entier**, pas dans un élément
ciblé : ISO d'abord (`resultats.`), format FR en repli (`live.`). Côté classique,
une seule date d'épreuve, lue sur la page du heat ou la racine ; injoignable →
WARNING et import sans date (`event_date=None` change la clé d'identité de
`Course`). Côté live il faut **deux** pages, jointes sur le libellé de heat
normalisé (casse, espaces) : `classements.jsp` donne les slugs de heats, leurs
libellés et le slug d'épreuve mais **aucune date** ; `index.jsp` donne le nom
accentué (« Côte d'Emeraude », que le slug aplatit en « Cote Demeraude ») et
**une date par heat** — à Dinard 2025, le trail court le 12/09 et les triathlons
les 13 et 14/09.

Type d'épreuve : `classify_event_type(heat, context=slug)` côté classique,
**heat seul** côté live (le slug d'épreuve y nomme une discipline vedette qui
fausserait le type des autres heats). Relais : `heat_is_relay` sur le libellé et
le slug, plus un signal propre à Breizh Chrono — un slug relais dont le libellé
manque se termine par « --- », sans qu'aucun mot ne le dise.

Volumes mesurés : La Baule Audencia 2024, heat `triathlon-s-light`, 591
participants dont 483 finishers ; Mesquer 2026, 8 heats depuis une racine en 302.
Tests : `backend/tests/test_breizhchrono.py`, réseau réel dans
`backend/tests/test_integration_scrapers.py` (marker `integration`).
