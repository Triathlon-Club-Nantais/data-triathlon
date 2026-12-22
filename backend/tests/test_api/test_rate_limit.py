"""Plafond de débit par IP sur les routes publiques coûteuses (#395).

Constats A04-2 et A07-1 de l'audit OWASP. Le garde SSRF de `core/http.py` ferme
la **destination**, jamais le **volume** ; le cache TTL de `services/cache.py`
limite le re-scraping d'une **même** épreuve, jamais le nombre d'épreuves
distinctes demandées. Ce plafond est le seul qui borne le volume.

Le plafond n'a de sens que parce que la chaîne d'IP est fixée (#393, #1533) :
c'est l'entrée de `X-Forwarded-For` posée par Cloudflare, la troisième en
partant de la droite, qui fait foi, et non celle que l'appelant choisit.
"""

from datetime import date

import pytest

from app.api import deps
from app.core.config import get_settings
from app.scrapers.base import FanoutTrace, ScrapedResult
from app.services.auth import flow
from app.services.auth.errors import LoginError

_SCRAPE = "/api/v1/scrape/event"


def _via_platform(ip: str) -> dict[str, str]:
    """`X-Forwarded-For` tel que Cloudflare puis Render le livrent (#1533)."""
    return {"X-Forwarded-For": f"{ip}, 172.71.119.62, 10.28.198.73"}


_STREAM = "/api/v1/scrape/event/stream"
_URL = {"url": "https://www.klikego.com/x"}


@pytest.fixture
def scraper_muet(monkeypatch):
    """Neutralise le réseau : le plafond se mesure sur le nombre d'appels."""
    from app.services import import_dispatch

    monkeypatch.setattr(
        import_dispatch,
        "registry_scrape_event_all",
        lambda url, **kwargs: (
            [
                ScrapedResult(
                    source_url="http://detail",
                    provider="klikego",
                    athlete_name="DUPONT",
                    athlete_firstname="Jean",
                    bib_number="1",
                    event_name="Triathlon de Nantes",
                    event_date=date(2026, 5, 16),
                    event_type="triathlon-m",
                    total_time="01:59:00",
                )
            ],
            FanoutTrace(heats_enumerated=1),
        ),
    )


def test_scrape_au_dela_du_plafond_rend_429(client, monkeypatch, scraper_muet):
    monkeypatch.setattr(get_settings(), "scrape_rate_limit_max_per_window", 2)

    assert client.post(_SCRAPE, json=_URL).status_code == 200
    assert client.post(_SCRAPE, json=_URL).status_code == 200
    refus = client.post(_SCRAPE, json=_URL)

    assert refus.status_code == 429
    # `Retry-After` dit quand réessayer : sans lui, un client légitime bloqué
    # n'a que le tâtonnement.
    assert int(refus.headers["Retry-After"]) > 0


def test_le_sse_partage_le_plafond_de_la_route_bloquante(client, monkeypatch, scraper_muet):
    """Un seul seau pour les deux routes : elles déclenchent le même travail.

    Deux compteurs distincts doubleraient le plafond réel pour qui alterne.
    """
    monkeypatch.setattr(get_settings(), "scrape_rate_limit_max_per_window", 1)

    assert client.post(_SCRAPE, json=_URL).status_code == 200
    assert client.post(_STREAM, json=_URL).status_code == 429


def test_le_plafond_est_par_ip(client, monkeypatch, scraper_muet):
    monkeypatch.setattr(get_settings(), "scrape_rate_limit_max_per_window", 1)

    def envoi(ip: str):
        return client.post(_SCRAPE, json=_URL, headers=_via_platform(ip))

    assert envoi("203.0.113.7").status_code == 200
    assert envoi("203.0.113.8").status_code == 200
    assert envoi("203.0.113.7").status_code == 429


