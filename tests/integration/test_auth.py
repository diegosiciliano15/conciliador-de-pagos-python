"""
Tests de integracion: autenticacion por sesion y limite de upload.
"""

import pytest

pytestmark = pytest.mark.integration


class TestAuth:
    def test_api_sin_sesion_da_401(self, test_db):
        """Sin login, todos los endpoints /api/* rechazan con 401 JSON."""
        from fastapi.testclient import TestClient

        from app.main import app

        with TestClient(app) as c:
            r = c.post("/api/alias", data={"codigo_cliente": "X", "alias_bancario": "Y"})
            assert r.status_code == 401
            assert r.json()["detail"]

            r = c.get("/api/exportar/excel")
            assert r.status_code == 401

            r = c.post(
                "/api/procesar",
                files={"file_banco": ("b.xls", b"x"), "file_erp": ("e.xlsx", b"x")},
                data={"banco_nombre": "Davivienda"},
            )
            assert r.status_code == 401

    def test_index_sin_sesion_redirige_a_login(self, test_db):
        from fastapi.testclient import TestClient

        from app.main import app

        with TestClient(app) as c:
            r = c.get("/", follow_redirects=False)
            assert r.status_code == 303
            assert r.headers["location"] == "/login"

            r = c.get("/login")
            assert r.status_code == 200
            assert "password" in r.text.lower()

    def test_login_correcto_da_acceso(self, test_db):
        from fastapi.testclient import TestClient

        from app.main import app
        from app.settings import APP_PASSWORD, APP_USER

        with TestClient(app) as c:
            r = c.post(
                "/login",
                data={"username": APP_USER, "password": APP_PASSWORD},
                follow_redirects=False,
            )
            assert r.status_code == 303
            assert r.headers["location"] == "/"

            r = c.get("/")
            assert r.status_code == 200
            assert "Conciliaci" in r.text

            # La API ya responde (200 de validacion, no 401)
            r = c.post("/api/alias", data={"codigo_cliente": "", "alias_bancario": ""})
            assert r.status_code == 200

    def test_login_incorrecto_no_abre_sesion(self, test_db):
        from fastapi.testclient import TestClient

        from app.main import app

        with TestClient(app) as c:
            r = c.post(
                "/login",
                data={"username": "admin", "password": "mala"},
                follow_redirects=False,
            )
            assert r.status_code == 303
            assert r.headers["location"] == "/login?error=1"

            r = c.post("/api/alias", data={"codigo_cliente": "X", "alias_bancario": "Y"})
            assert r.status_code == 401

    def test_logout_destruye_sesion(self, client):
        r = client.post("/logout", follow_redirects=False)
        assert r.status_code == 303

        r = client.post("/api/alias", data={"codigo_cliente": "X", "alias_bancario": "Y"})
        assert r.status_code == 401

    def test_pagina_login_muestra_error(self, test_db):
        from fastapi.testclient import TestClient

        from app.main import app

        with TestClient(app) as c:
            r = c.get("/login?error=1")
            assert r.status_code == 200
            assert "incorrectos" in r.text


class TestLimiteUpload:
    def test_archivo_grande_da_413(self, client, monkeypatch):
        """Supera MAX_UPLOAD_BYTES -> 413 con mensaje amigable."""
        import app.api.routes_procesar as rp

        monkeypatch.setattr(rp, "MAX_UPLOAD_BYTES", 10)  # 10 bytes

        r = client.post(
            "/api/procesar",
            files={
                "file_banco": ("b.xls", b"X" * 100),
                "file_erp": ("e.xlsx", b"X" * 100),
            },
            data={"banco_nombre": "Davivienda"},
        )
        assert r.status_code == 413
        assert r.json()["status"] == "error"
        assert "demasiado grande" in r.json()["message"].lower()
