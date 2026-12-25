"""Dépendances FastAPI partagées."""
import logging
import time
from collections import deque
from collections.abc import Callable

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.client_address import rate_limit_key
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.exceptions import DomainError, TooManyRequestsError
from app.core.permissions import P, Permission
from app.core.time import utcnow
from app.models.user import User
from app.repositories import site_access_config_repository, volunteer_config_repository
from app.services import (
    large_import,
    membership,
    shared_password,
    site_access,
    volunteer_access,
)
from app.services.auth import authorization
from app.services.auth import session as session_service

logger = logging.getLogger(__name__)


class NotAuthenticatedError(DomainError):
    """Aucune session valide n'accompagne cette requête."""

    status_code = 401
    message = "Vous devez être connecté pour accéder à cette ressource."


class SiteAccessRequiredError(DomainError):
    """Le code d'accès au site manque, a expiré ou n'est pas encore posé (#509).

    401 comme la garde SSO, mais avec son propre `code` : confondus, un admin
    connecté sans cookie de site lisait « Session expirée » sur chaque écran
    d'administration (#877).
    """

    status_code = 401
    message = "Code d'accès au site requis."
    code = "site_access_required"


class InsufficientPermissionError(DomainError):
    """Session valide, pouvoir absent.

    Le message **ne nomme ni le pouvoir exigé, ni ceux portés** (FR-019) : un
    refus n'a pas à dresser la carte des droits pour qui insiste. Le diagnostic
    passe par le journal, côté serveur.
    """

    status_code = 403
    message = "Vous n'avez pas les droits nécessaires pour cette action."


class NotMemberError(DomainError):
    """Compte connecté mais pas adhérent : la demande de rattachement lui est fermée (#1785)."""

    status_code = 403
    message = "Réservé aux adhérents du club : demandez d'abord à rejoindre le club depuis Mon compte."


