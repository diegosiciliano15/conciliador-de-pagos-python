"""Tests unitarios de app.services.conciliador.conciliar."""

import pytest

from app.services.conciliador import _construir_grupos, conciliar

pytestmark = pytest.mark.unit

CLAVES_RESULTADO = {
    "banco", "fecha", "referencia", "depositante_original", "monto",
    "codigo_cliente", "razon_social", "total_establecimientos",
    "facturas_sugeridas", "estado", "metodo_match", "tokens_banco",
}


def _mov(concepto, monto, **extra):
    m = {
        "banco": "Davivienda",
        "fecha": "01/10/2026",
        "referencia": "REF001",
        "documento": "",
        "concepto_original": concepto,
        "monto_abono": monto,
    }
    m.update(extra)
    return m


# ---------------------------------------------------------------------------
# _construir_grupos
# ---------------------------------------------------------------------------
class TestConstruirGrupos:
    def test_agrupa_por_razon(self, facturas_ejemplo):
        grupos = _construir_grupos(facturas_ejemplo)
        # FAC001 y FAC003 comparten razon -> 1 grupo; FAC002 aparte.
        # Nota: clean_text deja "DE" de "S.A. DE C.V." (orden de sufijos).
        assert len(grupos) == 2
        g_demo = grupos["EMPRESA DEMO DE"]
        assert set(g_demo["codigos"]) == {"C001"}
        assert len(g_demo["facturas"]) == 2

    def test_codigo_como_id_si_no_hay_razon(self):
        facturas = [{
            "numero_factura": "F1",
            "codigo_cliente": "C9",
            "razon_social": "",
            "razon_social_limpia": "",
            "saldo_pendiente": 10.0,
        }]
        grupos = _construir_grupos(facturas)
        assert "C9" in grupos

    def test_sin_agrupar_por_razon(self, monkeypatch):
        monkeypatch.setattr("app.services.conciliador.AGRUPAR_POR_RAZON", False)
        facturas = [
            {"numero_factura": "F1", "codigo_cliente": "C1",
             "razon_social": "MISMA RAZON", "razon_social_limpia": "MISMA RAZON",
             "saldo_pendiente": 10.0},
            {"numero_factura": "F2", "codigo_cliente": "C2",
             "razon_social": "MISMA RAZON", "razon_social_limpia": "MISMA RAZON",
             "saldo_pendiente": 20.0},
        ]
        grupos = _construir_grupos(facturas)
        assert set(grupos.keys()) == {"C1", "C2"}


# ---------------------------------------------------------------------------
# conciliar: semaforo
# ---------------------------------------------------------------------------
class TestConciliarSemaforo:
    def test_verde_monto_exacto_por_nombre(self, facturas_ejemplo):
        movs = [_mov("TEF DE EMPRESA DEMO SAC", 150.0)]
        resultados, grupos = conciliar(movs, facturas_ejemplo)
        r = resultados[0]
        assert r["estado"] == "VERDE"
        assert len(r["facturas_sugeridas"]) == 1
        assert r["facturas_sugeridas"][0]["factura"] == "FAC001"
        assert r["codigo_cliente"] == "C001"

    def test_amarillo_grupo_asignado_sin_match_monto(self, facturas_ejemplo):
        # Alias fuerza la asignacion del grupo; monto no cuadra con nada
        alias_map = {"CLIENTE FANTASMA UNICO": "C001"}
        movs = [_mov("CLIENTE FANTASMA UNICO", 999.0)]
        resultados, _ = conciliar(movs, facturas_ejemplo, alias_map)
        r = resultados[0]
        assert r["estado"] == "AMARILLO"
        assert r["facturas_sugeridas"] == []
        # 999 > 200 pendientes del grupo -> EXCEDE_PENDIENTE
        assert "EXCEDE_PENDIENTE" in r["metodo_match"]

    def test_rojo_sin_evidencia(self, facturas_ejemplo):
        movs = [_mov("DEPOSITO MANUAL SIN NOMBRE", 123.45)]
        resultados, _ = conciliar(movs, facturas_ejemplo)
        assert resultados[0]["estado"] == "ROJO"
        assert resultados[0]["codigo_cliente"] is None

    def test_verde_por_monto_exacto_global(self, facturas_ejemplo):
        # Concepto sin nombre pero monto unico en el ERP
        movs = [_mov("DEPOSITO EN EFECTIVO", 200.0)]
        resultados, _ = conciliar(movs, facturas_ejemplo)
        r = resultados[0]
        assert r["estado"] == "VERDE"
        assert r["facturas_sugeridas"][0]["factura"] == "FAC002"

    def test_amarillo_excede_pendiente(self, facturas_ejemplo):
        # Grupo demo tiene 150+50=200 pendientes; 5000 los excede
        alias_map = {"CLIENTE FANTASMA UNICO": "C001"}
        movs = [_mov("CLIENTE FANTASMA UNICO", 5000.0)]
        resultados, _ = conciliar(movs, facturas_ejemplo, alias_map)
        r = resultados[0]
        assert r["estado"] == "AMARILLO"
        assert "EXCEDE_PENDIENTE" in r["metodo_match"]

    def test_amarillo_sin_coincidencia(self, facturas_ejemplo):
        # Monto 100 no es factura unica (150/50) ni combo (200) y no excede
        alias_map = {"CLIENTE FANTASMA UNICO": "C001"}
        movs = [_mov("CLIENTE FANTASMA UNICO", 100.0)]
        resultados, _ = conciliar(movs, facturas_ejemplo, alias_map)
        r = resultados[0]
        assert r["estado"] == "AMARILLO"
        assert "SIN_COINCIDENCIA" in r["metodo_match"]


