"""
Regresiones de los bugs encontrados en la Fase 4 de testing.

Todos fueron corregidos; estos tests evitan que reaparezcan.
"""

import io
import os
import tempfile

import pytest

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------------------
# BUG 1/8/9 (corregido): ERP invalido -> 400 con JSON, no 500
# ---------------------------------------------------------------------------
class TestERPInvalido400:
    def _procesar_erp_basura(self, client, erp_content: bytes):
        import pandas as pd

        rows = [
            ["BANCO DAVIVIENDA", "", "", "", "", ""],
            ["No.", "Fecha", "T.T", "Referencia", "Abono", "Abonado por"],
            ["1", "01/10/2026", "TEF", "R1", 100.0, "X"],
        ]
        buf = io.BytesIO()
        pd.DataFrame(rows).to_excel(buf, index=False, header=False)

        return client.post(
            "/api/procesar",
            data={"banco_nombre": "Davivienda"},
            files={
                "file_banco": ("b.xls", buf.getvalue()),
                "file_erp": ("e.xlsx", erp_content),
            },
        )

    def test_erp_basura_da_400_json(self, client):
        r = self._procesar_erp_basura(client, b"esto no es un excel")
        assert r.status_code == 400
        assert r.headers["content-type"].startswith("application/json")
        assert r.json()["status"] == "error"

    def test_erp_vacio_da_400(self, client):
        r = self._procesar_erp_basura(client, b"")
        assert r.status_code == 400
        assert r.json()["status"] == "error"

    def test_erp_sin_columnas_da_400(self, client):
        import pandas as pd

        buf = io.BytesIO()
        pd.DataFrame([["a", "b"], ["c", "d"]]).to_excel(
            buf, index=False, header=False
        )
        r = self._procesar_erp_basura(client, buf.getvalue())
        assert r.status_code == 400
        assert r.json()["status"] == "error"


# ---------------------------------------------------------------------------
# BUG 4 (corregido): GET / con ruta absoluta funciona con cualquier CWD
# ---------------------------------------------------------------------------
class TestRutaAbsolutaIndex:
    def test_index_con_cwd_distinto(self, client):
        orig = os.getcwd()
        try:
            os.chdir(tempfile.gettempdir())
            r = client.get("/")
            assert r.status_code == 200
            assert "<html" in r.text.lower()
        finally:
            os.chdir(orig)


# ---------------------------------------------------------------------------
# BUG 2/11 (corregido): la cache de pares ya no es estado global
# ---------------------------------------------------------------------------
class TestCachePorCorrida:
    def test_huella_invalida_cache_entre_datos_distintos(self):
        """Misma cache inyectada + facturas distintas -> se reconstruye."""
        from app.services.matching_engine import find_matching_facturas

        cache = {}

        def fac(cod, num, saldo):
            return {
                "codigo_cliente": cod,
                "numero_factura": num,
                "saldo_pendiente": saldo,
            }

        # Corrida 1: facturas de 60 -> cache con pares=120
        viejas = [fac("CX", "V1", 60.0), fac("CX", "V2", 60.0), fac("CX", "V3", 60.0)]
        r1 = find_matching_facturas(viejas, 180.0, cod_cliente="CX", cache_pares=cache)
        assert r1 is not None
        assert "CX" in cache

        # Corrida 2: ERP nuevo con montos distintos, MISMO codigo_cliente.
        # La huella detecta el cambio y reconstruye la cache.
        # (con la cache stale, 210-70=140 no estaria en {120} -> None)
        nuevas = [fac("CX", "N1", 70.0), fac("CX", "N2", 70.0), fac("CX", "N3", 70.0)]
        r2 = find_matching_facturas(nuevas, 210.0, cod_cliente="CX", cache_pares=cache)
        assert r2 is not None, "70*3=210 debe matchear con facturas nuevas"
        assert len(r2) == 3

    def test_sin_estado_global_en_el_modulo(self):
        """Regresion: matching_engine no debe exponer _cache_pares global."""
        from app.services import matching_engine

        assert not hasattr(matching_engine, "_cache_pares"), (
            "La cache global regreso; debe ser local a la corrida"
        )

    def test_conciliar_usa_cache_local(self):
        """conciliar() debe funcionar con su propia cache inyectada."""
        from app.services.conciliador import conciliar

        facturas = [{
            "numero_factura": "F1",
            "codigo_cliente": "C1",
            "razon_social": "EMPRESA X",
            "razon_social_limpia": "EMPRESA X",
            "nombre_establecimiento": "",
            "saldo_pendiente": 60.0,
        }, {
            "numero_factura": "F2",
            "codigo_cliente": "C1",
            "razon_social": "EMPRESA X",
            "razon_social_limpia": "EMPRESA X",
            "nombre_establecimiento": "",
            "saldo_pendiente": 60.0,
        }, {
            "numero_factura": "F3",
            "codigo_cliente": "C1",
            "razon_social": "EMPRESA X",
            "razon_social_limpia": "EMPRESA X",
            "nombre_establecimiento": "",
            "saldo_pendiente": 60.0,
        }]
        # El alias asigna el grupo; 180 = 60*3 fuerza el NIVEL 3 (pares),
        # que es el unico camino que usa la cache de la corrida.
        movs = [{
            "banco": "Davivienda",
            "fecha": "01/10/2026",
            "referencia": "R1",
            "concepto_original": "PAGO CLIENTE X",
            "monto_abono": 180.0,
        }]
        res, _ = conciliar(movs, facturas, {"PAGO CLIENTE X": "C1"})
        assert res[0]["estado"] == "VERDE"
        assert len(res[0]["facturas_sugeridas"]) == 3


