"""Les épreuves jeunes ne sont pas importées (#881, décision du 30/09).

Jusqu'à Minime inclus : Mini-poussin, Poussin, Pupille, Benjamin, Minime, ou
« jeunes ». Cadets et juniors restent importés.
"""
import pytest

from app.core.youth import is_youth


@pytest.mark.parametrize("event_name", [
    "Triathlon de Mesquer - Poussins",
    "Triathlon de Mesquer - Mini-Poussins",
    "Aquathlon Pupilles",
    "Duathlon Benjamins-Minimes",
    "Triathlon Benjamines",
    "Duathlon jeunes",
    "Triathlon Avenir Jeune 6-9 ans",
    # #1255, rescrape Klikego du 07/10 : libellé jeune, catégorie absente ou fausse.
    "DUATHLON 6-9 ANS (2026)",
    "Kids 2019 et 2020",
    "Course 13-15 ans",
    "Course 9-12 ans",
    "DUATHLON KIDS (nés 2014-2017)",
    "Triathlon 6/9 ans - Avenir 1",
    "Course des enfants (nées en 2016)",
    "Course enfant 2018 / 2019 / 2020",
    "Foulées - Enfants",
])
def test_youth_heats_are_recognised_by_name(event_name):
    assert is_youth(event_name, "S1") is True


@pytest.mark.parametrize("category", ["MPO", "MIH","MIF", "BEF", "POH", "PUF", "MPH", "MI", "BE", "Minime", "Benjamin H", "MI H", "be f",
                                      "EA", "EAF", "EAH", "BB", "BBH", "EA F", "bb f"])
def test_youth_rows_are_recognised_by_category(category):
    assert is_youth("Triathlon S", category) is True


@pytest.mark.parametrize(("event_name", "category"), [
    ("Triathlon S", "CAH"),          # cadets : importés
    ("Triathlon S", "JUF"),          # juniors : importés
    ("Triathlon Cadets-Juniors", "CAH"),
    ("Triathlon S", "S1H"),
    ("Triathlon S", "M1F"),          # master, pas minime
    ("Triathlon M", ""),
    ("Trail des Minimoys", "SEH"),   # le mot doit être entier
    ("Course 16-19 ans", ""),        # cadets et juniors : importés
    ("Trail 2026 (nés avant 2008)", ""),
    ("Trail de l'Enfer", "SEH"),     # « enfant » en mot entier
])
def test_other_rows_are_imported(event_name, category):
    assert is_youth(event_name, category) is False


def test_birth_years_are_read_against_the_race_year():
    """Revue #1255 : nés 2008-2009 étaient minimes en 2022, plus en 2026."""
    assert is_youth("Course (nés 2008-2009)", "", event_year=2022) is True
    assert is_youth("Course (nés 2008-2009)", "", event_year=2026) is False


@pytest.mark.parametrize("event_name", [
    "Duo parents-enfants",
    "Duo Parent-Enfant",
    "Relais parents / enfants",
    "Course parent/enfant",
    "Duathlon Parents Enfants",
    "Parents et enfants",
    "Parent et enfant - 1,5 km",
    "Duo parents – enfants",
    "10 km Courir pour les enfants",
    "Course POUR LES ENFANTS",
    "Duo parents — enfants",
    "Duo parents\u2011enfants",
    "Courir pour les enfants - 10 km (16 à 19 ans)",
    "Duo parents-enfants 2025-2026",
    "Courir pour les enfants - Saison 2025/2026",
    "Courir pour les enfants (nés entre 1960 et 2007)",
    "Course née de la solidarité pour les enfants",
    "10 km Courir pour les enfants (16 ans et plus)",
    "Courir pour les enfants - à partir de 16 ans",
    "Courir pour les enfants 10 km - 16 ans et +",
    "Foulées pour l'enfance",
])
def test_family_and_charity_wordings_do_not_make_a_youth_heat(event_name):
    assert is_youth(event_name, "", event_year=2026) is False


@pytest.mark.parametrize(("event_name", "category"), [
    ("Duo parents-enfants minimes", ""),
    ("Duo parents-enfants 6-9 ans", ""),
    ("Course parent/enfant (nés 2018)", ""),
    ("Courir pour les enfants - course des enfants", ""),
    ("Duo parents-enfants", "PO"),
    ("10 km Courir pour les enfants", "Enfants"),
    ("Triathlon S", "Enfants"),
    ("Enfants 6-9 ans", ""),
    # Un âge que les signaux généraux ne lisent pas : la tournure compte alors.
    ("Course pour les enfants de 6 à 9 ans", ""),
    ("Course pour les enfants de moins de 12 ans", ""),
    ("Course pour les enfants nés entre 2014 et 2017", ""),
    ("Course pour les enfants nés de 2014 à 2017", ""),
    ("Course pour les enfants (2016-2018)", ""),
    ("Duo parents-enfants 6 à 9 ans", ""),
    ("Course pour les enfants 6–9 ans", ""),
    ("Course pour les enfants (2016–2018)", ""),
    ("Course pour les enfants 6 ans à 9 ans", ""),
    ("Course pour les enfants jusqu'à 12 ans", ""),
    ("Course pour les enfants né(e)s en 2016", ""),
    ("Course pour les enfants U12", ""),
    ("Course pour les enfants de moins de 16 ans", ""),
])
def test_other_youth_signals_still_count_beside_those_wordings(event_name, category):
    assert is_youth(event_name, category, event_year=2026) is True