# ---------------------------------------------------------------------------
# conciliar: niveles
# ---------------------------------------------------------------------------
class TestNiveles:
    def test_nivel1_alias(self, facturas_ejemplo):
        alias_map = {"CLIENTE FANTASMA UNICO": "C002"}
        movs = [_mov("CLIENTE FANTASMA UNICO", 200.0)]
        resultados, _ = conciliar(movs, facturas_ejemplo, alias_map)
        r = resultados[0]
        assert r["estado"] == "VERDE"
        assert "ALIAS" in r["metodo_match"]

    def test_alias_codigo_inexistente_se_ignora(self, facturas_ejemplo):
        alias_map = {"ALGO RARO": "NOEXISTE"}
        # Monto que no casa con ninguna factura (50 si casa con FAC003)
        movs = [_mov("ALGO RARO", 777.0)]
        resultados, _ = conciliar(movs, facturas_ejemplo, alias_map)
        # El alias apunta a codigo inexistente -> se ignora, queda ROJO
        assert resultados[0]["estado"] == "ROJO"

    def test_nivel0_numero_factura_banco(self):
        # Numero de factura con 4+ digitos (el indice exige \d{4,})
        facturas = [{
            "numero_factura": "CCFE016687",
            "codigo_cliente": "C10",
            "razon_social": "EMPRESA NIVEL CERO",
            "razon_social_limpia": "EMPRESA NIVEL CERO",
            "nombre_establecimiento": "",
            "saldo_pendiente": 150.0,
        }]
        movs = [_mov("PAGO DTE 16687", 150.0, numero_factura_banco="16687")]
        resultados, _ = conciliar(movs, facturas)
        r = resultados[0]
        assert r["estado"] == "VERDE"
        assert "NUMERO_FACTURA" in r["metodo_match"]
        assert r["facturas_sugeridas"][0]["factura"] == "CCFE016687"

    def test_nivel0_factura_no_encontrada(self, facturas_ejemplo):
        movs = [_mov("PAGO DTE 99999", 100.0, numero_factura_banco="99999")]
        resultados, _ = conciliar(movs, facturas_ejemplo)
        r = resultados[0]
        assert r["estado"] == "ROJO"
        assert "FACTURA_NO_ENCONTRADA" in r["metodo_match"]

    def test_nivel0_pago_parcial_fuerza_amarillo(self):
        # Cita factura de 150 pero deposita 50 -> parcial, no VERDE
        facturas = [{
            "numero_factura": "CCFE016687",
            "codigo_cliente": "C10",
            "razon_social": "EMPRESA NIVEL CERO",
            "razon_social_limpia": "EMPRESA NIVEL CERO",
            "nombre_establecimiento": "",
            "saldo_pendiente": 150.0,
        }]
        movs = [_mov("PAGO DTE 16687", 50.0, numero_factura_banco="16687")]
        resultados, _ = conciliar(movs, facturas)
        r = resultados[0]
        assert r["estado"] == "AMARILLO"
        assert r["facturas_sugeridas"][0]["factura"] == "CCFE016687"


