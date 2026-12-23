# RaceResult

RaceResult couvre de même trois façades d'un même produit (`raceresult.com`,
`espace-competition.com`, `chronoconsult.fr`, cf. `RaceResultProvider._HOSTS`),
toutes servies par la même API JSON publique — sans Playwright, et toutes
joignables via l'apex `my.raceresult.com` (aucune résolution de shard).
Particularités du moteur : les listes retenues sont celles dont `Mode` n'est pas
`"hidden"` dans `config["TabConfig"]["Lists"]` (qui porte le contest
explicitement) — critère **nécessaire mais non suffisant** : sur 406211 les
listes non-`hidden` sont des listes d'affichage et le seul vrai classement est
`hidden`. L'élargissement aux listes `hidden` est **réalisé** (#60) : elles ne créent ni
participant ni contest, elles **enrichissent** par **dossard** les participants
établis par les listes publiées (splits, scalaires vides). Coût : une requête
`list` par liste `hidden`. Le verrou C (410891, rang `(2)` sans point) reste
ouvert : `_RE_DURATION` rejette bien la cellule suffixée d'un finisher, mais un
non-finisher (DNF/DNS/DSQ), à qui RaceResult n'appose pas le suffixe, peut laisser
fuiter une durée intermédiaire nue comme split (élargissement renvoyé à un ticket
dédié). Design : `2026-07-23-raceresult-listes-hidden-design.md`.
Plusieurs listes peuvent couvrir un même contest et doivent être fusionnées.
La qualification de `Course` vient du **contest explicite** de `TabConfig.Lists` ;
le libellé de groupe de niveau 0 n'est consulté qu'en `Contest="0"`, et
seulement si tous ces libellés recoupent `contests` (ils sont sinon un axe
d'affichage : catégorie, sélecteur de split). Le `Name` de liste n'est **jamais**
un qualifiant — c'est un nom interne à pipe, et l'employer dupliquait
silencieusement des participations (cf. §3 du sondage).
La date d'épreuve n'existe que dans le JSON-LD schema.org de la page
`/{eventId}/results`.
Vérité d'API (15 épreuves au panel, 3 façades ; mesures détaillées sur 12/14/17) :
`docs/superpowers/specs/2026-07-19-raceresult-api-sondage.md` — elle prime sur le
design et sur le plan. Ne pas revenir à la route `/{id}/RRPublish/data/…` (alias
hérité, 404 sur les épreuves récentes) ni au filtre `Live` (qui vide certaines
épreuves) : les deux ont des tests de non-régression dédiés.
Design : `docs/superpowers/specs/2026-07-19-raceresult-scraper-design.md`.

**Façade redirigée vers la liste du chronométreur (#1579).** Le 16/10/2026,
`chronoconsult.fr` a un temps renvoyé toutes ses pages en `302` vers
`my.raceresult.com/timers/946/`, la liste des épreuves du chronométreur, sans
`RRPublish(` ni logo. Re-mesuré le même jour : la façade sert de nouveau ses
pages en `200`, et le cas `chronoconsult` du test d'intégration repasse. Une
façade qui aboutit sur un path `/timers/…` lève désormais un message qui
demande l'URL `my.raceresult.com/<id>/` de l'épreuve. Le nombre de ce path est
l'id du chronométreur : il n'est jamais lu comme eventId.

**Sous-URL de contest (#989).** Chaque course est stockée sous
`https://my.raceresult.com/<event>/results?contest=N` (`_sub_source_url`), en
fan-out comme en `--single-heat` : l'URL soumise (façade comprise) n'est jamais
posée sur les lignes d'un contest explicite, sans quoi elle devenait la source
passive de tous les contests à la fois. Le scraper relit ce sélecteur
(`target_contest`) : une sous-URL ne scrape que son contest, ses listes `hidden`
et les lignes `Contest="0"` qui s'y rattachent. `rescrape-db` fait donc un
scrape par contest, et non plus N scrapes de l'épreuve entière. `?contest=0` ne
cible rien et vaut l'épreuve entière ; un contest absent des listes publiées
lève. `GET /scrape/detect` masque la bascule « import unique » sur une telle
URL, comme sur une URL Breizh Chrono déjà ciblée.

**Contest incomplet (#1909).** Un contest dont une liste échoue, publiée ou
`hidden`, n'enregistre aucune ligne et figure dans `trace.failures` : ses lignes
chronométrées le diraient terminé, et le cache le sauterait 30 jours. En
`--single-heat`, qui ne rend pas de trace, l'import échoue. Quand des lignes
gardées portent l'URL d'événement (`Contest="0"` sans contest explicite), un
contest en échec fait échouer l'épreuve entière : ces lignes mettraient tout
l'événement en cache, et le contest ne serait pas relu.

**Épreuve mixte (#977).** Quand une épreuve publie à la fois des listes à
contest explicite et des listes `Contest="0"`, le repli « tout ou rien » de
`_zero_groups_reliable` ne vaut plus : le qualifiant vide y créait une `Course`
au nom d'épreuve nu où chaque participant était importé une seconde fois
(Supertri 363395 : 972 lignes en plus ; Côte de Jade 342814 : 205, soit la somme
des trois contests), et chaque dossard devenu double rendait l'enrichissement
`hidden` « ambigu ». Hors groupement corroboré, une ligne `Contest="0"` rejoint
désormais son contest par sa cellule `CONTEST.NAME` et s'y fusionne par
`_prefer` ; sans contest résoluble, elle est ignorée (un avertissement par
liste). Une liste `Contest="0"` sans temps d'arrivée ni rang général (les
classements de segment Strava de 363395) est écartée avant fusion. Une épreuve
publiée entièrement en `Contest="0"` (409130, 380823) garde le repli.

**Colonnes de rang (#984).** `_role` reconnaît, avant la règle du suffixe `.p` :
`RANK1` (`RANK1`, `RANK1p`, `RANK1.p`) et `ClassementGen` comme rang général, et
`ClassementMF` / `ClassementMFJ` (avec ou sans `.p`) comme **rang de sexe**
(`rank_gender`). Seul `RANK1` est retenu : sur 342814 et 386706, `RANK2` et
`RANK3` sont les rangs de sexe et de catégorie collés à leur cellule, et
`RANK1` court de 1 à N sur le contest, sexes mêlés (mesuré sur 386706). Un
`<split>.AGEGROUP.P` / `.OVERALL.P` / `.GENDER.P` est un rang de segment, testé
avant la règle `agegroup` qui en faisait la catégorie selon l'ordre des colonnes.
Quand deux listes d'un même contest portent chacune un rang (404650 : rang
général en « Scratch », rang de sexe en « MF »), la fusion comble les rangs
vides de la ligne retenue avec ceux de l'autre (`_fill_missing_ranks`), sauf pour
un non-finisher ou deux identités distinctes. Mesuré sur 404650 : `rank_gender`
passe de 0 à 1 065 lignes sur 1 221.

**Nom virgulé (#906).** `LFNAME` sérialise « NOM, Prénom » (toute casse :
`JUMEAUX, ADRIEN`, `Courjon, Rose`). `utils.split_athlete_name` coupe désormais
sur la **première** virgule, nom à gauche et prénom à droite, pour tous les
fournisseurs ; la garde `&` des noms d'équipe (#63) passe avant. Les fiches déjà
en base (environ 6 400, dont environ 2 950 doublons exacts) ne sont pas
reprises par ce correctif.

**Temps à dixièmes (#904).** Supertri 363395 publie son temps d'arrivée sous
`TIME1` étiqueté « Temps », et toutes ses durées avec un dixième à la virgule
(`02:35:01,7`). `TIME1` n'avait aucun rôle (il finissait en segment « Temps »)
et la garde du rôle `temps` aurait de toute façon rejeté la fraction : les
1 043 finishers de l'épreuve sortaient sans `total_time`, donc en DNF. Une
colonne `TIMEn` devient le temps d'arrivée **seulement** si son libellé est
« Temps », « Temps total », « Temps final » ou « Time » : `TIMEn` désigne un
résultat quelconque (`TIME2` « Natation » sur 342814, `TIME19` « Tours » sur
409130). La fraction est tronquée à la seconde par `utils.normalize_time` (#969),
sur le temps d'arrivée comme sur les segments. Les courses déjà en base (181 à
186) sont à re-scraper.

**Pénalités et temps d'étape (#1118).** Une colonne de pénalité a la forme d'une
durée et passait tous les filtres de segment : sur Embrunman 350635 (`Penalty`,
libellé `{EN:Pen.|…}`), elle était le **seul** split de 9 athlètes. Elle est
désormais écartée des segments, reconnue sur l'expression ou le libellé
(`penal…`, `pen.`), et rangée en `raw_data`. Les courses 818 et 819 sont à
re-scraper. Les **temps d'étape** (`Temps J1` sur l'Aquaterra, courses 495/496)
restent des segments nommés, faute de décision contraire : ils ne sont pas faux,
seulement hors gabarit, donc sans écart inters/total calculable.

**Hors délai et enrichissement des non-finishers (#970).** Embrunman 350635
publie « OTL » (hors délai) dans ses cellules de rang et de temps. Le jeton
n'étant pas reconnu, la ligne restait sans statut et la promotion #813 de
`_enrich` la classait `finisher` avec le temps du `hidden`, qui n'est que le
cumul au point d'élimination. `OTL`, `HD` et « Hors délai(s) » valent désormais
DNF (`utils._STATUS_TOKENS`, tous fournisseurs), et `_enrich` ne comble plus
jamais le `total_time` d'un non-finisher : 123 DNF d'Embrunman en recevaient un.
Mesuré sur 350635 : 0 finisher sans rang, 0 non-finisher avec temps. Courses
818 et 819 à re-scraper.

**Genre sans colonne sexe (#990).** Beaucoup de listes n'ont pas de colonne
sexe (398810, 350635), ou ne l'affichent qu'aux femmes
(`if([SEX]="f";[SexeMF])`, 405215). Le genre se déduit alors, dans l'ordre, de
la catégorie (`utils.gender_from_category` : `S1M`, `M1-3M`, `M18-34`,
`Seniors F`) puis du groupe de sexe que `_iter_groups` transmet désormais à
part (`#1_Féminin`, `#2_Hommes`). Jamais pour une équipe : ni sur un contest
relais, duo ou équipe, ni sur un nom d'équipe. Un libellé de sexe nu en
catégorie (`Masculin`, `Hommes`, `Mixte`) n'est mesuré que sur des relais et des
duos (400001, 401699, 403144, 383326, 363395) : il décrit l'équipe et n'est pas
lu. Une ligne `hidden` ignore son contest, elle ne déduit rien elle-même ;
quand elle apporte la catégorie, `_enrich` en tire le genre, sauf pour une
équipe (398810 : la catégorie d'un équipier sur la ligne du relais). Mesuré :
398810 passe de 1 260 lignes sans genre à 62 (ses relais), 350635 de 1 526 à 0,
405215 de 2 863 à 328 (ses relais), 404650 de 350 à 0 ; aucun désaccord avec la
colonne sexe sur quatre épreuves qui la publient. Reste à re-scraper les
courses RaceResult ; le complément du genre d'un athlète déjà en base dépend de
#964.

**Identité d'une ligne sans nom (#897).** Sur 342814 (swimrun en duo, contest 2)
et 398810, le nom ne vit dans aucune colonne d'affichage reconnue : l'équipe est
un attribut libre `ATF5` étiqueté « Nom Equipe », les équipiers sont `LASTNAME`,
`FIRSTNAME`, `NomFamille2`, `Prenom2`. Toutes les lignes sortaient à nom vide et
fusionnaient sur une seule fiche (771 participations en 31 courses en
production). Ordre retenu : colonne « nom » d'affichage, puis nom d'équipe (lu au
libellé, l'expression `ATF5` ne disant rien), puis `LASTNAME`/`FIRSTNAME`. Une
ligne restée sans nom, ou au nom masqué (« Anonymous », « XXX »), reçoit avec son
dossard l'identité « Anonyme <événement>-<contest>-<dossard> »
(`raceresult._anonymise_identities`, patron #725).

**Enregistrements masqués par `_` (#1238).** Sur certaines épreuves, l'API
remplace au hasard des caractères de quelques enregistrements par `_`, dans le
nom, le club et le temps d'arrivée (`'_2:30:14'`, `'Re_aille_u_ Pascal'`) ; le
rang, les splits suffixés et le statut restent intacts. Le masque touche
toujours les mêmes enregistrements (une dizaine par liste au plus), mais ses
positions changent d'une liste à l'autre ; les lignes masquées le 07/10 sont
celles déjà fautives à l'import du 05/10, une pause ne les rend pas lisibles :
ce n'est pas une limitation de débit. Mesuré le 07/10
sur 402644 (Triathlon des Étangs, 6 lignes du M), 367799 (Cyclathlon La
Chaussaire, 3 duos du M) et 312695 (Duathlon de Cholet, 1 ligne du M). Une
ligne classée, sans statut, dont la cellule de temps porte un `_` est un
`finisher` (et non plus un DNF classé) ; une cellule de temps **vide** garde le
comportement antérieur. Le temps est reconstruit en croisant les cellules du
même dossard dans toutes les listes, publiées et `hidden`, `_` valant inconnu
(`_merge_masked` : `2:0_:5_` + `2:02:5_` + `2:0_:51` → `2:02:51`). Le
résultat n'est retenu que si les cellules ont la même longueur, s'accordent sur
chaque caractère connu et ne laissent aucun `_` ; sinon la ligne reste finisher
sans temps (`finisher_without_time`). Côté `hidden`, une cellule n'est prise que
pour un dossard déjà masqué au publié (un `_` dans son temps, son nom ou son
club). La garde d'identité habituelle y est
remplacée par une comparaison des cellules de nom brutes, `_` valant joker
(`_masked_names_compatible` : même longueur, accord sur chaque caractère
connu, casse et accents neutralisés), puisque le masque frappe aussi le nom ;
une mise en forme de nom différente écarte la cellule. Une ligne `hidden`
compatible enrichit donc le publié au lieu d'être refusée pour « identité
divergente ». Mesuré : 8 temps sur 10 reconstruits, les duos 786
et 787 de 367799 restent sans temps.

**Nom et club masqués (#1239).** Le même croisement reconstruit la cellule de
nom (`Re_aille_u_ Pascal` + `Ret_il_eau, __scal` + `Ret_i_leau,_Pascal` →
`Retailleau, Pascal`, redécoupée comme au publié) et celle du club
(`B_A_P_EAU TRI` → `BEAUPREAU TRI`, que `is_tcn` reconnaît alors). Un nom
irréductible est vidé et reçoit l'identité synthétique « Anonyme
<événement>-<contest>-<dossard> » (`_anonymise_identities`) plutôt que de
créer une fausse fiche ; un club irréductible est laissé vide. L'accord entre
cellules se juge casse et accents neutralisés ; le caractère gardé est celui du
publié, sinon celui d'une autre liste à la casse du mot publié (`DU_ONT` +
`Dupont` → `DUPONT`). Un club identique dans plusieurs listes garde son `_`
(`TRI_CLUB`) : le masque, lui, change de positions. Limite assumée : un vrai `_`
dans un nom, ou dans un club publié par une seule liste, se lit comme un masque.
