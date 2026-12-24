# Contrat d'entrée de `POST /participations`

Renvoyé depuis `backend/app/api/AGENTS.md`.

**Le contrat d'entrée de `POST /participations` a été resserré par #1019**,
changement explicite accepté au titre du Principe IV. Ce qui passait en `201`
et rend désormais un `422` :

- `athlete_name` ou `event_name` absents ou vides (ou faits de blancs : le
  schéma les débarrasse de leurs bords, `str_strip_whitespace`) ;
- un `event_type` absent ou hors de `classify.CANONICAL_TYPES`, même règle
  qu'`AdminCourseUpdate` ;
- un `status` hors de `""`, `finisher`, `DNF`, `DNS`, `DSQ` ;
- un rang (`rank_overall`, `rank_category`, `rank_gender`) inférieur à 1 ;
- un `event_date` qui n'est pas une date ISO valide. Il était auparavant passé
  à `core/season.parse_date`, conçue pour des query params, qui le changeait
  **en silence** en `None` ;
- un temps (`total_time`, les cinq segments nommés, les temps de `segments`)
  qui n'est ni vide ni au format `H:MM:SS`.

S'y ajoute un texte qui contient le caractère NUL (`\u0000`), que PostgreSQL
refuse et qui rendait un `500`.

**Format de temps accepté, exactement** (motif `^(\d{1,3}:[0-5]\d:[0-5]\d)?$`,
après retrait des blancs de bord) : la chaîne vide, ou des heures sur 1 à 3
chiffres, puis minutes et secondes sur **deux** chiffres chacune, de 00 à 59.
Acceptés : `0:00:00`, `1:05:30`, `01:05:30`, `100:00:00`. Refusés : `05:30`
(sans heures), `1:5:30`, `1:05:3`, `1:05:30.5` (fraction), `1:60:00`,
`1:05:60`, `1000:00:00`, `1h05`. Le formulaire de saisie manuelle valide le même
motif côté client (`DUREE` de `ManualResultForm.tsx`), avec son message en
français ; seul le retrait des blancs de bord est propre au serveur. Les deux règles doivent
bouger ensemble (`test_le_format_de_temps_accepte_est_exactement_celui_documente`
fige celle-ci).

`raw_data` **n'est plus lu** : envoyé, il est ignoré (Pydantic ignore les
champs inconnus), jamais rejeté ni persisté. Le formulaire ne l'envoyait pas,
et sa taille n'était pas bornée alors que `public_write_rate_limit` suppose
qu'une écriture coûte une ligne. Le seul appelant connu, `ManualResultForm.tsx`,
envoie déjà des valeurs conformes, sauf un temps mal tapé dans un champ libre :
il rend maintenant un 422 au lieu d'un temps illisible en base.
