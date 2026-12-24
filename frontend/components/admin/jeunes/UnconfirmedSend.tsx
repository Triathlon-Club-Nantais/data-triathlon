/** Envoi au journal resté sans réponse sûre (#2062). */
export function UnconfirmedSend() {
  return (
    <p role="alert" className="text-sm">
      Envoi non confirmé : la note est peut-être déjà au journal. Réessayez sans la modifier, le journal sera
      vérifié avant l&apos;envoi.
    </p>
  );
}