def test_une_rotation_dans_un_meme_64_ne_contourne_pas_le_plafond(
    client, monkeypatch, scraper_muet
):
    """#1552 : un /64 change d'adresse source à chaque requête, il compte pour un."""
    monkeypatch.setattr(get_settings(), "scrape_rate_limit_max_per_window", 1)

    def envoi(ip: str):
        return client.post(_SCRAPE, json=_URL, headers=_via_platform(ip))

    assert envoi("2001:db8:1:2::1").status_code == 200
    assert envoi("2001:db8:1:3::1").status_code == 200
    assert envoi("2001:db8:1:2::2").status_code == 429


def test_l_ip_usurpee_ne_contourne_pas_le_plafond(client, monkeypatch, scraper_muet):
    """#1533 : ce que l'appelant écrit en tête de l'en-tête ne compte pas."""
    monkeypatch.setattr(get_settings(), "scrape_rate_limit_max_per_window", 1)

    def envoi(usurpee: str):
        return client.post(_SCRAPE, json=_URL, headers=_via_platform(f"{usurpee},203.0.113.7"))

    assert envoi("198.51.100.1").status_code == 200
    assert envoi("198.51.100.2").status_code == 429


def test_l_ouverture_de_parcours_est_plafonnee(client, monkeypatch):
    """A07-1 : `GET /auth/{provider}/authorize` est publique et sans plafond.

    Le statut des appels sous le plafond n'a pas d'importance ici (503 sur une
    installation de test sans secrets) : ce qui se vérifie, c'est que le refus
    de débit arrive, et qu'il arrive **avant** le corps de la route.
    """
    monkeypatch.setattr(deps, "AUTHORIZE_RATE_LIMIT_MAX_PER_WINDOW", 1)

    assert client.get("/api/v1/auth/github/authorize").status_code != 429
    assert client.get("/api/v1/auth/github/authorize").status_code == 429


def test_callback_over_the_limit_redirects_without_calling_the_provider(client, monkeypatch):
    monkeypatch.setattr(deps, "AUTHORIZE_RATE_LIMIT_MAX_PER_WINDOW", 1)
    calls = []

    def complete_login(*args, **kwargs):
        calls.append(1)
        raise LoginError("state_mismatch")

    monkeypatch.setattr(flow, "complete_login", complete_login)
    url = "/api/v1/auth/github/callback?code=c&state=s"

    first = client.get(url, follow_redirects=False)
    second = client.get(url, follow_redirects=False)

    assert "state_mismatch" in first.headers["location"]
    assert second.is_redirect
    assert "provider_unavailable" in second.headers["location"]
    assert len(calls) == 1


def test_le_sse_trace_qui_l_appelle(client, caplog, monkeypatch):
    """Le SSE ne prenait même pas `optional_user` : aucune trace de l'appelant."""
    from app.services import import_service

    monkeypatch.setattr(
        import_service,
        "iter_import_event",
        lambda db, url, settings, force=False, persist=True, **kwargs: iter(
            [{"phase": "done", "imported": 0, "total": 0}]
        ),
    )

    with caplog.at_level("INFO", logger="app.api.v1.scrape"):
        with client.stream("POST", _STREAM, json=_URL) as resp:
            assert resp.status_code == 200
            "".join(resp.iter_text())

    assert any("SSE import requested" in record.message for record in caplog.records)


# ── Écritures publiques (#398, constat A04-3) ─────────────────────────────────

_SIGNALEMENT = "/api/v1/admin/pending-providers"
_PARTICIPATIONS = "/api/v1/participations"
_RESULTAT = {
    "provider": "manuel",
    "athlete_name": "DUPONT",
    "athlete_firstname": "Jean",
    "event_name": "Triathlon de Nantes",
    "event_date": "2026-05-16",
    "event_type": "triathlon-m",
    "bib_number": "1",
    "total_time": "01:59:00",
}


