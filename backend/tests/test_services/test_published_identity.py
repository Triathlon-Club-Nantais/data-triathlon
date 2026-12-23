"""A course corrected by an admin keeps receiving what its source publishes (#1898)."""
from datetime import date

import pytest

from app.models.absorbed_course import AbsorbedCourse
from app.models.admin_action_log import AdminActionLog
from app.models.challenge import Challenge
from app.models.course import Course
from app.models.course_published_identity import CoursePublishedIdentity
from app.repositories import course_repository, user_repository
from app.scrapers.base import FanoutTrace, ScrapedResult
from app.services import (
    admin_actions,
    course_merge,
    course_rescrape_service,
    deadlock,
    import_dispatch,
    import_persistence,
    import_service,
)
from tests.test_services.test_reidentification_on_import import JOUR, WICLAX, _settings

OTHER_URL = "https://www.chronosmetron.com/999-autre"
KLIKEGO = "https://www.klikego.com/resultats/x/1469826540911-11?heat=triathlon-s"


def _row(
    bib, name, *, kind="triathlon-s", relay=False, url=WICLAX, day=JOUR, rank=None,
    provider="wiclax", **fields,
):
    return ScrapedResult(
        source_url=url, provider=provider, athlete_name=f"NOM-{bib}", athlete_firstname="Jean",
        bib_number=bib, event_name=name, event_date=day, event_type=kind, is_relay=relay,
        total_time="01:10:00", rank_overall=rank, **fields,
    )


def _admin(db) -> int:
    admin = user_repository.create(db, email="admin@exemple.fr", display_name="Admin")
    db.commit()
    return admin.id


def _rows(*bibs, name="X", **fields):
    return [_row(bib, name, **fields) for bib in bibs]


def _import(db, patch_scraper, rows, url=WICLAX):
    patch_scraper(rows)
    last = list(import_service.iter_import_event(db, url, _settings(), force=True))[-1]
    assert last["phase"] == "done", last
    return last


def _rescrape(db, patch_scraper, rows, course, admin):
    patch_scraper(rows)
    return list(course_rescrape_service.iter_rescrape_course(
        db, course_id=course.id, user_id=admin, settings=_settings()
    ))[-1]


def _switch(db, patch_scraper, rows, course, admin):
    source = next(source for source in course.sources if not source.is_active)
    patch_scraper(rows)
    return list(course_rescrape_service.iter_switch_course_source(
        db, course_id=course.id, source_id=source.id, user_id=admin, settings=_settings()
    ))[-1]


def _correct(db, admin, course, **fields):
    admin_actions.update_course(db, course_id=course.id, fields=fields, user_id=admin)
    db.commit()


def _course(db, name) -> Course:
    return db.query(Course).filter(Course.name == name).one()


def _bibs(db, course_id) -> set[str]:
    db.expire_all()
    return {p.bib_number for p in db.get(Course, course_id).participations}


def _state(db) -> dict[str, set[str]]:
    db.expire_all()
    return {c.name: {p.bib_number for p in c.participations} for c in db.query(Course)}


@pytest.mark.parametrize("fields", [{"name": "Y"}, {"event_date": date(2026, 5, 11)}])
def test_a_corrected_course_is_updated_by_import_and_admin_rescrape(db_session, patch_scraper, fields):
    db = db_session
    _import(db, patch_scraper, _rows("1", "2"))
    admin, course = _admin(db), _course(db, "X")
    _correct(db, admin, course, **fields)
    _import(db, patch_scraper, _rows("1", "2", "3"))
    assert _rescrape(db, patch_scraper, _rows("1", "2", "3", "4"), course, admin)["phase"] == "done"
    (only,) = db.query(Course).all()
    assert (only.id, getattr(only, next(iter(fields)))) == (course.id, next(iter(fields.values())))
    assert _bibs(db, course.id) == {"1", "2", "3", "4"}


def test_rescrape_db_updates_the_corrected_course(db_session, patch_scraper):
    from app.services import batch

    db = db_session
    _import(db, patch_scraper, _rows("1", "2"))
    course = _course(db, "X")
    _correct(db, _admin(db), course, name="Y")
    patch_scraper(_rows("1", "2", "3"))
    batch.run_batch(db, [batch.BatchItem(url=WICLAX, label="X")], _settings(), force=True)
    assert _state(db) == {"Y": {"1", "2", "3"}}


