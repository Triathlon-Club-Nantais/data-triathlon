import { AnalyticsConsentSettings } from "@/components/analytics/AnalyticsConsent";
import { ANALYTICS_CONSENT_KEY, RETOUR_CONNEXION_KEY } from "@/lib/constants";
import { NAV_WIDTH_COOKIE } from "@/lib/nav-cookies";
import { ContactEmail, ExternalLink, InternalLink, List, Table } from "../blocks";
import type { LegalDocument } from "../types";

// Faits juridiques : docs/superpowers/specs/2026-10-01-base-legale-decision.md (#332), qui prime.
// Les noms des cookies posés par l'API sont tenus contre leurs constantes par backend/tests/test_legal_privacy_policy.py.
export const PRIVACY_POLICY: LegalDocument = {
  title: "Politique de confidentialité",
  description:
    "Ce que le Triathlon Club Nantais fait des données de ce site, pourquoi, combien de temps, et comment faire valoir vos droits.",
  updatedAt: "2026-12-25",
  sections: [
    {
      id: "responsable",
      title: "Le responsable du traitement",
      content: (
        <>
          <p>
            Les données de ce site sont traitées par l&apos;association <strong>Triathlon Club Nantais</strong>,
            2 boulevard René Coty, 44100 Nantes, représentée par son président.
          </p>
          <p>
            Pour toute question sur vos données : <ContactEmail />.
          </p>
        </>
      ),
    },
    {
      id: "donnees",
      title: "Les données traitées et leur provenance",
      content: (
        <>
          <p>
            <strong>Les résultats d&apos;épreuves.</strong> Pour chaque athlète classé dans une épreuve importée,
            membre du club ou non : nom, prénom, sexe, catégorie d&apos;âge, club déclaré, numéro de dossard, temps
            total et temps intermédiaires, classements (général, par catégorie, par sexe), statut (arrivé, abandon…)
            et, pour un relais, le nom de l&apos;équipe. La ligne du classement telle que la source l&apos;a publiée
            est conservée avec le résultat. La date de naissance, quand la source la donne, n&apos;est visible que
            des administrateurs.
          </p>
          <p>Ces résultats proviennent de deux sources :</p>
          <List>
            <li>
              les sites des chronométreurs, où ils sont déjà publiés : Klikego, Breizh Chrono, TimePulse,
              Sportinnovation, ProLiveSport, Chronoplace, Wiclax (G-Live), RaceResult, T2Area (Fédération Française
              de Triathlon), Competitor (Ironman), ok-time, runnerbreizh, Sporthive (MYLAPS), chronoweb et nextrun.
              Le lien d&apos;une épreuve est collé par un adhérent, ou fourni par un administrateur dans une liste de
              liens ;
            </li>
            <li>
              la saisie manuelle, par un adhérent, d&apos;un résultat qu&apos;aucun chronométreur ne publie, avec un
              lien de preuve quand il existe. Elle reste invisible tant qu&apos;un bénévole ne l&apos;a pas validée.
            </li>
          </List>
          <p>
            <strong>Les résultats des jeunes.</strong> Une épreuve ou une catégorie jeune (jusqu&apos;à minime inclus)
            n&apos;est importée depuis les chronométreurs que si l&apos;un de ses jeunes y est publié sous le nom du
            club, sigle « TCN » compris. Elle est alors importée en entier, et les jeunes des autres clubs sont
            anonymisés : leur rang, leurs temps, leur dossard et leur sexe restent, sous un nom de la forme
            « Anonyme » suivi d&apos;un numéro. Leur nom, leur prénom, leur date de naissance, leur club, leur
            catégorie, le nom de leur équipe et la ligne publiée par le chronométreur ne sont pas enregistrés. Sans
            dossard, leur résultat n&apos;est pas enregistré du tout. Une ligne publiée avec une catégorie espoir,
            senior ou master n&apos;est pas traitée comme celle d&apos;un jeune.
          </p>
          <p>
            Un jeune reste nommé dans les cas suivants : le chronométreur publie pour lui le nom du club, sans
            ambiguïté avec un autre ; sa fiche est rattachée à un licencié du club pour la saison de l&apos;épreuve
            et, si un autre club est publié pour lui, ce club figure déjà sur sa fiche ; il figure sur la liste des
            licenciés de cette saison et aucun autre club n&apos;est publié pour lui ; il est publié sous le sigle
            « TCN » et sa fiche est déjà rattachée au club (autre résultat validé sous son nom complet, ou
            licence) ; un administrateur a attribué le résultat à sa fiche ou composé son relais ; le résultat a
            été saisi à la main sous le sigle « TCN » et n&apos;a pas été refusé (tant que cette saisie attend sa
            validation, un résultat officiel publié sur le même dossard, ou sous le même nom quand il n&apos;y a pas de
            dossard, avec le nom du club, sans ambiguïté, la remplace). Si aucune liste n&apos;existe
            pour la saison de l&apos;épreuve, ou si l&apos;épreuve n&apos;a pas de date, les listes de toutes les
            saisons servent. Dans un relais, seuls les équipiers qui remplissent l&apos;une de ces conditions
            restent nommés. Un jeune enregistré avant cette règle est anonymisé quand l&apos;épreuve est relue, ou
            lors d&apos;une reprise lancée par le club ; une fiche ainsi vidée est supprimée, sauf si un compte,
            une demande de rattachement ou une autre donnée du club la désigne encore.
          </p>
          <p>
            <strong>La liste des licenciés du club.</strong> Nom, prénom, sexe et numéro de licence des adhérents
            licenciés au club, saison par saison. Elle est relue chaque semaine sur la page publique du club de la
            Fédération Française de Triathlon (T2Area), ou importée par un administrateur pour une saison passée.
            Elle sert à reconnaître comme résultats du club ceux de ses licenciés, quand le chronométreur ne publie
            pas leur club, et à distinguer la fiche d&apos;un licencié de celle d&apos;un homonyme, à l&apos;import
            des résultats comme lors de la revue des fiches. Seuls les administrateurs habilités la consultent.
          </p>
          <p>
            <strong>La liste des adresses d&apos;adhérents.</strong> L&apos;adresse électronique des adhérents,
            saison par saison, importée par un administrateur depuis le fichier des adhérents du club (AssoConnect)
            ou ajoutée à la main. Seule la colonne d&apos;adresses du fichier est lue : nom, téléphone et autres
            colonnes ne sont jamais enregistrés. Elle sert uniquement à reconnaître un adhérent quand il se connecte
            au site ; aucun e-mail ne lui est envoyé. Seuls les administrateurs habilités la consultent.
          </p>
          <p>
            <strong>Les comptes.</strong> Les adhérents peuvent se connecter pour entrer sur le site sans le code
            d&apos;accès ; les bénévoles et administrateurs se connectent aussi pour le back-office. La connexion
            passe par GitHub, ou par Google ou par un code reçu par e-mail via Microsoft Entra External ID : le
            site en reçoit l&apos;adresse électronique, le nom affiché et l&apos;identifiant chez ce fournisseur. Par
            Google ou par code, la première connexion inscrit aussi l&apos;adresse et le nom dans l&apos;annuaire
            Microsoft du club ; le club l&apos;efface dans le mois qui suit la suppression du compte, à l&apos;aide de
            l&apos;identifiant Microsoft que le journal d&apos;administration garde 12 mois à cette seule fin. Un compte n&apos;a, par
            lui-même, aucun droit d&apos;administration. Un compte peut être rattaché à la fiche athlète de
            la personne, à la demande de son titulaire, après vérification par le club ; la fiche indique alors aux visiteurs qu&apos;elle est rattachée à son athlète, sans montrer le compte ni son adresse. Son titulaire peut toutefois y ajouter des liens vers ses profils Strava, Garmin Connect, Polar Flow ou Suunto, y afficher un objectif de saison et un résultat épinglé, et y masquer ses records, sa progression ou la comparaison, depuis la page Mon compte (l&apos;objectif se choisit depuis la page Mon espace) ; le compte rattaché est
            reconnu adhérent tant que la fiche est licenciée au club pour la saison, et son titulaire s&apos;en détache quand il le souhaite depuis la page Mon compte
            (« Me détacher de ma fiche »). Un compte rattaché peut se fixer des objectifs de saison, que lui seul voit, sauf un qu&apos;il peut choisir d&apos;afficher sur sa fiche publique (« Afficher sur ma fiche publique ») et les épreuves cibles qu&apos;il peut choisir, une par une, de montrer au club (« Montrer au club que je prépare cette épreuve »), et qui sont supprimés avec le compte. Une épreuve montrée au club apparaît sur la page Club avec le nom de l&apos;athlète, jusqu&apos;au jour de l&apos;épreuve ou jusqu&apos;à ce qu&apos;il décoche la case ou ne soit plus adhérent ; un mineur, ou une personne dont le site ne peut pas établir la majorité, n&apos;y apparaît jamais : le site la vérifie avec les catégories de ses résultats et les dates de naissance qu&apos;il connaît (fiche, demande d&apos;adhésion en attente ou refusée, section jeunes). Il peut aussi réclamer un résultat rangé sur une autre fiche ; le club vérifie la demande avant de le déplacer, et la demande part avec le compte. Le site garde la trace des actions d&apos;administration. Vous pouvez supprimer votre compte
            vous-même, depuis la page Mon compte (« Supprimer mon compte ») : vos résultats et votre fiche athlète
            restent publiés, seul le compte disparaît.
          </p>
          <p>
            <strong>Les signalements.</strong> Quand vous signalez un problème depuis le site : votre message, la
            page concernée, votre navigateur, votre adresse IP et, si vous êtes connecté, votre
            compte. L&apos;adresse IP sert uniquement à limiter le nombre d&apos;envois ; elle n&apos;est jamais
            affichée.
          </p>
          <p>
            <strong>L&apos;école de triathlon.</strong> Pour les jeunes licenciés encadrés par le club : identité,
            date de naissance, contact d&apos;urgence, notes des encadrants, groupes d&apos;entraînement, présence
            aux séances et tests chronométrés (épreuve, date et temps). Ces données ne sont visibles que des
            encadrants habilités. Le nom de l&apos;encadrant qui tient une séance est noté sur celle-ci.
          </p>
          <p>
            <strong>La mesure d&apos;audience.</strong> Par défaut, le site compte les pages consultées, quelques
            actions choisies (filtres, imports d&apos;épreuves, connexion, code d&apos;accès) et les erreurs rencontrées,{" "}
            <strong>sans cookie</strong> et sans vous suivre d&apos;un jour à l&apos;autre : le prestataire de
            mesure ne reçoit qu&apos;un identifiant calculé à partir de votre adresse IP et de votre navigateur,
            renouvelé chaque jour. Si vous acceptez la mesure détaillée, il reçoit aussi vos interactions avec les
            pages (clics) et dépose des cookies ; pour un utilisateur connecté, la mesure est alors
            rattachée à son compte : son adresse électronique, son nom affiché, ses rôles, et s&apos;il est adhérent ou rattaché à une fiche lui sont transmis.
            Retirer ensuite votre accord arrête cette mesure détaillée. Ni ce retrait ni la suppression de votre compte n&apos;effacent ce qui a déjà été transmis :
            pour cela, exercez votre droit à l&apos;effacement (voir « Vos droits »). Les actions faites dans le
            back-office sont comptées par le serveur du site, rattachées à l&apos;identifiant du compte seulement si
            son titulaire a accepté la mesure détaillée ; sinon elles restent anonymes (voir « Cookies et stockage du
            navigateur »).
          </p>
        </>
      ),
    },
    {
      id: "finalite",
      title: "Pourquoi, et sur quelle base légale",
      content: (
        <>
          <p>
            Le site permet aux adhérents de suivre leurs résultats et ceux du club, de se situer dans le classement
            complet de chaque épreuve, et d&apos;animer la vie du club (saisons, bénévolat). Sans les autres
            participants, la place d&apos;un adhérent dans une épreuve n&apos;aurait pas de sens : c&apos;est pourquoi
            le classement complet est conservé.
          </p>
          <p>
            Ce traitement repose sur l&apos;<strong>intérêt légitime</strong> du club (article 6.1.f du règlement
            général sur la protection des données, le RGPD). Cela signifie que le club n&apos;a pas besoin de votre
            accord préalable, mais qu&apos;il doit vous informer, limiter ce qu&apos;il fait de vos données, et
            respecter votre droit de vous y opposer. Le club estime que vos intérêts ne prévalent pas sur le sien,
            pour cinq raisons :
          </p>
          <List>
            <li>ces résultats ont déjà été rendus publics par le chronométreur, dans le même but ;</li>
            <li>la liste des licenciés est déjà publiée par la fédération, et ne sert qu&apos;à compter ;</li>
            <li>
              le site est réservé aux adhérents, par un code d&apos;accès, et il est exclu des moteurs de recherche ;
            </li>
            <li>
              les jeunes des autres clubs sont anonymisés dès l&apos;import, avec les exceptions détaillées plus haut
              (« Les résultats des jeunes »), par exemple l&apos;homonyme d&apos;un licencié publié sans club ;
            </li>
            <li>aucune donnée n&apos;est vendue, cédée ni utilisée à des fins commerciales.</li>
          </List>
          <p>
            Les données de l&apos;école de triathlon reposent, elles, sur l&apos;adhésion au club (article 6.1.b du
            RGPD : ce qui est nécessaire à l&apos;exécution du contrat d&apos;adhésion) et sur la sécurité des jeunes
            encadrés. Les comptes et les signalements reposent sur l&apos;intérêt légitime du club à
            administrer son site et à le réserver à ses adhérents. La liste des adresses d&apos;adhérents repose sur l&apos;intérêt légitime du club à
            réserver le site à ses adhérents, à partir d&apos;adresses qu&apos;ils lui ont déjà confiées pour leur
            adhésion.
          </p>
        </>
      ),
    },
    {
      id: "conservation",
      title: "Combien de temps elles sont conservées",
      content: (
        <Table
          label="Durées de conservation"
          head={["Données", "Durée"]}
          rows={[
            ["Résultats d'épreuves", "Tant que le service existe (archive sportive du club), sauf opposition de votre part"],
            [
              "Liste des licenciés du club",
              "La saison en cours et la précédente ; ensuite, seuls sont gardés la saison et le rattachement à la fiche de résultats (le numéro de licence et le sexe sont effacés, le nom est celui de la fiche)",
            ],
            ["Liste des adresses d'adhérents", "La saison en cours et la précédente"],
            ["Signalements, adresse IP comprise", "12 mois après leur envoi"],
            ["Journal des actions d'administration", "12 mois"],
            [
              "Sauvegardes de la base de données",
              "21 jours : une donnée effacée (profil d'un jeune, compte, opposition…) y reste au plus ce temps. Si la base est restaurée depuis une sauvegarde, le club rejoue les effacements dont il a gardé la trace",
            ],
            [
              "Compte",
              "Jusqu'à sa suppression depuis la page Mon compte, ou 5 ans sans connexion ; un compte qui porte un rôle est gardé tant qu'il le porte",
            ],
            ["Session de connexion", "7 jours"],
            ["Mémorisation du code d'accès au site", "90 jours"],
            ["École de triathlon", "Durée de l'adhésion, plus une saison"],
            [
              "Notes de séance de l'école de triathlon",
              "Vidées quand la séance est antérieure au début de la saison précédente ; la séance reste",
            ],
            [
              "Mesure d'audience (PostHog)",
              "Événements : 1 an ; enregistrements de session : 30 jours (le site n'en produit pas aujourd'hui)",
            ],
            [
              "Demandes d'adhésion (prénom, nom, date de naissance ou téléphone, adresse e-mail)",
              "Supprimées à la validation ou à l'annulation ; 30 jours après un refus ; 6 mois sans décision. Elles servent à vérifier la demande et à recontacter la personne.",
            ],
          ]}
        />
      ),
    },
    {
      id: "destinataires",
      title: "Qui y a accès",
      content: (
        <>
          <p>
            Les résultats sont consultables par les adhérents du club, qui disposent du code d&apos;accès ou se
            connectent avec une adresse de la liste des adhérents ou un compte rattaché à leur fiche. Les
            saisies en attente, les dates de naissance et les signalements ne sont visibles que des bénévoles
            (adhérents ou non) et administrateurs habilités ; la liste des licenciés et celle des adresses
            d&apos;adhérents, que des administrateurs habilités ; les données de l&apos;école de triathlon, que des
            encadrants.
          </p>
          <p>Le club s&apos;appuie sur des prestataires techniques, qui n&apos;agissent que pour son compte :</p>
          <Table
            label="Prestataires techniques"
            head={["Prestataire", "Rôle", "Lieu des données"]}
            rows={[
              ["Vercel Inc.", "Hébergement du site", "États-Unis"],
              ["Render Services, Inc.", "Hébergement du serveur de données", "Francfort (Allemagne)"],
              ["Microsoft Ireland Operations Ltd (Azure)", "Base de données", "France"],
              ["Microsoft Ireland Operations Ltd (Entra External ID)", "Connexion par Google ou par code reçu par e-mail", "Europe"],
              ["Supabase Inc.", "Base de données de test, avant mise en ligne", "Non précisé par le prestataire"],
              ["GitHub, Inc.", "Connexion au back-office, mises à jour des résultats et nettoyages planifiés de la base", "États-Unis"],
              ["PostHog Inc.", "Mesure d'audience", "Union européenne"],
              [
                "OpenStreetMap Foundation",
                "Fond des cartes, chargé par votre navigateur : elle reçoit votre adresse IP quand une carte s'affiche",
                "Non précisé (fondation britannique)",
              ],
              [
                "Slack Technologies, LLC",
                "Messagerie du bureau : récapitulatif hebdomadaire des résultats, avec le prénom, le nom et la place des athlètes du club sur un podium (pour un relais, seuls sont nommés les équipiers que le site reconnaît au club, par une licence rattachée à leur fiche ou un résultat individuel compté pour le club), et le nombre d'éléments à traiter par le bureau, sans aucun nom",
                "Non précisé (société américaine)",
              ],
            ]}
          />
          <p>
            Certaines données sont donc traitées hors de l&apos;Union européenne, aux États-Unis. Ces transferts sont
            encadrés, selon le prestataire, par le cadre de protection des données entre l&apos;Union européenne et
            les États-Unis ou par les clauses contractuelles types de la Commission européenne.
          </p>
        </>
      ),
    },
    {
      id: "droits",
      title: "Vos droits et comment les exercer",
      content: (
        <>
          <p>Vous pouvez, à tout moment :</p>
          <List>
            <li>
              <strong>vous opposer</strong> à la présence de vos résultats sur le site, sauf motif impérieux que le
              club devra vous exposer : ils sont alors rendus anonymes (le temps et le rang restent dans le
              classement, sans votre nom, votre club ni votre catégorie) et votre fiche est supprimée. Pour que
              les imports suivants ne vous fassent pas réapparaître, le site garde une empreinte de votre nom et
              de votre prénom, jamais le nom lui-même ; les résultats publiés ensuite à ce nom arrivent anonymes.
              Vous êtes aussi retiré de la liste des licenciés du club, et ses relectures suivantes vous en écartent.
              Si votre compte est rattaché à votre fiche, vous pouvez exercer ce droit vous-même depuis la page Mon
              compte (« Anonymiser mes résultats »), sauf si votre nom est partagé avec une autre personne connue
              du club : écrivez alors au club ; seul le club peut ensuite lever l&apos;opposition ;
            </li>
            <li>
              <strong>accéder</strong> aux données qui vous concernent et en obtenir une copie dans un format
              réutilisable (<strong>portabilité</strong>). Si vous avez un compte, téléchargez-la vous-même depuis
              la page Mon compte (« Télécharger mes données (JSON) ») : une copie de ce que le site conserve à
              votre sujet (compte, connexions, demandes de rattachement, objectifs, réglages de la fiche publique, déclarations de bénévolat,
              séances de l&apos;école de triathlon encadrées, signalements et résultats de votre fiche), dans un fichier au format JSON, lisible par un logiciel.
              La liste des licenciés et la liste des adresses d&apos;adhérents ne figurent pas dans ce fichier :
              écrivez au club pour les obtenir. Le profil d&apos;un jeune de l&apos;école de triathlon n&apos;est lié à
              aucun compte : ses parents en demandent la copie au club (adresses ci-dessous), et un encadrant
              l&apos;exporte au format JSON (identité, contact d&apos;urgence, notes, journal, tests, groupes et présences
              de toutes les saisons), sans le nom des encadrants ni les notes de séance. Les passages de ces notes
              qui concernent le jeune se demandent de la même façon ;
            </li>
            <li>
              <strong>faire rectifier</strong> une donnée inexacte (un nom mal orthographié, un club erroné) ;
            </li>
            <li>
              <strong>demander l&apos;effacement</strong> de vos données, ou la <strong>limitation</strong> de leur
              utilisation le temps d&apos;examiner une contestation. Pour un jeune de l&apos;école de triathlon, un
              responsable supprime alors son profil (journal, tests, groupes et présences compris), ou un encadrant
              une entrée de son journal, sans attendre la fin de la durée de conservation. Les notes de séance, qui portent sur
              la séance entière, sont relues à part.
            </li>
          </List>
          <p>
            Pour cela, ouvrez le bouton rond de signalement (💬) en bas à droite de chaque page et choisissez
            « Retrait de mes données »,
            écrivez à <ContactEmail />, ou par courrier à Triathlon Club Nantais, 2 boulevard René Coty,
            44100 Nantes. Indiquez votre nom et votre prénom tels qu&apos;ils figurent dans les classements, et
            l&apos;épreuve concernée (nom et date) : cela suffit à retrouver vos résultats. Pour un compte, indiquez
            l&apos;adresse électronique avec laquelle vous vous connectez. Le club vous répond dans
            un délai d&apos;un mois.
          </p>
        </>
      ),
    },
    {
      id: "cnil",
      title: "Réclamation auprès de la CNIL",
      content: (
        <p>
          Si vous estimez que vos droits ne sont pas respectés, vous pouvez adresser une réclamation à la Commission
          nationale de l&apos;informatique et des libertés (CNIL), en ligne sur{" "}
          <ExternalLink href="https://www.cnil.fr/fr/plaintes">cnil.fr/fr/plaintes</ExternalLink> ou par courrier :
          CNIL, 3 place de Fontenoy, TSA 80715, 75334 Paris Cedex 07.
        </p>
      ),
    },
    {
      id: "cookies",
      title: "Cookies et stockage du navigateur",
      content: (
        <>
          <p>Le site dépose ou lit dans votre navigateur :</p>
          <Table
            label="Cookies et stockage du navigateur"
            head={["Nom", "Type", "À quoi il sert", "Durée"]}
            rows={[
              ["tcn_site_session", "cookie", "Mémoriser que vous avez saisi le code d'accès", "90 jours"],
              ["tcn_session", "cookie", "Maintenir votre connexion", "7 jours"],
              ["tcn_logged_in", "cookie", "Savoir qu'une connexion est ouverte", "7 jours au plus"],
              ["tcn_auth_state", "cookie", "Sécuriser la connexion", "10 minutes"],
              ["tcn_benevole_session", "cookie", "Mémoriser l'accès à l'espace bénévoles", "Jusqu'à la fermeture du navigateur"],
              [NAV_WIDTH_COOKIE, "cookie", "Retenir si le menu est déplié", "1 an"],
              ["tcn-athlete", "stockage local", "Retenir l'athlète que vous avez choisi comme « moi »", "Jusqu'à ce que vous le changiez"],
              [RETOUR_CONNEXION_KEY, "stockage de session", "Vous ramener à la bonne page après la connexion", "Jusqu'à la fermeture de l'onglet"],
              [ANALYTICS_CONSENT_KEY, "stockage local", "Retenir votre choix sur la mesure d'audience détaillée", "Choix valable 6 mois"],
              ["tcn_analytics_consent", "cookie", "Signaler votre accord au serveur du site, seulement si vous acceptez", "6 mois au plus"],
              ["__ph_opt_in_out_…", "stockage local", "Retenir votre choix côté PostHog, dès que vous acceptez ou refusez", "1 an"],
              ["ph_…", "cookie et stockage local", "Mesure d'audience détaillée (PostHog), seulement si vous l'acceptez", "1 an"],
            ]}
          />
          <p>
            Sur le site en ligne, les deux cookies de connexion portent le préfixe « __Host- »
            (par exemple « __Host-tcn_session »), qui interdit leur partage avec un autre site.
          </p>
          <p>
            Tous servent au fonctionnement du site ou à retenir votre choix, sauf les traceurs PostHog « ph_… »,
            qui ne sont déposés qu&apos;avec votre accord. Au bout de six mois, le site vous redemande votre choix.
            Vous pouvez aussi supprimer chacun de ces éléments depuis les réglages de votre navigateur ; supprimer
            ceux de connexion ou du code d&apos;accès vous demandera de vous reconnecter ou de saisir à nouveau le
            code.
          </p>
          <AnalyticsConsentSettings />
        </>
      ),
    },
    {
      id: "mises-a-jour",
      title: "Mises à jour de cette politique",
      content: (
        <p>
          Cette politique évolue avec le site ; sa date de dernière mise à jour figure en tête de page. Les règles
          d&apos;usage du site sont dans les{" "}
          <InternalLink href="/cgu">conditions d&apos;utilisation</InternalLink>.
        </p>
      ),
    },
  ],
};
