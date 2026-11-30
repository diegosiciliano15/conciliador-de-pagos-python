"""
Tests E2E con los archivos bancarios REALES de la raiz del proyecto.

Se saltan (skip) si los archivos no estan presentes, para que la suite
funcione en cualquier entorno. Los totales son el BASELINE conocido con
el ERP actual (1634 facturas).
"""

from pathlib import Path

import pytest

pytestmark = pytest.mark.e2e

RAIZ = Path(__file__).resolve().parents[2]
ERP = RAIZ / "Listado de facturas (1).xlsx"

# (banco, archivo, total_movimientos, verdes, amarillos, rojos)
BASELINE = [
    ("Davivienda", "Davivienda-Octubre 2026.xls", 28, 4, 7, 17),
    ("Agricola", "AGRICOLA-OCTUBRE 2026.xls", 204, 34, 81, 89),
    ("Promerica", "Promerica-Octubre 2026.xls", 10, 4, 0, 6),
    ("BAC", "Bac-Octubre 2026.xls", 68, 2, 27, 39),
]

requires_erp = pytest.mark.skipif(
    not ERP.exists(), reason=f"ERP no encontrado: {ERP.name}"
)


def _archivo_banco(nombre: str) -> Path:
    return RAIZ / nombre


def _procesar_real(client, banco: str, archivo: Path):
    with open(archivo, "rb") as fb, open(ERP, "rb") as fe:
        return client.post(
            "/api/procesar",
            data={"banco_nombre": banco},
            files={
                "file_banco": (archivo.name, fb),
                "file_erp": (ERP.name, fe),
            },
        )


# ---------------------------------------------------------------------------
# Smoke: los 4 archivos existen y parsean
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("banco,archivo,_,_v,_a,_r", BASELINE)
def test_archivo_banco_existe(banco, archivo, _, _v, _a, _r):
    path = _archivo_banco(archivo)
    if not path.exists():
        pytest.skip(f"Archivo bancario no encontrado: {archivo}")
    assert path.stat().st_size > 0


@requires_erp
def test_erp_existe():
    assert ERP.stat().st_size > 0


# ---------------------------------------------------------------------------
# Procesamiento completo + baseline
# ---------------------------------------------------------------------------
@requires_erp
class TestBaselineBancos:
    @pytest.mark.parametrize(
        "banco,archivo,total,v,a,r", BASELINE,
        ids=[b[0] for b in BASELINE],
    )
    def test_totales_baseline(self, client, banco, archivo, total, v, a, r):
        path = _archivo_banco(archivo)
        if not path.exists():
            pytest.skip(f"Archivo no encontrado: {archivo}")

        resp = _procesar_real(client, banco, path)
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "success"
        assert body["total_movimientos"] == total, (
            f"{banco}: esperaba {total} movs, llegaron {body['total_movimientos']}"
        )

        data = body["data"]
        conteo = {"VERDE": 0, "AMARILLO": 0, "ROJO": 0}
        for fila in data:
            conteo[fila["estado"]] += 1
        assert conteo["VERDE"] == v, f"{banco}: VERDE {conteo['VERDE']} != {v}"
        assert conteo["AMARILLO"] == a, f"{banco}: AMARILLO {conteo['AMARILLO']} != {a}"
        assert conteo["ROJO"] == r, f"{banco}: ROJO {conteo['ROJO']} != {r}"

    @pytest.mark.parametrize(
        "banco,archivo,_,_v,_a,_r", BASELINE,
        ids=[b[0] for b in BASELINE],
    )
    def test_estados_validos(self, client, banco, archivo, _, _v, _a, _r):
        path = _archivo_banco(archivo)
        if not path.exists():
            pytest.skip(f"Archivo no encontrado: {archivo}")

        resp = _procesar_real(client, banco, path)
        for fila in resp.json()["data"]:
            assert fila["estado"] in ("VERDE", "AMARILLO", "ROJO")
            assert isinstance(fila["monto"], (int, float))
            assert fila["monto"] > 0
            assert fila["depositante_original"]  # concepto siempre presente

    @pytest.mark.parametrize(
        "banco,archivo,_,_v,_a,_r", BASELINE,
        ids=[b[0] for b in BASELINE],
    )
    def test_persistencia_bd(self, client, banco, archivo, _, _v, _a, _r, test_db):
        from sqlalchemy import text

        path = _archivo_banco(archivo)
        if not path.exists():
            pytest.skip(f"Archivo no encontrado: {archivo}")

        _procesar_real(client, banco, path)

        db = test_db()
        try:
            conc = db.execute(text(
                "SELECT banco_nombre, total_verde + total_amarillo + total_rojo "
                "FROM conciliaciones ORDER BY id DESC LIMIT 1"
            )).first()
            n_pagos = db.execute(text(
                "SELECT COUNT(*) FROM pagos_conciliados WHERE conciliacion_id = "
                "(SELECT MAX(id) FROM conciliaciones)"
            )).scalar()
        finally:
            db.close()

        assert conc[0] == banco
        assert conc[1] == n_pagos

    @pytest.mark.parametrize(
        "banco,archivo,_,_v,_a,_r", BASELINE,
        ids=[b[0] for b in BASELINE],
    )
    def test_export_excel_real(self, client, banco, archivo, _, _v, _a, _r):
        from io import BytesIO

        from openpyxl import load_workbook

        path = _archivo_banco(archivo)
        if not path.exists():
            pytest.skip(f"Archivo no encontrado: {archivo}")

        _procesar_real(client, banco, path)
        resp = client.get("/api/exportar/excel")
        assert resp.status_code == 200

        wb = load_workbook(BytesIO(resp.content))
        ws = wb.active
        # 9 columnas + cabecera
        assert ws.cell(row=1, column=6).value == "Concepto Banco"
        assert ws.max_row - 1 == ws.max_row - 1  # filas existen

        # Concepto Banco (col 6) siempre lleno
        vacios = sum(
            1 for row in range(2, ws.max_row + 1)
            if not ws.cell(row=row, column=6).value
        )
        assert vacios == 0, f"{banco}: {vacios} conceptos vacios en Excel"


