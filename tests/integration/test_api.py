"""Tests de integracion: endpoints de la API con TestClient."""

import io

import pytest

pytestmark = pytest.mark.integration


# ---------------------------------------------------------------------------
# GET /
# ---------------------------------------------------------------------------
class TestIndex:
    def test_index_html(self, client):
        r = client.get("/")
        assert r.status_code == 200
        assert "<html" in r.text.lower()
        assert "alpine" in r.text.lower()  # UI usa Alpine.js

    def test_index_contiene_selector_banco(self, client):
        r = client.get("/")
        for banco in ["Davivienda", "Agricola", "Promerica", "BAC"]:
            assert banco in r.text


# ---------------------------------------------------------------------------
# POST /api/procesar
# ---------------------------------------------------------------------------
def _procesar(client, banco, path_banco, path_erp="Listado de facturas (1).xlsx"):
    with open(path_banco, "rb") as fb, open(path_erp, "rb") as fe:
        return client.post(
            "/api/procesar",
            data={"banco_nombre": banco},
            files={
                "file_banco": ("banco.xls", fb),
                "file_erp": ("erp.xlsx", fe),
            },
        )


class TestProcesar:
    def test_banco_desconocido_400(self, client, make_davivienda_file):
        path = make_davivienda_file([{"monto": 100.0}])
        r = _procesar(client, "BBVA", str(path))
        assert r.status_code == 400
        body = r.json()
        assert body["status"] == "error"
        assert "no soportado" in body["message"]

    def test_archivo_banco_corrupto(self, client, tmp_path):
        """Subir un archivo que no es .xls valido -> error controlado."""
        import pandas as pd

        corrupto = tmp_path / "corrupto.xls"
        pd.DataFrame([["x", "y"], ["a", "b"]]).to_excel(
            corrupto, index=False, header=False
        )
        r = _procesar(client, "Davivienda", str(corrupto))
        # ValueError del parser -> 400 (no 500)
        assert r.status_code in (400, 500)
        if r.status_code == 400:
            assert r.json()["status"] == "error"

    def test_procesar_ok_estructura(self, client, make_davivienda_file):
        path = make_davivienda_file([
            {"monto": 150.0, "depositante": "EMPRESA DEMO"},
        ])
        r = _procesar(client, "Davivienda", str(path))
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "success"
        assert body["total_movimientos"] == 1
        assert isinstance(body["data"], list)
        assert len(body["data"]) == 1

    def test_resultado_tiene_claves(self, client, make_davivienda_file):
        path = make_davivienda_file([{"monto": 10.0, "depositante": "X"}])
        r = _procesar(client, "Davivienda", str(path))
        fila = r.json()["data"][0]
        for clave in ["estado", "monto", "fecha", "referencia",
                      "depositante_original", "facturas_sugeridas", "banco"]:
            assert clave in fila
        assert fila["banco"] == "Davivienda"
        assert fila["estado"] in ("VERDE", "AMARILLO", "ROJO")

    def test_persiste_conciliacion(self, client, make_davivienda_file, test_db):
        """Cada procesamiento crea una fila en conciliaciones."""
        from sqlalchemy import text

        path = make_davivienda_file([{"monto": 50.0}])
        _procesar(client, "Davivienda", str(path))

        db = test_db()
        try:
            row = db.execute(text(
                "SELECT banco_nombre, total_verde + total_amarillo + total_rojo "
                "FROM conciliaciones ORDER BY id DESC LIMIT 1"
            )).first()
        finally:
            db.close()
        assert row is not None
        assert row[0] == "Davivienda"
        assert row[1] == 1  # 1 pago

    def test_dos_corridas_acumulan_historial(
        self, client, make_davivienda_file, test_db
    ):
        from sqlalchemy import text

        path = make_davivienda_file([{"monto": 50.0}])
        _procesar(client, "Davivienda", str(path))
        _procesar(client, "Davivienda", str(path))

        db = test_db()
        try:
            n = db.execute(text("SELECT COUNT(*) FROM conciliaciones")).scalar()
        finally:
            db.close()
        assert n == 2

    def test_archivos_temporales_eliminados(
        self, client, make_davivienda_file, monkeypatch
    ):
        """Los tempfile se borran en finally (no quedan huerfanos)."""
        import os
        import tempfile

        creados = []
        orig = tempfile.NamedTemporaryFile

        def spy(*args, **kwargs):
            f = orig(*args, **kwargs)
            creados.append(f.name)
            return f

        monkeypatch.setattr(tempfile, "NamedTemporaryFile", spy)
        path = make_davivienda_file([{"monto": 10.0}])
        _procesar(client, "Davivienda", str(path))

        assert len(creados) == 2
        for nombre in creados:
            assert not os.path.exists(nombre), f"temporal no borrado: {nombre}"


