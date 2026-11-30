"""Smoke test: la infraestructura de tests funciona."""

import pytest

pytestmark = pytest.mark.unit


def test_import_app():
    from app.main import app
    assert app is not None


def test_db_aislada(test_db):
    """La BD del test no es la real: se pueden crear tablas y consultar."""
    from sqlalchemy import text

    db = test_db()
    try:
        db.execute(text("SELECT COUNT(*) FROM clientes"))
    finally:
        db.close()


def test_client_responde(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "<html" in r.text.lower()