def current_user(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> User:
    """Utilisateur de la session portée par le cookie, ou 401.

    Passe par `services/auth/session.py` et **jamais** par un repository
    directement : c'est là que vit l'invariant à trois conditions (FR-013), et
    le court-circuiter le dupliquerait — c'est précisément ce que fait la PR
    #159, dont le router appelle `user_repository`.

    **Aucune route existante n'en dépend** : la protection des ressources
    d'administration relève de #115, et le site public reste intégralement
    ouvert (FR-035).
    """
    # Import différé : `api/v1/auth.py` importe cette fonction, et l'un des deux
    # doit céder. C'est aussi ce qui donne accès aux en-têtes sans cache sans en
    # recopier les valeurs — un 401 mis en cache empêcherait un connecté de voir
    # sa session (FR-018), et il sort du handler d'exception, hors de portée de
    # la dépendance de router.
    from app.api.v1.auth import NO_STORE_HEADERS, session_cookie_name

    token = request.cookies.get(session_cookie_name(settings))
    user = session_service.resolve(db, token)
    if user is None:
        raise NotAuthenticatedError(headers=NO_STORE_HEADERS)
    return user


def optional_user(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> User | None:
    """Utilisateur de la session portée par le cookie, ou `None` sans lever.

    **Seule différence avec `current_user`** : une session absente ou invalide
    rend `None` au lieu d'un 401. Nécessaire pour une route publique qui veut
    associer l'auteur connecté **si** une session existe, sans exiger d'en
    avoir une (#267, FR-001 et FR-005 de `specs/20260812-191428-bouton-
    signalement/spec.md`) — un cas que `current_user` seul ne couvre pas.
    """
    # Import différé : même raison que `current_user` ci-dessus.
    from app.api.v1.auth import session_cookie_name

    token = request.cookies.get(session_cookie_name(settings))
    return session_service.resolve(db, token)


def require_volunteer_access(
    request: Request,
    db: Session = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> User | None:
    """Garde de la page bénévoles (#271), mot de passe partagé, pas de RBAC.

    Rend l'utilisateur SSO admis par le pouvoir `benevole_access:manage` (#1272),
    sinon `None` quand l'accès vient du cookie : les écritures en tirent leur
    acteur (`volunteer_access.actor_user_id`). Lui faire saisir un secret qu'il
    peut lire et remplacer ne protégerait rien. Un pouvoir, jamais un rôle.

    Pour tout autre appelant, garde inchangée et **sans 403** : ne compose pas
    `require_permission`, ne porte aucune identité individuelle (research.md
    §D1 de #271, choix RGPD/CNIL). Fail-closed : configuration absente ou
    cookie absent/invalide rendent tous le même 401. La clé de vérification
    est `session_secret`, pas le mot de passe lui-même (research.md §D2 de
    `specs/20260815-173645-admin-mdp-benevoles/`).
    """
    if user is not None and authorization.has_permission(db, user, P.VOLUNTEER_ACCESS_MANAGE):
        return user
    if not has_volunteer_cookie(request, db):
        raise NotAuthenticatedError()
    return None


def is_volunteer(
    request: Request,
    db: Session = Depends(get_db),
    user: User | None = Depends(optional_user),
) -> bool:
    """L'appelant ouvrirait-il la page bénévoles ? Mêmes deux voies que
    `require_volunteer_access`, sans lever : une saisie en attente n'est lisible
    que de lui (#1519), sinon une seconde requête trahit une opposition (#1514)."""
    return (
        user is not None and authorization.has_permission(db, user, P.VOLUNTEER_ACCESS_MANAGE)
    ) or has_volunteer_cookie(request, db)


def has_volunteer_cookie(request: Request, db: Session) -> bool:
    """Le cookie bénévoles de cette requête est-il valide et non expiré (#1534) ?
    Faux sans configuration. Sans cookie, aucune lecture : `is_volunteer` garde
    les lectures publiques (#1519)."""
    cookie = request.cookies.get(volunteer_access.VOLUNTEER_SESSION_COOKIE)
    if not cookie:
        return False
    config = volunteer_config_repository.get_config(db)
    return config is not None and shared_password.verify_cookie(
        cookie,
        config.session_secret,
        max_age_seconds=volunteer_access.VOLUNTEER_SESSION_TTL_SECONDS,
    )


def require_site_access(
    request: Request, db: Session = Depends(get_db), settings: Settings = Depends(get_settings)
) -> None:
    """Garde transverse du site entier (#509) — mot de passe partagé, pas de
    RBAC. Distincte de `require_volunteer_access` : secret et cookie propres.
    Fail-closed : configuration absente, cookie absent/invalide/expiré
    rendent tous le même 401, distinct de celui de la garde SSO (#877).

    À défaut de cookie valide, une session d'un compte **adhérent** en dispense
    (#1322), y compris sans code configuré. Le cookie est éprouvé d'abord : il
    ne coûte que la lecture de la configuration, quand la session et le statut
    adhérent coûtent trois requêtes (revue de #1322). Le statut est dérivé à
    chaque requête : retirer l'adresse de la liste referme dès la suivante, ce
    qu'un cookie de site posé à la connexion (90 jours) ne permettrait pas. Un
    compte rattaché à sa fiche (#1325) reste adhérent tant qu'il n'est pas détaché.
    """
    config = site_access_config_repository.get_config(db, with_updated_by=False)
    cookie = request.cookies.get(site_access.SITE_SESSION_COOKIE)
    ttl_seconds = settings.site_access_session_ttl_days * 24 * 60 * 60
    if config is not None and shared_password.verify_cookie(
        cookie, config.session_secret, max_age_seconds=ttl_seconds
    ):
        return
    # Appel direct et non `Depends` : la session n'est lue que si le cookie manque.
    if membership.is_member(db, optional_user(request, db, settings), utcnow().date()):
        return
    raise SiteAccessRequiredError()


def require_member(user: User = Depends(current_user), db: Session = Depends(get_db)) -> User:
    """Session d'un compte adhérent (#1785), ou 403. Même statut que `require_site_access`."""
    if not membership.is_member(db, user, utcnow().date()):
        raise NotMemberError()
    return user


def import_caller(
    request: Request, db: Session = Depends(get_db), user: User | None = Depends(optional_user),
) -> large_import.Caller:
    """À qui compter un gros import (#2001) : le compte d'un adhérent, sinon l'adresse IP."""
    if membership.is_member(db, user, utcnow().date()):
        return large_import.Caller(f"user:{user.id}", member=True, signed_in=True)
    host = request.client.host if request.client else "unknown"
    return large_import.Caller(f"ip:{rate_limit_key(host)}", signed_in=user is not None)


# ── Plafond de débit par IP (#395, constats A04-2 et A07-1 de l'audit OWASP) ──
#
# Le garde SSRF de `core/http.py` ferme la **destination** d'une sortie HTTP,
# pas son **volume** ; le cache TTL de `services/cache.py` court-circuite le
# re-scraping d'une **même** épreuve, jamais le nombre d'épreuves distinctes
# demandées. Rien ne bornait donc ce qu'un appel public déclenche : jusqu'à ~26
# requêtes sortantes vers un même hôte tiers, puis plusieurs centaines de lignes
# écrites — et sur l'offre gratuite Render (un process, limiteur de threads AnyIO
# à 40, routes toutes `def`), quelques appels concurrents saturent le site.
#
# La clé est `request.client.host`, posée par `core/client_address.py` (#1533) à
# partir des seules entrées de `X-Forwarded-For` que la plateforme ajoute : sans
# ce préalable, tout plafond par IP se contournerait avec un en-tête forgé.
#
# Compteur **en mémoire du process**, à la différence du plafond de `/feedback`
# qui compte des lignes en base : il n'y a ici aucune table où compter, et en
# créer une ferait écrire la requête que le plafond doit justement empêcher.
#
# ponytail: compteur mono-process et fenêtre glissante en mémoire — exact tant
# que l'API tourne en un seul process (le cas sur Render). Le jour où elle scale
# horizontalement, chaque instance appliquera le plafond pour elle seule :
# passer alors à un compteur partagé (Redis). De même, le contrôle puis
# l'enregistrement ne sont pas atomiques : sous concurrence, quelques appels
# peuvent passer au-delà du plafond — sans conséquence pour un garde de volume.
_hits: dict[tuple[str, str], deque[float]] = {}

#: Fenêtre en secondes de chaque seau, retenue au passage : la purge en a besoin
#: pour ne pas juger un seau à l'aune de la fenêtre d'un autre.
_windows: dict[str, int] = {}

#: Au-delà, on purge les seaux dont la fenêtre est entièrement écoulée — un
#: attaquant qui fait tourner ses adresses ne fait pas croître la mémoire sans
#: fin. La purge n'efface aucun quota en cours.
_MAX_BUCKETS = 10_000

#: A07-1, faible : l'ouverture de parcours ne fait qu'une signature JWS, sans
#: écriture ni réseau. Le levier est mince, le plafond est donc large — et il
#: reste une constante, pas un réglage : personne n'a de raison de l'ajuster.
AUTHORIZE_RATE_LIMIT_MAX_PER_WINDOW = 30
AUTHORIZE_RATE_LIMIT_WINDOW_SECONDS = 3600

#: A04-3, moyen : un signalement de fournisseur suit un import qui a échoué, et
#: une saisie manuelle suit ce signalement — le plafond de scraping (10/h) borne
#: donc déjà le parcours légitime. Large pour la même raison qu'ailleurs : on
#: vise l'écriture en boucle, pas le membre qui saisit sa saison.
PUBLIC_WRITE_RATE_LIMIT_MAX_PER_WINDOW = 30
PUBLIC_WRITE_RATE_LIMIT_WINDOW_SECONDS = 3600

#: #509, et **son propre seau** depuis la revue de #513 : `POST /site-access/
#: session` partageait `public_write`, ce qui couplait la porte d'entrée du site
#: à la saisie manuelle de résultats — un membre qui saisissait sa saison ne
#: pouvait plus ouvrir de session, et un club derrière une seule IP NAT/CGNAT
#: épuisait les 30 tentatives collectivement.
#:
#: Plus large que les écritures publiques, et pour la raison inverse : c'est le
#: **premier** geste de chaque visiteur, plusieurs adhérents partagent une IP,
#: et une saisie au clavier se trompe. 60/heure laisse la place à un club
#: derrière un NAT tout en gardant le plafond qui compte : `hashlib.scrypt`
#: (~16 Mo, 50-100 ms CPU) tourne à chaque tentative, avant même de savoir si
#: le mot de passe est bon — c'est le levier de déni de service que ce seau
#: ferme. La force brute, elle, est bornée par le secret : hors sujet sur un
#: secret généré (144 bits), bornée par la longueur minimale d'un secret saisi
#: (`MIN_TYPED_PASSWORD_LENGTH`, #1020).
SITE_ACCESS_RATE_LIMIT_MAX_PER_WINDOW = 60
SITE_ACCESS_RATE_LIMIT_WINDOW_SECONDS = 3600

#: #1397, seau dédié : `POST /volunteer-actions` écrit une ligne en attente par
#: appel, mais n'est dans le geste d'aucune écriture de `public_write` (import
#: échoué, signalement, saisie manuelle). Partager ce seau couplerait la saisie
#: d'une saison à la déclaration d'un bénévolat, l'erreur corrigée en revue de
#: #513. Même largeur que `public_write` : un référent qui déclare les bénévoles
#: d'une épreuve en une soirée reste sous 30, une boucle non.
VOLUNTEER_ACTION_RATE_LIMIT_MAX_PER_WINDOW = 30
VOLUNTEER_ACTION_RATE_LIMIT_WINDOW_SECONDS = 3600

#: Borne haute des `page` : au-delà de l'entier SQLite, la requête lève une
#: `OverflowError` (500) au lieu d'une 422 (#1054). Large à dessein : une page
#: au-delà du total rend toujours une tranche vide, contrat publié.
MAX_PAGE = 1_000_000

#: #917, seau dédié pour la raison du seau `site_access`. Même scrypt par
#: tentative, route joignable sans le cookie du site (vrai anonyme), et ici la
#: force brute compte : l'admin peut poser un mot de passe humain de 8
#: caractères. Plus serré que la connexion au site : seule une poignée de
#: bénévoles se connecte, pas chaque visiteur.
VOLUNTEER_LOGIN_RATE_LIMIT_MAX_PER_WINDOW = 30
VOLUNTEER_LOGIN_RATE_LIMIT_WINDOW_SECONDS = 3600

#: #1168, rapports CSP : route anonyme qui n'écrit que des logs. Large, parce
#: que Firefox envoie un rapport par violation et qu'un club partage une IP ;
#: le plafond borne le volume de logs qu'un client peut provoquer, rien d'autre.
CSP_REPORT_RATE_LIMIT_MAX_PER_WINDOW = 120
CSP_REPORT_RATE_LIMIT_WINDOW_SECONDS = 3600

#: #1773, recherche d'un relais par nom d'équipe : lecture seule, mais sans index
#: utilisable et relancée à chaque recherche, d'où un seau à elle.
TEAM_SEARCH_RATE_LIMIT_MAX_PER_WINDOW = 120
TEAM_SEARCH_RATE_LIMIT_WINDOW_SECONDS = 3600


def reset_rate_limits() -> None:
    """Vide les compteurs. Réservé aux tests (fixture autouse de `conftest`)."""
    _hits.clear()
    _windows.clear()


def _enforce_rate_limit(
    request: Request, bucket: str, *, max_per_window: int, window_seconds: int
) -> None:
    if request.client is None:
        return
    ip = rate_limit_key(request.client.host)

    now = time.monotonic()
    _windows[bucket] = window_seconds
    if len(_hits) > _MAX_BUCKETS:
        # La fenêtre du seau purgé, jamais celle de l'appel en cours : un appel
        # sur un seau à fenêtre courte effacerait sinon le quota d'un seau à
        # fenêtre longue, ce que `_MAX_BUCKETS` promet précisément de ne pas faire.
        for key, seen in list(_hits.items()):
            window = _windows.get(key[0], window_seconds)
            if not seen or now - seen[-1] >= window:
                del _hits[key]

    seen = _hits.setdefault((bucket, ip), deque())
    while seen and now - seen[0] >= window_seconds:
        seen.popleft()

    if len(seen) >= max_per_window:
        logger.warning(
            "Rate limit reached on bucket %s for %s, key %s (%s %s)",
            bucket,
            request.client.host,
            ip,
            request.method,
            request.url.path,
        )
        retry_after = int(window_seconds - (now - seen[0])) + 1
        raise TooManyRequestsError(
            "Trop de demandes envoyées récemment, réessayez plus tard.",
            headers={"Retry-After": str(retry_after)},
        )

    seen.append(now)


def scrape_rate_limit(request: Request, settings: Settings = Depends(get_settings)) -> None:
    """Plafond des deux routes d'import d'épreuve — **un seul seau pour les deux**.

    `POST /scrape/event` et `POST /scrape/event/stream` déclenchent le même
    travail : deux compteurs distincts doubleraient le plafond réel pour qui
    alterne entre les deux.
    """
    _enforce_rate_limit(
        request,
        "scrape",
        max_per_window=settings.scrape_rate_limit_max_per_window,
        window_seconds=settings.scrape_rate_limit_window_seconds,
    )


def authorize_rate_limit(request: Request) -> None:
    """Plafond de `GET /auth/{provider}/authorize` (A07-1)."""
    _enforce_rate_limit(
        request,
        "authorize",
        max_per_window=AUTHORIZE_RATE_LIMIT_MAX_PER_WINDOW,
        window_seconds=AUTHORIZE_RATE_LIMIT_WINDOW_SECONDS,
    )


def callback_rate_limit(request: Request) -> None:
    """Plafond de `GET /auth/{provider}/callback`, qui appelle le fournisseur.

    Seau à part de `authorize`, mêmes bornes : un parcours légitime passe une
    fois par chacun.
    """
    _enforce_rate_limit(
        request,
        "callback",
        max_per_window=AUTHORIZE_RATE_LIMIT_MAX_PER_WINDOW,
        window_seconds=AUTHORIZE_RATE_LIMIT_WINDOW_SECONDS,
    )


def public_write_rate_limit(request: Request) -> None:
    """Plafond des deux écritures publiques non bornées (A04-3, #398).

    `POST /admin/pending-providers` et `POST /participations` écrivent en base
    sans session. Ce qui les protégeait — le `provider_hint` déduit pour l'une,
    la mise en quarantaine (`is_pending_validation`) pour l'autre — borne ce
    qu'un anonyme **publie**, jamais ce qu'il **écrit** : la base grossit quand
    même, et la fiche d'un athlète réel reste polluable. C'est ce volume-là
    qu'on borne, et lui seul : les deux routes restent ouvertes par choix
    (#267, #270), et `tests/test_auth/test_public_routes_still_open.py` les
    nomme comme telles.

    **Un seul seau pour les deux** : elles se suivent dans le même geste — un
    import qui échoue déclenche le signalement du fournisseur, puis la saisie
    manuelle qu'il propose. Deux compteurs distincts n'ajouteraient qu'un
    plafond à contourner par alternance.

    Constante plutôt que réglage : à la différence du plafond de scraping,
    aucune de ces deux routes n'appelle le réseau ni ne sature un process —
    leur coût est une ligne en base. Personne n'a de raison de l'ajuster à
    chaud.
    """
    _enforce_rate_limit(
        request,
        "public_write",
        max_per_window=PUBLIC_WRITE_RATE_LIMIT_MAX_PER_WINDOW,
        window_seconds=PUBLIC_WRITE_RATE_LIMIT_WINDOW_SECONDS,
    )


def site_access_rate_limit(request: Request) -> None:
    """Plafond de `POST /site-access/session` (#509) — **seau dédié**.

    Séparé de `public_write` en revue de #513 : voir
    `SITE_ACCESS_RATE_LIMIT_MAX_PER_WINDOW` pour ce que le partage cassait.
    Lit la constante par le module et non par sa valeur importée, pour que le
    `monkeypatch` des tests porte (patron de `public_write_rate_limit`).
    """
    _enforce_rate_limit(
        request,
        "site_access",
        max_per_window=SITE_ACCESS_RATE_LIMIT_MAX_PER_WINDOW,
        window_seconds=SITE_ACCESS_RATE_LIMIT_WINDOW_SECONDS,
    )


def volunteer_action_rate_limit(request: Request) -> None:
    """Plafond de `POST /volunteer-actions` (#1397), **seau dédié**."""
    _enforce_rate_limit(
        request,
        "volunteer_action",
        max_per_window=VOLUNTEER_ACTION_RATE_LIMIT_MAX_PER_WINDOW,
        window_seconds=VOLUNTEER_ACTION_RATE_LIMIT_WINDOW_SECONDS,
    )


def team_search_rate_limit(request: Request) -> None:
    """Plafond de `GET /auth/me/team-results` (#1773), **seau dédié**."""
    _enforce_rate_limit(
        request,
        "team_search",
        max_per_window=TEAM_SEARCH_RATE_LIMIT_MAX_PER_WINDOW,
        window_seconds=TEAM_SEARCH_RATE_LIMIT_WINDOW_SECONDS,
    )


def csp_report_rate_limit(request: Request) -> None:
    """Plafond de `POST /csp-reports` (#1168), **seau dédié**."""
    _enforce_rate_limit(
        request,
        "csp_report",
        max_per_window=CSP_REPORT_RATE_LIMIT_MAX_PER_WINDOW,
        window_seconds=CSP_REPORT_RATE_LIMIT_WINDOW_SECONDS,
    )


def volunteer_login_rate_limit(request: Request) -> None:
    """Plafond de `POST /benevoles/session` (#917), **seau dédié**."""
    _enforce_rate_limit(
        request,
        "benevole_login",
        max_per_window=VOLUNTEER_LOGIN_RATE_LIMIT_MAX_PER_WINDOW,
        window_seconds=VOLUNTEER_LOGIN_RATE_LIMIT_WINDOW_SECONDS,
    )


def require_permission(*codes: Permission | str) -> Callable[..., User]:
    """Fabrique la garde d'une ressource. **Nomme un pouvoir, jamais un rôle** (FR-017).

    Elle **compose `current_user`**, et c'est ce qui rend l'ordre 401-avant-403
    structurel plutôt que défensif : une requête sans session n'atteint jamais le
    contrôle de pouvoir, il n'y a donc aucun chemin où l'ordre pourrait
    s'inverser par inadvertance.

    Se pose **route par route** (FR-018). Jamais en `dependencies=` de router ni
    d'application : `POST /admin/pending-providers` est le signalement anonyme du
    site public, et une garde de préfixe le supprimerait sans que rien ne le
    nomme.

    Plusieurs codes : l'un d'eux suffit (#1953).

    Passer `P.X` plutôt qu'une chaîne n'est pas du confort :
    `require_permission("pending_providres")` refuserait tout le monde, en
    silence. `tests/test_permissions_catalogue.py` tient les deux bouts par AST.
    """

    def guard(
        request: Request,
        user: User = Depends(current_user),
        db: Session = Depends(get_db),
    ) -> User:
        if any(authorization.has_permission(db, user, code) for code in codes):
            return user
        # FR-034 — sans cette trace, un refus n'est diagnosticable par personne :
        # le message rendu, lui, tait délibérément le pouvoir exigé. En anglais
        # (couche technique invisible), et sans jeton ni secret (FR-035).
        logger.warning(
            "Access denied: user %s lacks %s for %s %s",
            user.id,
            " or ".join(map(str, codes)),
            request.method,
            request.url.path,
        )
        raise InsufficientPermissionError()

    return guard