def _swap(db, patch_scraper):
    _import(db, patch_scraper, _rows("1", "2", name="S") + _rows("11", "12", name="M"))
    admin, s, m = _admin(db), _course(db, "S"), _course(db, "M")
    for course, name in ((s, "tmp"), (m, "S"), (s, "M")):
        _correct(db, admin, course, name=name)
    return admin, s, m


SWAPPED = _rows("1", "2", "3", name="S") + _rows("11", "12", name="M")


def test_swapped_names_keep_each_result_in_its_course_on_import(db_session, patch_scraper):
    db = db_session
    _, s, m = _swap(db, patch_scraper)
    _import(db, patch_scraper, [_row(r.bib_number, r.event_name) for r in SWAPPED])
    assert (_bibs(db, s.id), _bibs(db, m.id)) == ({"1", "2", "3"}, {"11", "12"})


def test_swapped_names_keep_each_result_in_its_course_on_admin_rescrape(db_session, patch_scraper):
    db = db_session
    admin, s, m = _swap(db, patch_scraper)
    assert _rescrape(db, patch_scraper, SWAPPED, s, admin)["phase"] == "done"
    assert (_bibs(db, s.id), _bibs(db, m.id)) == ({"1", "2", "3"}, {"11", "12"})


def test_swapped_names_survive_a_deadlock_replay(db_session, patch_scraper, monkeypatch):
    db = db_session
    _, s, m = _swap(db, patch_scraper)
    monkeypatch.setattr(deadlock, "is_deadlock", lambda error: isinstance(error, RuntimeError))
    finalize, calls = import_persistence._Persister.finalize, []

    def _once(self):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("deadlock")
        return finalize(self)

    monkeypatch.setattr(import_persistence._Persister, "finalize", _once)
    _import(db, patch_scraper, SWAPPED)
    assert (_bibs(db, s.id), _bibs(db, m.id)) == ({"1", "2", "3"}, {"11", "12"})


def test_chained_renames_keep_each_result_in_its_course(db_session, patch_scraper):
    db = db_session
    _import(db, patch_scraper, _rows("1", "2", name="A") + _rows("11", "12", name="B"))
    admin, a, b = _admin(db), _course(db, "A"), _course(db, "B")
    _correct(db, admin, b, name="C")
    _correct(db, admin, a, name="B")
    rows = _rows("1", "2", "3", name="A") + _rows("11", "12", name="B")
    assert _rescrape(db, patch_scraper, rows, a, admin)["phase"] == "done"
    assert (_bibs(db, a.id), _bibs(db, b.id)) == ({"1", "2", "3"}, {"11", "12"})


def test_an_unclaimed_identity_colliding_with_a_correction_is_refused(db_session, patch_scraper):
    db = db_session
    _import(db, patch_scraper, _rows("1", "2"))
    _correct(db, _admin(db), _course(db, "X"), name="Y")
    patch_scraper(_rows("1", "2") + _rows("8", "9", name="Y"))
    last = list(import_service.iter_import_event(db, WICLAX, _settings(), force=True))[-1]
    assert last["phase"] == "error" and "« X »" in last["message"], last
    assert _state(db) == {"Y": {"1", "2"}}


def test_a_merge_then_a_rename_does_not_freeze_the_course(db_session, patch_scraper):
    """A course corrected before this fix left a duplicate: merge, then rename."""
    db = db_session
    _import(db, patch_scraper, _rows("1", "2"))
    admin, old = _admin(db), _course(db, "X")
    _correct(db, admin, old, name="Y")
    duplicate = course_repository.get_or_create(
        db, name="Z", event_date=JOUR, event_type="triathlon-s", source_url=WICLAX, provider="wiclax"
    )
    course_repository.update_identity(db, duplicate, name="X")
    db.commit()
    course_merge.merge_courses(db, course_id=duplicate.id, absorbed_id=old.id, user_id=admin)
    db.commit()
    _correct(db, admin, duplicate, name="Y")
    _import(db, patch_scraper, _rows("1", "2", "3"))
    assert _state(db) == {"Y": {"1", "2", "3"}}


def test_merging_a_corrected_course_absorbs_what_the_source_publishes(db_session, patch_scraper):
    db = db_session
    _import(db, patch_scraper, _rows("1", "2") + _rows("8", "9", name="T"))
    admin, x, t = _admin(db), _course(db, "X"), _course(db, "T")
    _correct(db, admin, x, name="Y")
    course_merge.merge_courses(db, course_id=t.id, absorbed_id=x.id, user_id=admin)
    db.commit()
    assert [row.name for row in db.query(AbsorbedCourse)] == ["X"]
    assert not db.query(CoursePublishedIdentity).count()
    _import(db, patch_scraper, _rows("1", "2") + _rows("8", "9", name="T"))
    assert _state(db) == {"T": {"8", "9"}}


