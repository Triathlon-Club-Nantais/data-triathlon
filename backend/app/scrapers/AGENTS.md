# Scrapers

`registry.py` = le registre **Protocol** (fin des `if-else`) + un module par
provider ; `base.py` = le contrat partagé (`ScrapedResult`, `FanoutTrace`, les
constantes `STATUS_*`) ; `utils.py` = helpers de normalisation (dont
`DEFAULT_HEADERS`, `to_seconds`/`fmt_seconds`).

## Conventions


- Tout nouveau fournisseur : créer `scrapers/<nom>.py`, exposer
  `scrape_event_all()` — la **seule** voie d'import depuis la suppression du
  scraping athlète-unique —, puis l'enregistrer dans `scrapers/registry.py`
  (registre Protocol). Un provider **sans particularité** est une ligne
  `ModuleProvider("<nom>", ("<host>",), <module>)` dans `PROVIDERS`, pas une
  classe : seuls le fan-out, une double façade ou une règle de match composée
  en justifient une. Provider inconnu → `get_provider` rend `None` et le
  dispatcher lève : il n'y a **pas** de sentinelle attrape-tout, et un futur
  fallback générique se valide en amont sur une liste blanche de hosts, sans
  quoi il rouvrirait le SSRF de #49.
- **Aucun navigateur** : le fallback Playwright a été supprimé avec sa
  dépendance (#102), et sa sentinelle attrape-tout avec lui.
- **Détection par host, jamais par sous-chaîne d'URL.** Un provider déclare ses
  `_HOSTS` et hérite de `HostMatchedProvider` : il n'a pas de `matches` à
  écrire. La règle « host exact ou vrai sous-domaine » a une seule définition,
  `registry._host_match`. Un `"exemple.fr" in url` route n'importe quelle URL
  portant le jeton en query vers le scraper, qui la requête telle quelle —
  c'était le SSRF de #49. Un provider dont la condition ne se réduit pas à une
  liste de hosts (Wiclax : `wiclax.com` n'est une page de résultats que sur un
  chemin G-Live) surcharge `matches` et **compose** sur `_host_match`.
  Aucun `matches` n'appelle `urlparse` directement : le host se lit par
  `registry._url_host` (le path par `_url_path`), qui rendent `""` sur une URL
  illisible. `urlparse` lève sur un host IPv6 malformé (`https://[oops/x`), et
  `detect_provider` parcourt **tous** les providers : un seul `urlparse` nu —
  fût-il dans le dernier de la liste, T2Area — suffit à faire lever la
  détection entière, garde des autres comprise.
- **Toute sortie HTTP passe par `app/core/http.client()`**, jamais par
  `httpx.Client(...)` ni `httpx.get(...)` nus. La fabrique enveloppe le
  transport d'un garde qui refuse toute destination non publiquement routable
  (`not ip.is_global`), sur la requête initiale **et sur chaque saut de
  redirection** : #49 avait fermé le routage, un `302 → http://169.254.169.254/`
  restait ouvert (#101). Un méta-test refuse tout `httpx` nu dans `app/`. Deux
  conséquences à connaître : le refus lève `BlockedTargetError`, qui ne dérive
  pas de `ValueError` (sinon `import_service` la classerait en échec de
  lecture) ; et une redirection vers un **autre domaine** reste autorisée —
  l'export CSV du Google Sheet en dépend. Design :
  `docs/superpowers/specs/2026-07-31-ssrf-redirection-design.md`.
- **Deux refus à ne pas confondre** (#1869) : une forme d'URL non gérée lève
  `UnhandledUrlError` (`base.py`, `error_kind = unsupported_url`), des résultats
  absents ou incomplets `MissingResultsError` (`results_unavailable`). Un
  `ValueError` nu est un échec du scraper (`scraper`, message générique, trace
  journalisée).
- **Breizh Chrono réutilise la logique Klikego** (`klikego.apply_detail`) — ne
  pas dupliquer, factoriser dans `klikego.py`. Le type d'épreuve, lui, vient de
  `classify.classify_event_type`, appelé directement par chaque scraper.
- « Supporté ou non » : **une seule définition**, `registry.is_supported` (dérivée
  de `PROVIDERS`), exposée par `GET /scrape/detect` (`{provider, supported}`). Le
  front ne liste **jamais** les providers : la liste en dur qu'il portait est
  restée figée à six noms et affichait « Non supporté (competitor) » sur une URL
  ironman.com pourtant importable — RaceResult et Chronoplace étaient logés à la
  même enseigne. `lib/labels.PROVIDER_LABELS` ne fait que traduire un slug en
  nom commercial ; un slug absent s'affiche tel quel, sans jamais valoir « non
  supporté ».
- Identification club : **une seule définition**, `app/core/club.py`
  (`is_tcn` / `tcn_clause`). Ne jamais la réimplémenter ailleurs — front et
  scraper l'avaient fait, les trois listes ont divergé et tout libellé contenant
  « nantais » a été compté comme TCN (#76). Le front lit le champ `is_tcn` du DTO.
- Genre lu dans une catégorie : `utils.gender_from_category` (#990, calibré
  sur RaceResult). `chronoweb` et `runnerbreizh` gardent leur
  `_gender_from_category` local : celui de chronoweb lit le préfixe d'abord
  (`MSE`) et donnerait `M` à `MIF`, les unifier reste à faire avec #936.
- Les temps restent des **strings** (`"01:23:45"`), normalisés via `utils.py`.
  `normalize_time` rend telle quelle une forme qu'il ne lit pas : le filet est
  à l'import, où `mapping.total_time` refuse un total qui n'est pas une durée
  (« Abandon », `-00:00:06`), qui ne classe donc pas la ligne finisher (#969).
  Un statut hors du temps se lit par `derive_status_from_label` **avant**.
  Splits adaptés au sport : dans `splits` (JSON) + `raw_data` (JSON).
- **Un nom vide ou masqué constant ne doit jamais atteindre la résolution tel
  quel** (#710, #725, #897) : tous ces participants fusionneraient sur une seule
  fiche. Avec un dossard, le scraper pose une identité synthétique par
  `utils.anonymous_identity` (« Anonyme <sous-unité>-<dossard> », masque lu par
  `utils.is_masked_name`) ; Klikego, Breizh Chrono, OkTime, RaceResult et
  Competitor le font. Filet à l'import (`_Persister.add`) : une ligne à
  identité vide **ou masquée** reçoit « Anonyme <épreuve>-d<dossard> », ou est
  écartée et journalisée sans dossard.
- **Un doublon de rang ne se renumérote que chez un fournisseur qui le déclare**
  (`ranks_per_group`, #940) : RaceResult seul, dont `AUTORANK` est publié par
  genre sur certaines épreuves (#785). Ailleurs un doublon est légitime (relais
  RunnerBreizh à rang partagé, vrais ex aequo) et reste tel quel. Déclarer le
  drapeau sur un nouveau fournisseur demande une mesure, pas une intuition.
- **Un relais aux équipiers nommés se découpe à l'import, jamais dans un
  scraper** (#895) : `import_service` recolle `nom + prénom` et le passe à
  `utils.split_relay_teammates` (séparateur `/` seul, un nom **et** un prénom par
  équipier, tout ou rien ; en majuscules au-delà de deux mots, seule une particule
  comme « LE TULZO » situe le nom, #1237 ; Klikego publie aussi
  « NOM1 / NOM2 PRÉNOM1 / PRÉNOM2 . » avec « _ » pour l'espace, #1270). Un scraper garde donc sa coupe habituelle d'un nom
  d'équipe. Règle et exemples réels :
  `specs/20260925-130402-relay-name-split/contracts/relay-teammates-rule.md` ;
  mesures : `docs/superpowers/specs/2026-09-25-relais-noms-equipiers-sondage.md`.
- **Un heat Challenge se reconnaît à l'import, jamais dans un scraper** (#1008) :
  un scraper rend le heat comme les autres, et `import_service` met de côté
  ceux dont le nom passe `utils.heat_is_challenge` (le mot « challenge »). Ils
  ne deviennent un `Challenge` que si leurs athlètes courent aussi d'autres
  épreuves du même jour (`services/challenge_service.match`) ; sinon, ce sont
  des épreuves comme les autres. Un filtre par fournisseur, comme le
  `_NON_SPORT_HEAT_PREFIXES` de Breizh Chrono, jetterait le classement au lieu
  de le ranger.

## Fournisseurs supportés

Tous en **épreuve complète** (`scrape_event_all()`). Les pièges mesurés, les
vérités d'API et les formes d'URL acceptées vivent dans un fichier par
fournisseur — à lire **avant** de toucher au module correspondant.

| Fournisseur | En bref | Détail |
| --- | --- | --- |
| Klikego, Breizh Chrono | même back-office : Breizh Chrono **réutilise** `klikego.apply_detail` — factoriser dans `klikego.py`, ne jamais dupliquer. Deux façades (`resultats.`, `live.`), et splits fins sur la page détail, requêtée pour **tous** les participants chez Klikego (phase C parallélisée, #583) ; Breizh Chrono, lui, n'a pas cette parallélisation et continue de réserver sa page détail aux seuls membres du TCN. La date d'un heat vient de `live5/index.jsp` (`klikego_platform.parse_live_index`), servie aussi par `www.klikego.com` : le fan-out Klikego y lit la date **par heat** (#972), la date d'événement n'étant qu'un repli (page événement et `--single-heat`). Seule la date lue par heat (`ScrapedResult.heat_dated`) redate à l'import une épreuve déjà rapprochée par la règle R (`import_passes._redate_heats`). | `docs/scrapers/klikego.md` (Klikego), `docs/scrapers/breizhchrono.md` (Breizh Chrono) |
| TimePulse, Sportinnovation | TimePulse écrit l'abandon et la disqualification **à la place du temps**, dans `t` du `<R>` (`Abandon`, `Disqualifié`, épreuve 3232, #899) : DNF/DSQ, sans temps, sans rang, et sans les splits partiels (choix assumé, même chemin que le flag `np`). Le parcours se classe avec le nom d'événement en appoint (`context=`, #973) : « Course nature » d'un « Maré Trail » est un trail. Sportinnovation date chaque course sur sa page détail, et la source en publie de fausses (épreuve 6450 : « (10/10/2026) » dans un événement « … 2024 », #1193) : une date d'une autre année que celle du titre prend celle des courses sœurs (`_reconcile_race_dates`), sinon aucune. Sur un duo de l'API (titre « DUO », ou une majorité de dossards portés par deux lignes ; un doublon isolé reste un `duplicate_bib`), les lignes d'un dossard fusionnent en un relais « NOM Prénom / NOM Prénom » dont les équipiers passent tels que publiés (`ScrapedResult.teammates`), et un équipier jeune laisse sa catégorie à l'équipe pour le filtre de #881 (`_merge_duo_teams`, #1226) ; le format HTML historique garde sa déduplication par dossard. Sportinnovation isole chaque course en échec sans lui donner d'URL propre : les lignes la nomment (`ScrapedResult.missed_heats`) et l'import périme alors le cache (#1910). | `docs/scrapers/sportinnovation.md` (Sportinnovation) |
| ProLiveSport | API JSON publique, mais `result/indiv/{event}/{race}/` **ignore son filtre** sur une partie des événements et rend l'événement entier : le regroupement par course se fait **toujours** côté client, sur le champ `race` de chaque ligne. | `docs/scrapers/prolivesport.md` |
| Chronoplace | Laravel + Livewire, lu en `GET ?perPage=100&page=N` (`perPage=all` plafonné à 100 lignes, #1842) — pas de POST Livewire — et importe **toutes** les épreuves de l'événement pointé par l'URL. Un nom d'équipe reste entier ; sur une épreuve `isTeam` à colonne « Équipe » vide, l'équipe est lue dans « Club » (#992). La clé de colonne (`sortBy`) se lit sur le `<th>` ou son bouton (markup de septembre 2026). Épreuve au nombre de tours (#993) : durée fixe (temps quasi constants) → `ranked_by_laps`, hors statistiques de temps ; tours fixés → une ligne sous le maximum est un DNF. | `docs/scrapers/chronoplace.md`, `docs/superpowers/specs/2026-09-30-chronoplace-tours-sondage.md` |
| Wiclax/G-Live | plusieurs déploiements : `wiclax-results.com`, `chronosmetron.com`, `chronowest.fr` et `altichrono.fr` (WordPress + iframe G-Live). Un déploiement tiers de plus = un host dans `WiclaxProvider._HOSTS`. Un parcours d'équipes que son nom ne dit pas se reconnaît à son jumeau « - Indiv » ou à ses catégories EQX/EQF/EQM (#1213). Ce jumeau n'est pas importé : ses lignes nomment les équipiers de l'équipe dont elles portent le nom en club (`ScrapedResult.teammates`, #1220). | `docs/superpowers/specs/2026-10-06-nextrun-altichrono-sondage.md` |
| RaceResult | trois façades d'un même produit, une API JSON publique, listes `hidden` qui enrichissent par dossard (#60). | `docs/scrapers/raceresult.md` |
| T2Area (FFTRI) | server-rendered, une requête pour le classement, splits compris (markup en cartes depuis septembre 2026, #898) ; les rangs genre et catégorie ne sont que sur la fiche individuelle, donc chargés pour **les seuls finishers du TCN**. | `docs/scrapers/t2area.md` |
| Competitor | le moteur derrière `ironman.com` : page → uuid → JSON de proxy. Une URL désigne une **série**, pas une édition ; aucun club publié. | `docs/scrapers/competitor.md` |
| ok-time | API JSON WordPress publique, **un seul appel** pour l'événement entier ; points de passage cumulés, libellés rendus verbatim. | `docs/scrapers/oktime.md` |
| runnerbreizh | HTML statique paginé (50 lignes/page) ; ni dossard, ni club, ni date de naissance ; URL canonicalisée par allowlist. | `docs/scrapers/runnerbreizh.md` |
| Sporthive (MYLAPS) | API JSON publique sur `eventresults-api.speedhive.com` ; `size` plafonné à 10, statut dans `validity`, une course incomplète est écartée sans perdre l'événement. | `docs/scrapers/sporthive.md` |
| chronoweb | HTML statique, une requête pour l'événement entier ; une ligne = un **passage**, pas un participant. | `docs/scrapers/chronoweb.md` |
| nextrun.fr | API JSON publique, deux routes (courses d'une édition, lignes d'une course paginées par 200 au plus) ; un duo publie chaque équipier sur sa ligne, importée telle quelle comme chez runnerbreizh ; « Licence Expérience » n'est pas un club. | `docs/scrapers/nextrun.md` |

Types d'épreuve : Triathlon XS/S/M/L/XL, Duathlon XS/S/M/L/XL, SwimRun S/M/L,
Aquathlon XS/S/M/L/XL, Aquarun, Bike & Run, Swim Bike XS/S/M/L/XL, Cross
Triathlon, Raid Multisport. Les quatre dernières disciplines et les tailles
Duathlon XL / Aquathlon */Swim Bike * ont été ajoutées pour la saisie manuelle
(#270) — `swim-bike`, `cross-triathlon` et `raid-multisport` sont des bases
**multi-mots** dans `services/mapping._MULTI_WORD_BASES` (le tiret ne sépare
pas une taille), à ne pas oublier si une nouvelle discipline composée
s'ajoute un jour.
