"""`backend/openapi.json` is what the frontend checks its client against (#1948):
a stale copy would let both suites stay green on a renamed route."""
from scripts.export_openapi import TARGET, render


def test_the_committed_openapi_schema_is_up_to_date():
    assert TARGET.read_text(encoding="utf-8") == render(), (
        "backend/openapi.json n'est plus à jour : "
        "`uv run python scripts/export_openapi.py`, puis vérifier le front"
    )