def _merged_with_a_passive_source(db, patch_scraper):
    """Corrected course on another timer, merged into the WICLAX one, renamed again."""
    _import(db, patch_scraper, _rows("1", "2", url=OTHER_URL), url=OTHER_URL)
    admin, old = _admin(db), _course(db, "X")
    _correct(db, admin, old, name="Y")
    target = course_repository.get_or_create(
        db, name="X", event_date=JOUR, event_type="triathlon-s", source_url=WICLAX, provider="wiclax"
    )
    db.commit()
    _import(db, patch_scraper, _rows("1", "2", "3"))
    course_merge.merge_courses(db, course_id=target.id, absorbed_id=old.id, user_id=admin)
    db.commit()
    _correct(db, admin, target, name="Y")
    return admin, target


def test_switching_source_after_a_merge_keeps_the_results(db_session, patch_scraper):
    db = db_session
    admin, target = _merged_with_a_passive_source(db, patch_scraper)
    last = _switch(db, patch_scraper, _rows("1", "2", "3", url=OTHER_URL), target, admin)
    assert last["phase"] == "done", last
    assert _bibs(db, target.id) == {"1", "2", "3"}


def test_a_switch_that_would_import_nothing_changes_nothing(db_session, patch_scraper):
    db = db_session
    _import(db, patch_scraper, _rows("1", "2", url=OTHER_URL), url=OTHER_URL)
    admin, course = _admin(db), _course(db, "X")
    _import(db, patch_scraper, _rows("1", "2"))
    db.add(AbsorbedCourse(
        target=course_repository.get_or_create(db, name="T", event_date=JOUR, event_type="triathlon-s"),
        url=WICLAX, name="X", event_date=JOUR, event_type="triathlon-s", is_relay=False,
    ))
    db.commit()
    # The line is ignored: the target of the absorption is another course.
    last = _switch(db, patch_scraper, _rows("1", "2"), course, admin)
    assert last["phase"] == "error", last
    assert _bibs(db, course.id) == {"1", "2"}
    assert not db.query(AdminActionLog).filter_by(action="course.source.switch").count()


def test_renaming_the_target_to_the_absorbed_name_keeps_that_name_ignored(db_session, patch_scraper):
    db = db_session
    both = _rows("1", "2") + _rows("8", "9", name="T")
    _import(db, patch_scraper, both)
    admin, x, t = _admin(db), _course(db, "X"), _course(db, "T")
    course_merge.merge_courses(db, course_id=t.id, absorbed_id=x.id, user_id=admin)
    db.commit()
    _correct(db, admin, t, name="X")
    _import(db, patch_scraper, both)
    assert _state(db) == {"X": {"8", "9"}}


def test_solo_and_relay_ranks_stay_local_after_renaming_one_side(db_session, patch_scraper):
    db = db_session

    def _rows_():
        return [
            _row("1", "T", rank=1), _row("2", "T", rank=2), _row("3", "T", rank=4),
            _row("7", "T", relay=True, rank=3), _row("8", "T", relay=True, rank=5),
        ]

    _import(db, patch_scraper, _rows_())
    admin = _admin(db)
    _correct(db, admin, db.query(Course).filter_by(is_relay=False).one(), name="T solo")
    _import(db, patch_scraper, _rows_())
    db.expire_all()
    assert {
        (c.name, tuple(sorted(p.rank_overall for p in c.participations))) for c in db.query(Course)
    } == {("T solo", (1, 2, 3)), ("T", (1, 2))}


def test_a_name_correction_does_not_freeze_the_date(db_session, patch_scraper):
    db = db_session

    def _klikego(day):
        return [_row("1", "K", url=KLIKEGO, provider="klikego", day=day, heat_dated=True)]

    _import(db, patch_scraper, _klikego(date(2026, 5, 13)), url=KLIKEGO)
    _correct(db, _admin(db), _course(db, "K"), name="K2")
    for day in (date(2026, 5, 15), date(2026, 5, 16)):
        _import(db, patch_scraper, _klikego(day), url=KLIKEGO)
        (course,) = db.query(Course).all()
        assert (course.name, course.event_date) == ("K2", day)