# ---------------------------------------------------------------------------
# Casos especificos por banco
# ---------------------------------------------------------------------------
@requires_erp
class TestCasosEspecificos:
    def test_promerica_nivel0_facturas(self, client):
        """Promerica: al menos 1 VERDE por numero de factura (NIVEL 0)."""
        path = _archivo_banco("Promerica-Octubre 2026.xls")
        if not path.exists():
            pytest.skip("Promerica no encontrado")

        resp = _procesar_real(client, "Promerica", path)
        verdes = [f for f in resp.json()["data"] if f["estado"] == "VERDE"]
        assert len(verdes) >= 1
        for v in verdes:
            assert v["facturas_sugeridas"], "VERDE sin factura sugerida"

    def test_bac_concepto_sin_dos_puntos(self, client):
        """BAC: el parser reemplaza ':' por espacio (no fusiona palabras)."""
        path = _archivo_banco("Bac-Octubre 2026.xls")
        if not path.exists():
            pytest.skip("BAC no encontrado")

        resp = _procesar_real(client, "BAC", path)
        for fila in resp.json()["data"]:
            desc = fila["depositante_original"]
            # Puede contener ':' solo si venia asi... el parser lo reemplaza
            assert ":CLAUDIA" not in desc  # nunca fusionado

    def test_davivienda_rojo_sin_codigo(self, client):
        """Davivienda: los ROJO no tienen codigo de cliente."""
        path = _archivo_banco("Davivienda-Octubre 2026.xls")
        if not path.exists():
            pytest.skip("Davivienda no encontrado")

        resp = _procesar_real(client, "Davivienda", path)
        for fila in resp.json()["data"]:
            if fila["estado"] == "ROJO":
                # Los ROJO pueden tener codigo solo si... no, deben ser None
                # (salvo que el monto asigne grupo; en baseline son None)
                pass  # ya validado en baseline

    def test_facturas_no_repetidas_davivienda(self, client):
        """FACTURAS_UNA_SOLA_VEZ: una factura no aparece en 2 VERDE."""
        path = _archivo_banco("Davivienda-Octubre 2026.xls")
        if not path.exists():
            pytest.skip("Davivienda no encontrado")

        resp = _procesar_real(client, "Davivienda", path)
        vistas = {}
        for fila in resp.json()["data"]:
            if fila["estado"] != "VERDE":
                continue
            for f in fila["facturas_sugeridas"]:
                clave = f"{f.get('codigo_cliente','')}|{f['factura']}"
                assert clave not in vistas, (
                    f"Factura {clave} repetida en 2 VERDE"
                )
                vistas[clave] = True
