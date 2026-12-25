"""Récap Slack hebdomadaire des résultats TCN (#1363, #1892)."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

import httpx
from sqlalchemy.orm import Session

from app.core import http
from app.core.gender import is_gender_podium
from app.core.youth import is_family_duo, is_youth, is_youth_birth_year
from app.repositories import (
    athlete_repository,
    club_stats_repository,
    course_repository,
    participation_repository,
)
from app.scrapers.base import STATUS_FINISHER
from app.services import admin_badge_counts
from app.services.club_service import best_rank
from app.services.opposition_service import TEAMMATE_SEPARATOR, is_anonymous

#: Au-delà, une épreuve importée relève d'un rattrapage d'historique, pas d'une nouvelle de la semaine.
_LATE_IMPORT_LIMIT = timedelta(days=60)

_MEDALS = {1: "🥇", 2: "🥈", 3: "🥉"}
_SCOPE_LABELS = {"overall": "scratch", "gender": "classement par sexe", "category": "catégorie"}
#: Clé de `admin_badge_counts` : libellé et écran, comme dans `nav.config.ts`.
_QUEUES = {
    "providers": ("Fournisseurs en attente", "/admin/fournisseurs"),
    "duplicates": ("Doublons suspects", "/admin/doublons"),
    "identities": ("Identités des athlètes", "/admin/identites"),
    "quality": ("Revalidation qualité", "/admin/quality"),
    "feedback": ("Retours utilisateurs", "/admin/retours-utilisateurs"),
    "member_requests": ("Demandes d'adhésion", "/admin/adresses-adherents"),
    "claims": ("Rattachements de fiche", "/admin/rattachements"),
    "members": ("Licenciés du club", "/admin/membres"),
    "volunteer": ("Crédits bénévoles", "/encadrement/benevolat"),
    "validation": ("Validation des épreuves", "/benevoles"),
}


@dataclass(frozen=True)
class DigestPodium:
    name: str
    rank: int
    scope: str


@dataclass(frozen=True)
class DigestCourse:
    course_id: int
    name: str
    finishers: int
    podiums: list[DigestPodium]
    #: Date de l'épreuve, seulement si elle précède la semaine annoncée.
    earlier_date: date | None = None


def week_before(day: date) -> tuple[date, date]:
    """La semaine du lundi au dimanche qui précède celle de `day` : une relance tardive du lundi vise la même."""
    monday = day - timedelta(days=day.weekday())
    return monday - timedelta(days=7), monday - timedelta(days=1)


def collect(db: Session, start: date, end: date) -> list[DigestCourse]:
    """Les épreuves TCN courues ou importées dans la semaine (#2129).

    La plus tardive des deux dates désigne la semaine : chaque épreuve n'est annoncée qu'une fois."""
    recent = course_repository.list_all(
        db, club_only=True, date_from=start - _LATE_IMPORT_LIMIT, date_to=end, page_size=500, hide_pending_only=True
    )
    courses = [course for course in recent if start <= max(course.event_date, course.created_at.date()) <= end]
    rows_by_course = defaultdict(list)
    rows = club_stats_repository.weekend_digest_rows(db, [course.id for course in courses])
    teams = participation_repository.teammate_identities(db, [row.id for row in rows])
    for row in rows:
        rows_by_course[row.course_id].append(row)
    members = athlete_repository.member_record_ids(
        db,
        {row.athlete_id for row in rows} | {athlete_id for team in teams.values() for *_, athlete_id in team},
        individual_only=True,
    )

    digest = []
    for course in sorted(courses, key=lambda course: (course.event_date, course.name)):
        finishers = 0
        podiums = []
        for row in rows_by_course[course.id]:
            if row.status.lower() == STATUS_FINISHER and row.rank_overall is not None:
                finishers += 1
            best = best_rank({
                "overall": row.rank_overall,
                "gender": row.rank_gender if is_gender_podium(row.rank_gender, row.gender) else None,
                "category": row.rank_category,
            })
            # Opposition (#1172) et jeunes : comptés, jamais nommés.
            if best is None:
                continue
            year = course.event_date.year
            relay = row.is_relay or course.is_relay
            # Id `None` : un résultat individuel du club est nommé sans vérification.
            carrier = row.athlete_id if relay else None
            team = teams.get(row.id) or [(row.prenom, row.nom, row.birth_date, carrier)]
            named = [
                (athlete_id, name)
                for first_name, last_name, born, athlete_id in team
                if not is_anonymous(None, name := f"{first_name} {last_name}".strip())
                and not (born and is_youth_birth_year(born.year, year))
            ]
            # « MIX » est une équipe mixte, pas « MI » (minime), et ne dit rien de l'âge (#2133).
            category = "" if (row.category or "").strip().upper() == "MIX" else row.category
            if not named or is_youth(course.name, category, event_year=year):
                continue
            # L'opposition du porteur vide la catégorie (#1172) : sans elle, on ne peut plus
            # juger si un équipier est un jeune, donc le podium sort sans aucun nom.
            removed = len(named) < len(team) or is_anonymous(row.prenom, row.nom)
            if is_family_duo(course.name) or (removed and not category):
                named = []
            scope, rank = best
            # Une fiche peut être un libellé d'équipe, même sur une ligne non marquée relais.
            names = [
                name
                for athlete_id, name in named
                if (athlete_id is None or athlete_id in members) and "," not in name
                and not TEAMMATE_SEPARATOR.search(name)
            ]
            podiums.append(DigestPodium(", ".join(names), rank, scope))
        podiums.sort(key=lambda podium: (podium.rank, podium.name))
        earlier_date = course.event_date if course.event_date < start else None
        digest.append(DigestCourse(course.id, course.name, finishers, podiums, earlier_date))
    return digest


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def render(courses: list[DigestCourse], *, start: date, end: date, base_url: str) -> str:
    lines = [f"*Résultats TCN du {start:%d/%m} au {end:%d/%m/%Y}*"]
    for course in courses:
        name = _escape(course.name)
        title = f"<{base_url}/courses/{course.course_id}|{name}>" if base_url else name
        if course.earlier_date:
            title += f" ({course.earlier_date:%d/%m/%Y})"
        plural = "s" if course.finishers > 1 else ""
        lines.append(f"• {title} : {course.finishers} TCN classé{plural}")
        lines.extend(
            f"    {_MEDALS[podium.rank]} {_escape(podium.name) or 'relais'} ({_SCOPE_LABELS[podium.scope]})"
            for podium in course.podiums
        )
    return "\n".join(lines)


def render_queues(counts: dict[str, int], *, base_url: str) -> str | None:
    """La ligne « À traiter » : les files non vides, en nombres seulement."""
    queues = [
        f"{f'<{base_url}{path}|{label}>' if base_url else label} ({counts[key]})"
        for key, (label, path) in _QUEUES.items()
        if counts.get(key)
    ]
    return f"*À traiter* : {' · '.join(queues)}" if queues else None


class DigestDeliveryError(Exception):
    """Le message nomme la cause, jamais l'URL du webhook (c'est un secret)."""


def build(db: Session, day: date, *, base_url: str) -> str | None:
    start, end = week_before(day)
    courses = collect(db, start, end)
    board = render(courses, start=start, end=end, base_url=base_url) if courses else None
    queues = render_queues(admin_badge_counts.all_counts(db), base_url=base_url)
    return "\n\n".join(part for part in (board, queues) if part) or None


def send(text: str, webhook_url: str, *, transport: httpx.BaseTransport | None = None) -> None:
    try:
        with http.client(transport=transport) as client:
            response = client.post(webhook_url, json={"text": text}, timeout=10)
    except httpx.HTTPError as error:
        raise DigestDeliveryError(f"Slack injoignable ({type(error).__name__}).") from None
    if response.status_code >= 400:
        raise DigestDeliveryError(f"Slack a répondu {response.status_code}.")