def test_les_deux_ecritures_publiques_partagent_un_plafond(client, monkeypatch):
    """A04-3 : la quarantaine borne ce qui est **publié**, jamais ce qui est écrit.

    Un seul seau pour les deux routes : elles se suivent dans le même geste
    (import échoué → signalement → saisie manuelle), et deux compteurs
    n'ajouteraient qu'un plafond à contourner par alternance.
    """
    monkeypatch.setattr(deps, "PUBLIC_WRITE_RATE_LIMIT_MAX_PER_WINDOW", 2)

    assert client.post(_SIGNALEMENT, json={"url": "https://newchrono.fr/a"}).status_code == 201
    assert client.post(_PARTICIPATIONS, json=_RESULTAT).status_code == 201

    refus = client.post(_PARTICIPATIONS, json=_RESULTAT)
    assert refus.status_code == 429
    assert int(refus.headers["Retry-After"]) > 0
    assert client.post(_SIGNALEMENT, json={"url": "https://newchrono.fr/b"}).status_code == 429


def test_le_plafond_des_ecritures_publiques_est_par_ip(client, monkeypatch):
    monkeypatch.setattr(deps, "PUBLIC_WRITE_RATE_LIMIT_MAX_PER_WINDOW", 1)

    def envoi(ip: str, bib: str):
        # Dossard distinct : deux résultats identiques rendraient 409, et le
        # test ne dirait plus rien du plafond.
        return client.post(
            _PARTICIPATIONS, json={**_RESULTAT, "bib_number": bib}, headers=_via_platform(ip)
        )

    assert envoi("203.0.113.7", "1").status_code == 201
    assert envoi("203.0.113.8", "2").status_code == 201
    assert envoi("203.0.113.7", "3").status_code == 429


@pytest.mark.parametrize(
    "url",
    [
        "x" * 5000,  # aucune longueur maximale avant #398, colonne TEXT en face
        "javascript:alert(1)",
        "pas une url",
        "",
    ],
)
def test_le_signalement_refuse_ce_qui_n_est_pas_une_url_http(client, url):
    """La route reste **publique** — c'est la forme du corps qu'on borne, pas l'accès."""
    assert client.post(_SIGNALEMENT, json={"url": url}).status_code == 422


_SESSION_SITE = "/api/v1/site-access/session"


def test_la_connexion_au_site_est_plafonnee(client, monkeypatch):
    """#509, § Plafond de débit : cette route déclenche `hashlib.scrypt`
    (~16 Mo, 50-100 ms CPU) avant même de savoir si le mot de passe est bon.
    Sans plafond, c'est un levier de déni de service **et** de force brute.
    """
    monkeypatch.setattr(deps, "SITE_ACCESS_RATE_LIMIT_MAX_PER_WINDOW", 2)

    assert client.post(_SESSION_SITE, json={"password": "faux-1"}).status_code == 401
    assert client.post(_SESSION_SITE, json={"password": "faux-2"}).status_code == 401

    refus = client.post(_SESSION_SITE, json={"password": "faux-3"})
    assert refus.status_code == 429
    assert int(refus.headers["Retry-After"]) > 0


def test_le_plafond_de_la_connexion_au_site_est_par_ip(client, monkeypatch):
    monkeypatch.setattr(deps, "SITE_ACCESS_RATE_LIMIT_MAX_PER_WINDOW", 1)

    def envoi(ip: str):
        return client.post(_SESSION_SITE, json={"password": "faux"}, headers=_via_platform(ip))

    assert envoi("203.0.113.7").status_code == 401
    assert envoi("203.0.113.8").status_code == 401
    assert envoi("203.0.113.7").status_code == 429