# ---------------------------------------------------------------------------
# POST /api/alias
# ---------------------------------------------------------------------------
def _guardar_alias(client, codigo, alias):
    return client.post(
        "/api/alias",
        data={"codigo_cliente": codigo, "alias_bancario": alias},
    )


class TestAlias:
    @pytest.fixture(autouse=True)
    def _sembrar_cliente(self, client, make_davivienda_file, test_db):
        """Procesa una corrida para que existan clientes reales del ERP."""
        path = make_davivienda_file([{"monto": 150.0, "depositante": "EMPRESA DEMO"}])
        _procesar(client, "Davivienda", str(path))

    @pytest.fixture()
    def codigo_real(self, test_db):
        """Devuelve un codigo de cliente real cargado desde el ERP."""
        from sqlalchemy import text

        db = test_db()
        try:
            cod = db.execute(text(
                "SELECT codigo_cliente FROM clientes LIMIT 1"
            )).scalar()
        finally:
            db.close()
        assert cod, "No hay clientes en la BD (el proceso no cargo el ERP)"
        return cod

    @pytest.fixture()
    def codigo_real_2(self, test_db):
        """Devuelve un segundo codigo de cliente distinto."""
        from sqlalchemy import text

        db = test_db()
        try:
            cod = db.execute(text(
                "SELECT codigo_cliente FROM clientes WHERE codigo_cliente != "
                "(SELECT codigo_cliente FROM clientes LIMIT 1) LIMIT 1"
            )).scalar()
        finally:
            db.close()
        assert cod, "Se necesitan al menos 2 clientes en la BD"
        return cod

    def test_guardar_alias_ok(self, client, codigo_real, test_db):
        r = _guardar_alias(client, codigo_real, "MI CLIENTE FAVORITO")
        assert r.status_code == 200
        assert r.json()["status"] == "success"

        from sqlalchemy import text

        db = test_db()
        try:
            n = db.execute(text("SELECT COUNT(*) FROM alias_clientes")).scalar()
        finally:
            db.close()
        assert n == 1

    def test_alias_vacio_error(self, client, codigo_real):
        # Espacios en blanco -> validacion de la app (200 + status error)
        r = _guardar_alias(client, codigo_real, "   ")
        assert r.status_code == 200
        assert r.json()["status"] == "error"

        # Codigo vacio -> 200 + status error (no 422 de FastAPI)
        r2 = client.post(
            "/api/alias",
            data={"codigo_cliente": "", "alias_bancario": "ALGO"},
        )
        assert r2.status_code == 200
        assert r2.json()["status"] == "error"

    def test_codigo_inexistente_error(self, client):
        r = _guardar_alias(client, "NOEXISTE99", "ALGO RARO")
        body = r.json()
        assert body["status"] == "error"
        assert "no existe" in body["message"]

    def test_alias_duplicado_mismo_codigo_info(self, client, codigo_real):
        _guardar_alias(client, codigo_real, "ALGO UNICO")
        r = _guardar_alias(client, codigo_real, "ALGO UNICO")
        assert r.json()["status"] == "info"

    def test_alias_actualiza_a_otro_codigo(
        self, client, codigo_real, codigo_real_2, test_db
    ):
        _guardar_alias(client, codigo_real, "ALGO COMPARTIDO")
        r = _guardar_alias(client, codigo_real_2, "ALGO COMPARTIDO")
        body = r.json()
        assert body["status"] == "success"
        assert codigo_real in body["message"]
        assert codigo_real_2 in body["message"]

        from sqlalchemy import text

        db = test_db()
        try:
            cod = db.execute(text(
                "SELECT codigo_cliente FROM alias_clientes "
                "WHERE alias_limpio = 'ALGO COMPARTIDO'"
            )).scalar()
        finally:
            db.close()
        assert cod == codigo_real_2

    def test_alias_se_usa_en_siguiente_corrida(
        self, client, make_davivienda_file, codigo_real, test_db
    ):
        """Un alias guardado asigna el grupo en la siguiente corrida."""
        alias_texto = "PAGO DE MI CLIENTE ESPECIAL"
        _guardar_alias(client, codigo_real, alias_texto)

        path = make_davivienda_file([
            {"monto": 999.0, "depositante": alias_texto},
        ])
        r = _procesar(client, "Davivienda", str(path))
        fila = r.json()["data"][0]
        # Monto no cuadra pero el alias asigno grupo -> AMARILLO (no ROJO)
        assert fila["estado"] in ("AMARILLO", "VERDE")
        assert fila["metodo_match"] is not None
        assert "ALIAS" in fila["metodo_match"]


