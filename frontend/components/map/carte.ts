/**
 * Ce que la carte et sa légende doivent partager — et rien de plus.
 *
 * Module **sans Leaflet** délibérément : la légende de la page ne doit pas
 * annuler le chargement différé de `MapView`.
 */

/**
 * Couleurs des cercles, en littéraux : `pathOptions` de Leaflet alimente un
 * attribut SVG, où `var()` n'est pas fiable. Le défaut n'était pas le littéral
 * mais sa **duplication** — la légende de l'écran portait sa propre copie, et un
 * changement de token désynchronisait les deux (#299). `app/globals.test.ts`
 * garde l'égalité avec les tokens nommés en commentaire.
 *
 * `pointilles` porte la distinction **non colorée** exigée par WCAG 1.4.1 : les
 * deux familles ne se séparaient que par leur remplissage, le seul indice non
 * coloré étant une épaisseur de trait de 2 contre 1.
 */
export const COULEURS_CARTE = {
  avecTcn: {
    remplissage: "#E9530E", // --tcn-orange
    // --tcn-orange-deeper, et non `-deep` : celui-ci est désormais trop proche du
    // remplissage pour se lire comme un trait.
    trait: "#b83a00",
    epaisseur: 2,
    pointilles: undefined,
  },
  sansTcn: {
    // --tcn-text-muted, et non l'ancien --tcn-grey-400 (#b0aaa0) qui ne tenait
    // que 2,08:1 sur papier pour les 3:1 de WCAG 1.4.11. Relevé à #726c61 par
    // #360 (fusion avec --tcn-text-faint).
    remplissage: "#726c61",
    trait: "#3a3833", // --tcn-text-body
    epaisseur: 1,
    pointilles: "4 3",
  },
} as const;