def test_a_date_correction_outlives_the_admin_log(db_session, patch_scraper):
    db = db_session

    def _klikego():
        return [_row("1", "K", url=KLIKEGO, provider="klikego", heat_dated=True)]

    _import(db, patch_scraper, _klikego(), url=KLIKEGO)
    _correct(db, _admin(db), _course(db, "K"), event_date=date(2026, 5, 11))
    db.query(AdminActionLog).delete()
    db.commit()
    _import(db, patch_scraper, _klikego(), url=KLIKEGO)
    assert [c.event_date for c in db.query(Course)] == [date(2026, 5, 11)]


def test_a_type_reclassified_after_a_name_correction_makes_no_duplicate(db_session, patch_scraper):
    db = db_session
    _import(db, patch_scraper, _rows("1", "2", kind="triathlon"))
    admin, course = _admin(db), _course(db, "X")
    _correct(db, admin, course, name="Y")
    for _ in range(2):
        _import(db, patch_scraper, _rows("1", "2"))
        assert _state(db) == {"Y": {"1", "2"}}
    assert db.get(Course, course.id).event_type == "triathlon-s"


def test_another_heat_of_the_same_name_does_not_join_the_corrected_course(db_session, patch_scraper):
    db = db_session
    _import(db, patch_scraper, _rows("1", "2"))
    _correct(db, _admin(db), _course(db, "X"), name="Y")
    _import(db, patch_scraper, _rows("8", "9", kind="triathlon-m"))
    assert _state(db) == {"Y": {"1", "2"}, "X": {"8", "9"}}


def test_reverting_a_correction_forgets_it(db_session, patch_scraper):
    db = db_session
    _import(db, patch_scraper, _rows("1", "2"))
    admin, course = _admin(db), _course(db, "X")
    _correct(db, admin, course, name="Y")
    _correct(db, admin, course, name="X")
    assert not db.query(CoursePublishedIdentity).count()


def _stranger(bib, *, day):
    row = _row(bib, "X", url=OTHER_URL, day=day)
    row.athlete_name, row.total_time = f"AUTRE-{bib}", "02:22:22"
    return row


@pytest.mark.parametrize("day, correction, stranger_bibs", [
    (JOUR, {"name": "Y"}, ("50", "51", "52")),       # generic name, unrelated timer
    (None, {"event_date": date(2026, 5, 11)}, ("1", "2", "77")),  # next edition, undated
    (None, {"event_date": date(2026, 5, 11)}, ("1", "2")),        # same bibs, other people
])
def test_an_unknown_url_never_joins_a_corrected_course(
    db_session, patch_scraper, day, correction, stranger_bibs
):
    db = db_session
    _import(db, patch_scraper, _rows("1", "2", day=day))
    course = _course(db, "X")
    _correct(db, _admin(db), course, **correction)
    before = {(p.bib_number, p.athlete.nom, p.total_time) for p in course.participations}
    _import(db, patch_scraper, [_stranger(b, day=day) for b in stranger_bibs], url=OTHER_URL)
    db.expire_all()
    course = db.get(Course, course.id)
    assert {(p.bib_number, p.athlete.nom, p.total_time) for p in course.participations} == before
    assert db.query(Course).count() == 2


def test_an_unknown_url_follows_the_course_that_holds_the_published_identity(
    db_session, patch_scraper
):
    db = db_session
    third = "https://www.chronosmetron.com/333-tiers"
    _import(db, patch_scraper, _rows("1", "2"))
    _correct(db, _admin(db), _course(db, "X"), name="Y")
    _import(db, patch_scraper, _rows("50", "51", url=OTHER_URL), url=OTHER_URL)
    _import(db, patch_scraper, _rows("50", "51", "52", url=third), url=third)
    assert _state(db) == {"Y": {"1", "2"}, "X": {"50", "51", "52"}}


def test_a_source_attached_between_two_corrections_is_followed(db_session, patch_scraper):
    db = db_session
    _import(db, patch_scraper, _rows("1", "2"))
    admin, course = _admin(db), _course(db, "X")
    _correct(db, admin, course, name="Y")
    _import(db, patch_scraper, _rows("1", "2", name="Y", url=OTHER_URL), url=OTHER_URL)
    course = db.get(Course, course.id)
    grown = _rows("1", "2", "3", name="Y", url=OTHER_URL)
    assert _switch(db, patch_scraper, grown[:2], course, admin)["phase"] == "done"
    _correct(db, admin, course, name="Z")
    assert _rescrape(db, patch_scraper, grown, course, admin)["phase"] == "done"
    _import(db, patch_scraper, grown, url=OTHER_URL)
    assert _state(db) == {"Z": {"1", "2", "3"}}