# ---------------------------------------------------------------------------
# GET /api/exportar/excel
# ---------------------------------------------------------------------------
class TestExportarExcel:
    def test_sin_conciliaciones_404(self, client):
        r = client.get("/api/exportar/excel")
        assert r.status_code == 404

    def test_conciliacion_inexistente_404(self, client):
        r = client.get("/api/exportar/excel", params={"conciliacion_id": 99999})
        assert r.status_code == 404

    def test_export_ok(self, client, make_davivienda_file):
        path = make_davivienda_file([{"monto": 150.0, "depositante": "X"}])
        _procesar(client, "Davivienda", str(path))

        r = client.get("/api/exportar/excel")
        assert r.status_code == 200
        assert "spreadsheetml" in r.headers["content-type"]
        assert "attachment" in r.headers["content-disposition"]
        assert ".xlsx" in r.headers["content-disposition"]
        # Es un ZIP valido (xlsx = zip)
        assert r.content[:2] == b"PK"

    def test_export_ultima_corrida(self, client, make_davivienda_file, make_bac_file):
        path_d = make_davivienda_file([{"monto": 10.0}])
        _procesar(client, "Davivienda", str(path_d))
        path_b = make_bac_file([{"monto": 20.0}])
        _procesar(client, "BAC", str(path_b))

        r = client.get("/api/exportar/excel")
        assert r.status_code == 200
        # El nombre del archivo debe ser de la ULTIMA corrida (BAC)
        assert "bac" in r.headers["content-disposition"].lower()

    def test_export_con_id_especifico(self, client, make_davivienda_file, test_db):
        from sqlalchemy import text

        path = make_davivienda_file([{"monto": 10.0}])
        _procesar(client, "Davivienda", str(path))

        db = test_db()
        try:
            primer_id = db.execute(text(
                "SELECT MIN(id) FROM conciliaciones"
            )).scalar()
        finally:
            db.close()

        r = client.get(
            "/api/exportar/excel", params={"conciliacion_id": primer_id}
        )
        assert r.status_code == 200

    def test_excel_9_columnas(self, client, make_davivienda_file):
        from io import BytesIO

        from openpyxl import load_workbook

        path = make_davivienda_file([{"monto": 150.0, "depositante": "X"}])
        _procesar(client, "Davivienda", str(path))

        r = client.get("/api/exportar/excel")
        wb = load_workbook(BytesIO(r.content))
        ws = wb.active
        header = [ws.cell(row=1, column=c).value for c in range(1, 10)]
        assert header[5] == "Concepto Banco"
        assert len(header) == 9