# ---------------------------------------------------------------------------
# conciliar: facturas una sola vez
# ---------------------------------------------------------------------------
class TestFacturasUnaSolaVez:
    def test_no_repite_factura(self, facturas_ejemplo):
        """Dos depositos del mismo monto: cada uno lleva factura distinta."""
        movs = [
            _mov("TEF DE EMPRESA DEMO SAC", 150.0),
            _mov("TEF DE EMPRESA DEMO SAC", 150.0),
        ]
        resultados, _ = conciliar(movs, facturas_ejemplo)
        f1 = resultados[0]["facturas_sugeridas"]
        f2 = resultados[1]["facturas_sugeridas"]
        # Solo FAC001 vale 150; el segundo no debe repetirla
        if f1 and f2:
            assert f1[0]["factura"] != f2[0]["factura"]


# ---------------------------------------------------------------------------
# conciliar: estructura del resultado
# ---------------------------------------------------------------------------
class TestEstructura:
    def test_claves_exactas(self, facturas_ejemplo, movimiento_ejemplo):
        resultados, _ = conciliar([movimiento_ejemplo], facturas_ejemplo)
        assert set(resultados[0].keys()) == CLAVES_RESULTADO

    def test_concepto_original_conservado(self, facturas_ejemplo):
        movs = [_mov("TEF DE ALGO:RARO", 10.0)]
        resultados, _ = conciliar(movs, facturas_ejemplo)
        assert resultados[0]["depositante_original"] == "TEF DE ALGO:RARO"

    def test_monto_preservado(self, facturas_ejemplo):
        movs = [_mov("X", 123.45)]
        resultados, _ = conciliar(movs, facturas_ejemplo)
        assert resultados[0]["monto"] == 123.45

    def test_lista_vacia(self):
        resultados, grupos = conciliar([], [])
        assert resultados == []
        assert grupos == {}

    def test_alias_map_default_none(self, facturas_ejemplo, movimiento_ejemplo):
        # Sin alias_map explicito no debe fallar
        resultados, _ = conciliar([movimiento_ejemplo], facturas_ejemplo, None)
        assert len(resultados) == 1


# ---------------------------------------------------------------------------
# regresiones conocidas
# ---------------------------------------------------------------------------
class TestRegresiones:
    def test_concepto_con_dos_puntos_no_fusiona(self, facturas_ejemplo):
        """BAC: 'DE:CLAUDIA' debe limpiarse a 'DECLAUDIA' via clean_text."""
        movs = [_mov("TEF DE:CLAUDIA ELENA ROSALES L", 77.0)]
        resultados, _ = conciliar(movs, facturas_ejemplo)
        # No debe casar con EMPRESA DEMO
        assert resultados[0]["estado"] == "ROJO"

    def test_grupo_varios_establecimientos(self):
        """2 codigos con la misma razon -> mismo grupo, monto combinado."""
        facturas = [
            {"numero_factura": "F1", "codigo_cliente": "C1",
             "razon_social": "ALFA BETA CONSTRUCTORA", "razon_social_limpia": "ALFA BETA",
             "nombre_establecimiento": "Local A", "saldo_pendiente": 100.0},
            {"numero_factura": "F2", "codigo_cliente": "C2",
             "razon_social": "ALFA BETA CONSTRUCTORA", "razon_social_limpia": "ALFA BETA",
             "nombre_establecimiento": "Local B", "saldo_pendiente": 50.0},
        ]
        # Alias fuerza el grupo; el monto 150 = 100+50 combina ambos
        alias_map = {"PAGO ALFA BETA": "C1"}
        movs = [_mov("PAGO ALFA BETA", 150.0)]
        resultados, grupos = conciliar(movs, facturas, alias_map)
        assert len(grupos) == 1
        r = resultados[0]
        assert r["estado"] == "VERDE"
        assert len(r["facturas_sugeridas"]) == 2
        assert r["total_establecimientos"] == 2