def test_a_merged_source_can_become_active_once_the_target_takes_its_name(db_session, patch_scraper):
    db = db_session
    _import(db, patch_scraper, _rows("1", "2", name="T", url=OTHER_URL), url=OTHER_URL)
    _import(db, patch_scraper, _rows("1", "2", "3"))
    admin, t, x = _admin(db), _course(db, "T"), _course(db, "X")
    course_merge.merge_courses(db, course_id=t.id, absorbed_id=x.id, user_id=admin)
    db.commit()
    refused = _switch(db, patch_scraper, _rows("1", "2", "3"), db.get(Course, t.id), admin)
    assert refused["phase"] == "error", refused
    _correct(db, admin, db.get(Course, t.id), name="X")
    last = _switch(db, patch_scraper, _rows("1", "2", "3"), db.get(Course, t.id), admin)
    assert last["phase"] == "done", last
    assert _state(db) == {"X": {"1", "2", "3"}}


def test_a_target_whose_name_is_no_longer_published_is_not_frozen(db_session, patch_scraper):
    db = db_session
    published = _rows("8", "9", "10")
    _import(db, patch_scraper, _rows("1", "2", name="T"))
    _import(db, patch_scraper, published)
    admin, t, x = _admin(db), _course(db, "T"), _course(db, "X")
    course_merge.merge_courses(db, course_id=t.id, absorbed_id=x.id, user_id=admin)
    db.commit()
    done = _import(db, patch_scraper, published)
    assert [(n.url, n.course_name) for n in done["passive_sources"]] == [(WICLAX, "T")]
    _correct(db, admin, db.get(Course, t.id), name="X")
    done = _import(db, patch_scraper, published)
    assert (done["skipped"], done["passive_sources"]) == (0, [])
    assert {"8", "9", "10"} <= _bibs(db, t.id)
    assert _rescrape(db, patch_scraper, published, db.get(Course, t.id), admin)["phase"] == "done"


def test_two_corrections_of_the_same_identity_then_a_merge(db_session, patch_scraper):
    db = db_session
    _import(db, patch_scraper, _rows("1", "2"))
    admin, a = _admin(db), _course(db, "X")
    _correct(db, admin, a, name="Y")
    d = course_repository.get_or_create(
        db, name="X", event_date=JOUR, event_type="triathlon-s", source_url=WICLAX, provider="wiclax"
    )
    db.commit()
    _correct(db, admin, d, name="Z")
    course_merge.merge_courses(db, course_id=d.id, absorbed_id=a.id, user_id=admin)
    db.commit()
    done = _import(db, patch_scraper, _rows("1", "2", "3"))
    assert [n.course_name for n in done["passive_sources"]] == ["Z"]
    _correct(db, admin, db.get(Course, d.id), name="X")
    done = _import(db, patch_scraper, _rows("1", "2", "3"))
    assert done["skipped"] == 0
    assert _state(db) == {"X": {"1", "2", "3"}}


def test_an_admin_rescrape_that_reaches_nothing_says_so(db_session, patch_scraper):
    db = db_session
    _import(db, patch_scraper, _rows("1", "2"))
    admin, course = _admin(db), _course(db, "X")
    db.add(AbsorbedCourse(
        target=course_repository.get_or_create(db, name="T", event_date=JOUR, event_type="triathlon-s"),
        url=WICLAX, name="X", event_date=JOUR, event_type="triathlon-s", is_relay=False,
    ))
    db.commit()
    last = _rescrape(db, patch_scraper, _rows("1", "2", "3"), course, admin)
    assert last["phase"] == "error" and "« T »" in last["message"], last
    assert _bibs(db, course.id) == {"1", "2"}


def test_a_conflict_on_type_alone_names_it_and_says_what_to_do(db_session, patch_scraper):
    db = db_session
    _import(db, patch_scraper, _rows("1", "2", kind="triathlon"))
    _correct(db, _admin(db), _course(db, "X"), event_type="triathlon-s")
    patch_scraper(_rows("1", "2", kind="triathlon") + _rows("20"))
    last = list(import_service.iter_import_event(db, WICLAX, _settings(), force=True))[-1]
    for expected in ("(triathlon, 03/05/2025)", "(triathlon-s, 03/05/2025)", "annulez la correction"):
        assert expected in last["message"], last


