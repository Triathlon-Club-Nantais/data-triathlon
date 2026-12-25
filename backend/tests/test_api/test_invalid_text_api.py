"""NUL and lone surrogates are refused with a 422 on every route, never a 500."""
import json
import tracemalloc

import pytest

from app.api.text_guard import _check
from app.services.sheet_source import UnreadableFileError, read_table

_JSON = {"content-type": "application/json"}
_PARTICIPATION = {
    "athlete_name": "DUPONT", "athlete_firstname": "Jeanne", "event_name": "Triathlon de Test",
    "event_type": "triathlon-s",
}


def _refused(response, loc):
    assert response.status_code == 422
    [error] = response.json()["detail"]
    assert (error["type"], error["loc"], error["msg"]) == ("value_error", loc, "Value error, Caractère non autorisé.")


@pytest.mark.parametrize("bad", ["a\x00b", "a\ud800b", "\udfff"])
def test_json_value_is_refused(client, bad):
    body = json.dumps(_PARTICIPATION | {"club": bad})
    _refused(client.post("/api/v1/participations", content=body, headers=_JSON), ["body", "club"])


def test_nested_value_and_key_are_refused(client):
    body = json.dumps(_PARTICIPATION | {"segments": [["s\ud800", "00:01:00"]]})
    _refused(client.post("/api/v1/participations", content=body, headers=_JSON), ["body", "segments", 0, 0])
    body = json.dumps(_PARTICIPATION | {"a\ud800": 1})
    _refused(client.post("/api/v1/participations", content=body, headers=_JSON), ["body", "a?"])


def test_query_parameter_is_refused(client):
    _refused(client.get("/api/v1/athletes/search", params={"q": "du\x00pont"}), ["query", "q"])


def test_path_parameter_is_refused(client):
    response = client.patch("/api/v1/admin/counter-scope/a%00/1", json={})
    _refused(response, ["path", "kind"])


@pytest.mark.parametrize("headers", [{}, {"content-type": "text/plain"}])
def test_body_that_is_neither_json_nor_utf8_is_refused(client, headers):
    response = client.post("/api/v1/participations", content=b'"\xed\xa0\x80\xff"', headers=headers)
    _refused(response, ["body"])


def test_uploaded_filename_is_refused(client):
    # Written by hand: httpx would percent-escape the NUL.
    body = (
        b'--x\r\nContent-Disposition: form-data; name="season"\r\n\r\n2026\r\n'
        b'--x\r\nContent-Disposition: form-data; name="file"; filename="a\x00.csv"\r\n\r\n'
        b"nom,prenom\r\n--x--\r\n"
    )
    response = client.post(
        "/api/v1/admin/club-members/import",
        content=body,
        headers={"content-type": "multipart/form-data; boundary=x"},
    )
    _refused(response, ["body", "file"])


def test_nul_in_an_uploaded_sheet_is_dropped():
    assert read_table(b"nom,note\nDUP\x00ONT,\x00\n", "a.csv") == (["nom", "note"], [["DUPONT", ""]])


def test_utf16_sheet_is_refused_rather_than_imported_with_altered_names():
    with pytest.raises(UnreadableFileError):
        read_table("licence,nom\nA1,LECŒUR\n".encode("utf-16"), "a.csv")


def test_deep_and_wide_json_does_not_exhaust_memory():
    # One sibling per level, then a wide list: a path copied per pending value costs over 1 GB.
    value = [0] * 20_000
    for _ in range(9_000):
        value = [value, 0]
    tracemalloc.start()
    _check(("body",), {"x": value})
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert peak < 20_000_000


def test_literal_escape_and_surrogate_pair_are_legitimate_text(client):
    body = json.dumps(_PARTICIPATION | {"club": "\\u0000 \U0001f3ca"})
    response = client.post("/api/v1/participations", content=body, headers=_JSON)
    assert response.status_code == 201
    assert response.json()["club"] == "\\u0000 \U0001f3ca"


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity", "1e400"])
@pytest.mark.parametrize(
    ("template", "loc"),
    [
        ('{"athlete_name": %s}', ["body", "athlete_name"]),
        ('{"segments": [["swim", %s]]}', ["body", "segments", 0, 1]),
        ("%s", ["body"]),
    ],
)
def test_non_finite_json_number_is_refused(client, literal, template, loc):
    response = client.post("/api/v1/participations", content=template % literal, headers=_JSON)
    assert response.status_code == 422
    [error] = response.json()["detail"]
    assert (error["type"], error["loc"], error["msg"]) == ("value_error", loc, "Value error, Nombre non autorisé.")