# ---------------------------------------------------------------------------
# BUG 3 (corregido): alias con prioridad sobre NIVEL 0
# ---------------------------------------------------------------------------
class TestAliasPrioridadSobreNivel0:
    def test_alias_no_mezcla_factura_de_otro_grupo(self):
        from app.services.conciliador import conciliar

        facturas = [
            {
                "numero_factura": "CCFE016687",
                "codigo_cliente": "C10",
                "razon_social": "EMPRESA NIVEL CERO",
                "razon_social_limpia": "EMPRESA NIVEL CERO",
                "nombre_establecimiento": "",
                "saldo_pendiente": 150.0,
            },
            {
                "numero_factura": "FAC002",
                "codigo_cliente": "C002",
                "razon_social": "OTRA EMPRESA",
                "razon_social_limpia": "OTRA EMPRESA",
                "nombre_establecimiento": "",
                "saldo_pendiente": 150.0,
            },
        ]
        # Alias apunta a C002 pero el banco cita la factura de C10
        alias = {"PAGO DTE 16687": "C002"}
        movs = [{
            "banco": "Promerica",
            "fecha": "01/10/2026",
            "referencia": "R1",
            "concepto_original": "PAGO DTE 16687",
            "monto_abono": 150.0,
            "numero_factura_banco": "16687",
        }]
        res, _ = conciliar(movs, facturas, alias)
        r = res[0]

        # El alias manda: metodo ALIAS y factura del grupo del alias
        assert "ALIAS" in (r["metodo_match"] or "")
        for f in r["facturas_sugeridas"]:
            assert f["codigo_cliente"] == "C002", (
                f"Factura de {f['codigo_cliente']} mezclada con alias C002"
            )


# ---------------------------------------------------------------------------
# BUG 6/7 (corregido): movimientos incompletos no tumban la corrida
# ---------------------------------------------------------------------------
class TestEntradasInvalidas:
    def test_movimiento_sin_concepto(self):
        from app.services.conciliador import conciliar

        res, _ = conciliar([{"monto_abono": 10.0}], [])
        assert res[0]["estado"] in ("VERDE", "AMARILLO", "ROJO")
        assert res[0]["depositante_original"] == ""

    def test_monto_none(self):
        from app.services.conciliador import conciliar

        res, _ = conciliar([{
            "concepto_original": "X",
            "monto_abono": None,
            "fecha": "",
            "referencia": "",
        }], [])
        assert res[0]["estado"] == "ROJO"
        assert res[0]["monto"] == 0.0

    def test_movimiento_minimo(self):
        from app.services.conciliador import conciliar

        res, _ = conciliar([{}], [])
        assert res[0]["estado"] == "ROJO"


# ---------------------------------------------------------------------------
# BUG 5 (corregido): Ñ -> N en clean_text
# ---------------------------------------------------------------------------
class TestEnyeConvertida:
    def test_enye_convierte_a_n(self):
        from app.services.normalizer import clean_text

        assert clean_text("MUÑOZ") == clean_text("MUNOZ") == "MUNOZ"


# ---------------------------------------------------------------------------
# BUG 10 (corregido): alias con codigo vacio -> JSON amigable, no 422
# ---------------------------------------------------------------------------
class TestAliasVacioJsonAmigable:
    def test_alias_codigo_vacio_json_amigable(self, client):
        r = client.post(
            "/api/alias",
            data={"codigo_cliente": "", "alias_bancario": "ALGO"},
        )
        assert r.status_code == 200
        assert r.json()["status"] == "error"

    def test_alias_alias_vacio_json_amigable(self, client):
        r = client.post(
            "/api/alias",
            data={"codigo_cliente": "CUALQUIERA", "alias_bancario": ""},
        )
        assert r.status_code == 200
        assert r.json()["status"] == "error"