def test_translation_costs_the_same_for_one_heat_or_twenty(db_session, patch_scraper):
    from sqlalchemy import event

    from app.services import published_identity

    db = db_session
    costs = []
    for count in (1, 20):
        def _heats(count=count):
            return [_row(str(i), f"H{i}") for i in range(count)]

        _import(db, patch_scraper, _heats())
        statements = []

        def _count(connection, cursor, statement, *args, seen=statements):
            seen.append(statement)

        engine = db.get_bind()
        event.listen(engine, "before_cursor_execute", _count)
        published_identity.translate(db, WICLAX, _heats())
        event.remove(engine, "before_cursor_execute", _count)
        costs.append(len(statements))
    assert costs == [1, 1]


def test_deleting_a_corrected_course_forgets_its_identity(db_session, patch_scraper):
    db = db_session
    _import(db, patch_scraper, _rows("1"))
    admin, course = _admin(db), _course(db, "X")
    _correct(db, admin, course, name="Y")
    admin_actions.delete_course(db, course_id=course.id, user_id=admin)
    db.commit()
    assert not db.query(CoursePublishedIdentity).count()


def test_a_partial_batch_from_another_url_stays_ignored(db_session, patch_scraper):
    db = db_session
    absorbed = _rows("8", "9", url=OTHER_URL)
    _import(db, patch_scraper, _rows("1", "2", name="T"))
    _import(db, patch_scraper, absorbed, url=OTHER_URL)
    admin, t, x = _admin(db), _course(db, "T"), _course(db, "X")
    course_merge.merge_courses(db, course_id=t.id, absorbed_id=x.id, user_id=admin)
    db.commit()
    _correct(db, admin, db.get(Course, t.id), name="X")
    _import(db, patch_scraper, absorbed, url=OTHER_URL)
    assert _state(db) == {"X": {"1", "2"}}


def test_an_absorbed_contest_stays_ignored_when_the_target_contest_fails(db_session, monkeypatch):
    db = db_session
    event = "https://my.raceresult.com/300000/"
    contest = "https://my1.raceresult.com/300000/results?contest={}".format
    heats = {1: ("T", ("1", "2")), 2: ("X", ("1", "51"))}
    failing = set()

    def _scrape(url, **_):
        trace = FanoutTrace(heats_enumerated=len(heats))
        trace.failures = [{"heat_slug": str(n), "reason": "503"} for n in failing]
        return [
            _row(bib, name, url=contest(n), provider="raceresult")
            for n, (name, bibs) in heats.items() if n not in failing for bib in bibs
        ], trace

    monkeypatch.setattr(import_dispatch, "registry_scrape_event_all", _scrape)

    def _run():
        assert list(import_service.iter_import_event(db, event, _settings(), force=True))[-1]["phase"] == "done"

    _run()
    admin, t, x = _admin(db), _course(db, "T"), _course(db, "X")
    course_merge.merge_courses(db, course_id=t.id, absorbed_id=x.id, user_id=admin)
    db.commit()
    _correct(db, admin, db.get(Course, t.id), name="X")
    failing.add(1)
    _run()
    assert _state(db) == {"X": {"1", "2"}}


def test_a_frozen_target_is_reported_even_when_a_sibling_is_imported(db_session, patch_scraper):
    db = db_session
    _import(db, patch_scraper, _rows("1", name="T") + _rows("2") + _rows("30", name="Autre"))
    admin, t, x = _admin(db), _course(db, "T"), _course(db, "X")
    course_merge.merge_courses(db, course_id=t.id, absorbed_id=x.id, user_id=admin)
    db.commit()
    done = _import(db, patch_scraper, _rows("1", "2", "3") + _rows("30", name="Autre"))
    assert [(n.url, n.course_name) for n in done["passive_sources"]] == [(WICLAX, "T")]


def test_rescraping_an_old_challenge_course_converts_it(db_session, patch_scraper):
    db = db_session
    url = "https://www.chronosmetron.com/444-ch"
    challenge = _rows("1", "2", "3", "4", name="Vertou - Challenge", url=url)
    course = course_repository.get_or_create(
        db, name="Vertou - Challenge", event_date=JOUR, event_type="triathlon-s",
        source_url=url, provider="wiclax",
    )
    db.commit()
    admin = _admin(db)
    _import(db, patch_scraper, _rows("1", "2", "3", "4", name="A") + _rows("1", "2", "3", "4", name="B"))
    last = _rescrape(db, patch_scraper, challenge, course, admin)
    assert last["phase"] == "done", last
    assert [c.name for c in db.query(Challenge)] == ["Vertou - Challenge"]
