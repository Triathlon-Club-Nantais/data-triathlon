/**
 * Veille nocturne du backend de production, en minutes UTC depuis minuit.
 * Mêmes heures que les timers `Render-sleep` et `Render-wake` :
 * `infra/azure-functions/coldstart/Render-{sleep,wake}/function.json`.
 */
const NIGHTLY_SLEEP_UTC = { start: 23 * 60 + 15, end: 2 * 60 + 15 };

/** Heure de Paris du réveil (« 3 h 15 ») pendant la veille, `null` en dehors. */
export function nightlySleepReturnTime(now: Date): string | null {
  const minutes = now.getUTCHours() * 60 + now.getUTCMinutes();
  const beforeMidnight = minutes >= NIGHTLY_SLEEP_UTC.start;
  if (!beforeMidnight && minutes >= NIGHTLY_SLEEP_UTC.end) return null;

  // Le réveil et non `now` : l'heure peut changer entre les deux (1 h UTC).
  const wake = new Date(now);
  wake.setUTCHours(beforeMidnight ? 24 : 0, NIGHTLY_SLEEP_UTC.end);
  return wake
    .toLocaleTimeString("fr-FR", { timeZone: "Europe/Paris", hour: "numeric", minute: "2-digit" })
    .replace(/^0/, "")
    .replace(":", "\u00a0h\u00a0");
}
