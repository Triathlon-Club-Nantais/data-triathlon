// Qui peut être comparé à un résultat de la même épreuve (#1959).
import type { Participation } from "@/lib/types";
import { isNonFinisher } from "@/lib/utils/raceOrder";
import { estRelais } from "@/lib/utils/relais";

/** Résultat individuel, vérifié et arrivé. */
export function canBeCompared(p: Participation): boolean {
  return !p.is_pending_validation && !p.is_rejected && !estRelais(p) && !isNonFinisher(p.status);
}

/**
 * Personne opposée, masquée ou jeune anonymisé : le classement la montre sans nom, rien
 * de plus n'en est proposé. Miroir de `opposition_service.is_anonymous` et `?DOSSARD`.
 */
export function isNameless({ athlete }: Participation): boolean {
  return !athlete.prenom && /^(Anonyme |\?DOSSARD)/.test(athlete.nom);
}