def test_la_connexion_au_site_ne_partage_pas_le_seau_des_ecritures_publiques(client, monkeypatch):
    """Relevé en revue de #513 : partager `public_write` couplait la **porte
    d'entrée** du site à la saisie manuelle de résultats.

    Un membre qui saisit sa saison (30 participations en une heure) ne pouvait
    plus ouvrir de session ; un club derrière une seule IP NAT/CGNAT épuisait
    les 30 tentatives collectivement. Les deux gestes n'ont ni le même volume
    légitime, ni la même fréquence : deux seaux, chacun dimensionné pour le sien.
    """
    monkeypatch.setattr(deps, "PUBLIC_WRITE_RATE_LIMIT_MAX_PER_WINDOW", 1)
    monkeypatch.setattr(deps, "SITE_ACCESS_RATE_LIMIT_MAX_PER_WINDOW", 1)

    # Le seau des écritures publiques est épuisé…
    assert client.post(_SIGNALEMENT, json={"url": "https://newchrono.fr/c"}).status_code == 201
    assert client.post(_SIGNALEMENT, json={"url": "https://newchrono.fr/d"}).status_code == 429

    # …la connexion au site garde le sien, et réciproquement.
    assert client.post(_SESSION_SITE, json={"password": "faux"}).status_code == 401
    assert client.post(_SESSION_SITE, json={"password": "faux"}).status_code == 429
    assert client.post(_PARTICIPATIONS, json=_RESULTAT).status_code == 429


def test_le_plafond_de_connexion_est_plus_large_que_celui_des_ecritures(client):
    """Le dimensionnement fait partie du correctif, pas seulement la séparation :
    ouvrir une session est le **premier** geste de chaque visiteur, et plusieurs
    adhérents partagent une IP — le plafond doit tenir un club derrière un NAT,
    là où une écriture publique reste un geste rare et individuel.
    """
    assert deps.SITE_ACCESS_RATE_LIMIT_MAX_PER_WINDOW > deps.PUBLIC_WRITE_RATE_LIMIT_MAX_PER_WINDOW


_SESSION_BENEVOLES = "/api/v1/benevoles/session"


def test_la_connexion_benevoles_est_plafonnee(client, monkeypatch):
    """#917 : même coût scrypt que la connexion au site, route joignable sans
    le cookie du site, et mot de passe possiblement humain (8 caractères)."""
    monkeypatch.setattr(deps, "VOLUNTEER_LOGIN_RATE_LIMIT_MAX_PER_WINDOW", 2)

    assert client.post(_SESSION_BENEVOLES, json={"password": "faux-1"}).status_code == 401
    assert client.post(_SESSION_BENEVOLES, json={"password": "faux-2"}).status_code == 401

    refus = client.post(_SESSION_BENEVOLES, json={"password": "faux-3"})
    assert refus.status_code == 429
    assert int(refus.headers["Retry-After"]) > 0


def test_la_connexion_benevoles_a_son_propre_seau(client, monkeypatch):
    monkeypatch.setattr(deps, "SITE_ACCESS_RATE_LIMIT_MAX_PER_WINDOW", 1)
    monkeypatch.setattr(deps, "VOLUNTEER_LOGIN_RATE_LIMIT_MAX_PER_WINDOW", 1)

    assert client.post(_SESSION_SITE, json={"password": "faux"}).status_code == 401
    assert client.post(_SESSION_SITE, json={"password": "faux"}).status_code == 429
    assert client.post(_SESSION_BENEVOLES, json={"password": "faux"}).status_code == 401
    assert client.post(_SESSION_BENEVOLES, json={"password": "faux"}).status_code == 429


def test_la_remise_a_zero_des_compteurs_couvre_le_seau_benevoles(client, monkeypatch):
    """La fixture autouse `_compteurs_de_debit_vierges` passe par `reset_rate_limits`."""
    monkeypatch.setattr(deps, "VOLUNTEER_LOGIN_RATE_LIMIT_MAX_PER_WINDOW", 1)
    assert client.post(_SESSION_BENEVOLES, json={"password": "faux"}).status_code == 401
    assert client.post(_SESSION_BENEVOLES, json={"password": "faux"}).status_code == 429

    deps.reset_rate_limits()

    assert client.post(_SESSION_BENEVOLES, json={"password": "faux"}).status_code == 401


