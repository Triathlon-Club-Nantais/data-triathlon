# chronoplace.fr

Application Laravel + Livewire (composant `classement-table`). Le scraper
(`backend/app/scrapers/chronoplace.py`) lit le HTML rendu par un simple `GET`,
sans POST `/livewire/update`.

## Pagination (mesuré le 2026-12-15, #1842)

- `?perPage=all` ne rend plus le classement complet : le site le plafonne à
  **100 lignes**, comme `perPage=100`. Sur Spay'cific Triathlon S 2025
  (épreuve 494, 219 résultats annoncés), `all` renvoyait 219 lignes jusqu'au
  2026-12-07 et 100 le 2026-12-14. Le scraper avait alors importé 141 lignes
  au lieu de 260 pour l'événement.
- Valeurs de `perPage` acceptées : 50 (défaut), 75, 100, `all`. Toute autre
  valeur retombe sur 50.
- `?perPage=100&page=N` pagine ; une page hors limite est vide,
  sans `<table>` mais avec son `wire:snapshot` (sondé le 23/12/2026). Une page
  vide sans `wire:snapshot` met donc l'épreuve en échec. Le scraper
  enchaîne les pages jusqu'à une page vide ou déjà vue (#1911), jamais selon le
  nombre de lignes : une ligne désalignée ou un plafond abaissé tronquerait
  l'épreuve. Au plafond de sécurité (50 pages), l'épreuve est en échec.
- Le HTML contient **deux** `<table>` (rendu bureau et mobile) : on ne lit que
  celle du composant `wire:snapshot`, donc 100 lignes utiles par page.
- Redirection `/classement/<slug>` vers l'épreuve : elle perd la query string,
  d'où la résolution préalable de l'id.

La `source_url` persistée reste `...?perPage=all` : c'est une clé de cache et
de dédoublonnage, la changer ferait réimporter les courses existantes.
