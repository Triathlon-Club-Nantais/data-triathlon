"""NUL and lone surrogates are refused with a 422 on every route, never a 500."""
import json

import pytest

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


def _upload(client, filename, content):
    return client.post(
        "/api/v1/admin/club-members/import", data={"season": "2026"}, files={"file": (filename, content)}
    )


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


def test_uploaded_cell_with_nul_is_an_unreadable_file(client):
    response = _upload(client, "a.csv", b"nom,prenom,email\na\x00,b,c@exemple.fr\n")
    assert response.status_code == 422
    assert response.json()["detail"].startswith("Fichier illisible.")


def test_literal_escape_and_surrogate_pair_are_legitimate_text(client):
    body = json.dumps(_PARTICIPATION | {"club": "\\u0000 \U0001f3ca"})
    response = client.post("/api/v1/participations", content=body, headers=_JSON)
    assert response.status_code == 201
    assert response.json()["club"] == "\\u0000 \U0001f3ca"