def test_la_connexion_benevoles_refuse_un_mot_de_passe_trop_long(client):
    from app.schemas.site_access import MAX_PASSWORD_LENGTH

    reponse = client.post(_SESSION_BENEVOLES, json={"password": "x" * (MAX_PASSWORD_LENGTH + 1)})
    assert reponse.status_code == 422


def test_la_purge_des_seaux_n_efface_pas_le_quota_d_une_autre_fenetre(monkeypatch):
    """Point 2 de #566 : la purge appliquait la fenêtre de l'appel en cours.

    Un appel sur un seau à fenêtre courte balayait donc les seaux à fenêtre
    longue dont le dernier passage était plus vieux que *sa* fenêtre à lui —
    ce que le commentaire d'en-tête de `_MAX_BUCKETS` promet de ne pas faire.
    Inoffensif tant que les quatre fenêtres valent 3600 s, silencieux le jour
    où l'une d'elles change.
    """
    import time
    from collections import deque
    from types import SimpleNamespace

    deps.reset_rate_limits()
    monkeypatch.setattr(deps, "_MAX_BUCKETS", 1)

    long_seau = ("long", "203.0.113.7")
    deps._enforce_rate_limit(
        SimpleNamespace(client=SimpleNamespace(host="203.0.113.7")),
        "long",
        max_per_window=10,
        window_seconds=3600,
    )
    # Dernier passage il y a 10 s : hors de la fenêtre courte, dans la longue.
    deps._hits[long_seau] = deque([time.monotonic() - 10])
    deps._hits[("remplissage", "198.51.100.1")] = deque([time.monotonic() - 10])

    deps._enforce_rate_limit(
        SimpleNamespace(client=SimpleNamespace(host="203.0.113.9")),
        "court",
        max_per_window=10,
        window_seconds=1,
    )

    assert long_seau in deps._hits


_VOLUNTEER_ACTION = "/api/v1/volunteer-actions"


def _volunteer_action_body(db_session) -> dict:
    from app.repositories import athlete_repository

    athlete = athlete_repository.get_or_create(db_session, nom="MARTIN", prenom="Léa", club="TCN")
    db_session.commit()
    return {"athlete_id": athlete.id, "title": "Ravitaillement", "description": "Poste eau km 15."}


def test_volunteer_action_is_rate_limited(client, db_session, monkeypatch):
    """#1397 : chaque appel écrit une déclaration en attente, avec pour seule
    garde en amont le mot de passe partagé du site. Sans plafond, quiconque le
    détient remplit la file d'attente admin en boucle."""
    monkeypatch.setattr(deps, "VOLUNTEER_ACTION_RATE_LIMIT_MAX_PER_WINDOW", 2)
    body = _volunteer_action_body(db_session)

    assert client.post(_VOLUNTEER_ACTION, json=body).status_code == 201
    assert client.post(_VOLUNTEER_ACTION, json=body).status_code == 201

    refusal = client.post(_VOLUNTEER_ACTION, json=body)
    assert refusal.status_code == 429
    assert int(refusal.headers["Retry-After"]) > 0
    assert "réessayez plus tard" in refusal.text


def test_volunteer_action_has_its_own_bucket(client, db_session, monkeypatch):
    """Elle n'est dans le geste d'aucune écriture publique (import échoué,
    signalement, saisie manuelle) : partager `public_write` couplerait la
    saisie d'une saison à la déclaration d'un bénévolat, l'erreur de #513."""
    monkeypatch.setattr(deps, "PUBLIC_WRITE_RATE_LIMIT_MAX_PER_WINDOW", 1)
    monkeypatch.setattr(deps, "VOLUNTEER_ACTION_RATE_LIMIT_MAX_PER_WINDOW", 1)
    body = _volunteer_action_body(db_session)

    assert client.post(_PARTICIPATIONS, json=_RESULTAT).status_code == 201
    assert client.post(_PARTICIPATIONS, json=_RESULTAT).status_code == 429

    assert client.post(_VOLUNTEER_ACTION, json=body).status_code == 201
    assert client.post(_VOLUNTEER_ACTION, json=body).status_code == 429
