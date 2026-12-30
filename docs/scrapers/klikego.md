# Klikego

Le moteur de liste, la pagination et la date par manche sont partagés avec
Breizh Chrono et décrits dans `breizhchrono.md`. Le format des lignes est celui
de la docstring de `backend/app/scrapers/klikego_platform.py`.

## Un `|` dans un nom d'équipe donne 15 champs (#2231)

Sondé le 30/12/2026 sur le relais L de Châtelaillon-Plage 2024
(réf. `1360808403296-10`, heat `triathlon-l-relais`) : 34 lignes, dont 33 à
14 champs et une à 15. Aucune colonne n'a été ajoutée : un nom d'équipe contient
lui-même le séparateur (un poisson dessiné, `|><((> .`), que la source ne protège
pas. Le nom occupe alors les index 4 et 5, et tout le reste est décalé d'un cran.

`decode_data_block` recolle les deux morceaux seulement si la ligne a 15 champs
**et** que l'index 5 finit par « . », le marqueur que portent les 34 noms
d'équipe de ce heat. Tout autre 15ᵉ champ reste refusé, y compris un `|` dans un
nom individuel ou dans le club : aucun n'a été observé.
