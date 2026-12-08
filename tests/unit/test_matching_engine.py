"""Tests unitarios de app.services.matching_engine."""

import pytest

from app.services.matching_engine import (
    construir_indice_montos,
    construir_indice_palabras,
    evaluar_nombre,
    find_matching_facturas,
    tokenizar,
)

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------------------
# tokenizar
# ---------------------------------------------------------------------------
class TestTokenizar:
    def test_basico(self):
        assert tokenizar("EMPRESA DEMO SAC", set()) == {"EMPRESA", "DEMO", "SAC"}

    def test_stopwords_filtradas(self):
        assert tokenizar("DE LA EMPRESA", {"DE", "LA"}) == {"EMPRESA"}

    def test_tokens_cortos_filtrados(self):
        # Menos de 3 caracteres se descartan
        assert tokenizar("DE MO PA", set()) == set()

    def test_tokens_con_digitos_filtrados(self):
        assert tokenizar("FAC123 EMPRESA 45678 DEMO", set()) == {"EMPRESA", "DEMO"}

    def test_texto_vacio(self):
        assert tokenizar("", set()) == set()


# ---------------------------------------------------------------------------
# construir_indice_montos
# ---------------------------------------------------------------------------
class TestIndiceMontos:
    def test_indice_agrupa_por_saldo(self, facturas_ejemplo):
        indice = construir_indice_montos(facturas_ejemplo)
        assert 150.0 in indice
        assert indice[150.0][0]["codigo_cliente"] == "C001"
        assert 200.0 in indice
        assert 50.0 in indice

    def test_saldos_no_positivos_excluidos(self):
        facturas = [
            {"codigo_cliente": "C1", "numero_factura": "F1", "saldo_pendiente": 0.0},
            {"codigo_cliente": "C1", "numero_factura": "F2", "saldo_pendiente": -5.0},
        ]
        assert construir_indice_montos(facturas) == {}

    def test_lista_vacia(self):
        assert construir_indice_montos([]) == {}


# ---------------------------------------------------------------------------
# construir_indice_palabras
# ---------------------------------------------------------------------------
class TestIndicePalabras:
    def test_indice_invertido(self):
        grupos = {
            "G1": {"razon_social_limpia": "EMPRESA DEMO"},
            "G2": {"razon_social_limpia": "OTRA EMPRESA"},
        }
        indice = construir_indice_palabras(grupos, set())
        assert "EMPRESA" in indice
        assert set(indice["EMPRESA"]) == {"G1", "G2"}
        assert indice["DEMO"] == ["G1"]

    def test_grupos_sin_razon_omitidos(self):
        grupos = {"G1": {"razon_social_limpia": ""}}
        assert construir_indice_palabras(grupos, set()) == {}


# ---------------------------------------------------------------------------
# evaluar_nombre
# ---------------------------------------------------------------------------
class TestEvaluarNombre:
    def _preparar(self):
        grupos = {
            "G1": {"razon_social_limpia": "EMPRESA DEMO SAC"},
            "G2": {"razon_social_limpia": "OTRA EMPRESA LTDA"},
            "G3": {"razon_social_limpia": "COMERCIAL NADA QUE VER"},
        }
        indice = construir_indice_palabras(grupos, set())
        return indice, len(grupos)

    def test_ninguno_sin_tokens(self):
        indice, total = self._preparar()
        res = evaluar_nombre(set(), indice, total)
        assert res["estado"] == "NINGUNO"

    def test_ninguno_indice_vacio(self):
        res = evaluar_nombre({"EMPRESA"}, {}, 3)
        assert res["estado"] == "NINGUNO"

    def test_total_clientes_cero(self):
        res = evaluar_nombre({"EMPRESA"}, {"EMPRESA": ["G1"]}, 0)
        assert res["estado"] == "NINGUNO"

    def test_fuerte_dos_palabras(self):
        indice, total = self._preparar()
        res = evaluar_nombre({"EMPRESA", "DEMO"}, indice, total)
        # 2 palabras compartidas con G1, cobertura 100% -> FUERTE
        assert res["estado"] == "FUERTE"
        assert res["mejor_cod"] == "G1"

    def test_debil_una_palabra(self):
        indice, total = self._preparar()
        res = evaluar_nombre({"DEMO", "ZZZZZZ"}, indice, total)
        # Solo 1 palabra coincide -> DEBIL (no llega a MIN_PALABRAS)
        assert res["estado"] == "DEBIL"
        assert res["conteo"] == 1

    def test_ambiguo_empate(self):
        grupos = {
            "G1": {"razon_social_limpia": "EMPRESA ALPHA"},
            "G2": {"razon_social_limpia": "EMPRESA BRAVO"},
        }
        indice = construir_indice_palabras(grupos, set())
        res = evaluar_nombre({"EMPRESA"}, indice, 2)
        # EMPRESA esta en ambos con el mismo peso -> empate exacto
        assert res["estado"] == "AMBIGUO"
        assert res["ambiguo"] is True

    def test_palabra_larga_detectada(self):
        indice, total = self._preparar()
        # "DEMO" tiene 4 letras < MIN_PALABRA_SIGNIFICATIVA (6) -> False
        res = evaluar_nombre({"DEMO"}, indice, total)
        assert res["palabra_larga"] is False
        # "EMPRESA" tiene 7 letras >= 6 -> True
        res2 = evaluar_nombre({"EMPRESA"}, indice, total)
        assert res2["palabra_larga"] is True


# ---------------------------------------------------------------------------
# find_matching_facturas
# ---------------------------------------------------------------------------
def _fac(cod, num, saldo):
    return {
        "codigo_cliente": cod,
        "numero_factura": num,
        "saldo_pendiente": saldo,
        "razon_social": "X",
        "nombre_establecimiento": "",
    }


class TestFindMatching:
    def test_sin_facturas(self):
        assert find_matching_facturas([], 100.0) is None

    def test_monto_cero_o_negativo(self, facturas_ejemplo):
        assert find_matching_facturas(facturas_ejemplo, 0.0) is None
        assert find_matching_facturas(facturas_ejemplo, -10.0) is None

    def test_match_una_factura(self, facturas_ejemplo):
        res = find_matching_facturas(facturas_ejemplo, 150.0)
        assert res is not None
        assert len(res) == 1
        assert res[0]["factura"] == "FAC001"
        assert res[0]["monto"] == 150.0

    def test_match_dos_facturas(self):
        facturas = [_fac("C1", "F1", 100.0), _fac("C1", "F2", 50.0)]
        res = find_matching_facturas(facturas, 150.0)
        assert res is not None
        assert len(res) == 2
        assert {f["factura"] for f in res} == {"F1", "F2"}

    def test_match_tres_facturas(self):
        facturas = [_fac("C1", "F1", 100.0), _fac("C1", "F2", 50.0), _fac("C1", "F3", 25.0)]
        res = find_matching_facturas(facturas, 175.0)
        assert res is not None
        assert len(res) == 3

    def test_sin_match(self, facturas_ejemplo):
        assert find_matching_facturas(facturas_ejemplo, 999.99) is None

    def test_tolerancia_centavos(self):
        facturas = [_fac("C1", "F1", 100.0)]
        # Diferencia de 0.005 <= tolerancia 0.01
        assert find_matching_facturas(facturas, 100.005) is not None

    def test_saldos_cero_ignorados(self):
        facturas = [_fac("C1", "F1", 0.0), _fac("C1", "F2", 100.0)]
        res = find_matching_facturas(facturas, 0.0)
        assert res is None

    def test_excluidas_filtra(self):
        facturas = [_fac("C1", "F1", 100.0), _fac("C1", "F2", 100.0)]
        excluidas = {"C1|F1"}
        res = find_matching_facturas(facturas, 100.0, excluidas=excluidas)
        assert res is not None
        assert len(res) == 1
        assert res[0]["factura"] == "F2"

    def test_excluidas_todas(self):
        facturas = [_fac("C1", "F1", 100.0)]
        assert find_matching_facturas(facturas, 100.0, excluidas={"C1|F1"}) is None

    def test_excluidas_no_usa_cache_pares(self):
        """Con excluidas, la cache inyectada NO debe usarse (stale)."""
        # Precargar la cache de la corrida con datos viejos (60*3 -> pares=120)
        cache = {}
        viejas = [_fac("C1", "V1", 60.0), _fac("C1", "V2", 60.0), _fac("C1", "V3", 60.0)]
        find_matching_facturas(viejas, 180.0, cod_cliente="C1", cache_pares=cache)
        assert "C1" in cache

        # Envenenar la cache (formato huella+pares): si se usara stale,
        # 180-70=110 casaria y traria N1 (excluida). Debe devolver None.
        cache["C1"] = (("stale",), {110.0: "C1|N1+C1|N2"})
        nuevas = [_fac("C1", "N1", 70.0), _fac("C1", "N2", 70.0), _fac("C1", "N3", 70.0)]
        res = find_matching_facturas(
            nuevas, 180.0, cod_cliente="C1", excluidas={"C1|N1"}, cache_pares=cache
        )
        assert res is None

    def test_cache_pares_se_construye(self):
        """Sin excluidas, la cache inyectada se construye para cod_cliente."""
        cache = {}
        facturas = [_fac("C1", "F1", 60.0), _fac("C1", "F2", 60.0), _fac("C1", "F3", 60.0)]
        # 180 = 60+60+60 -> fuerza NIVEL 3 (meet-in-the-middle) que usa cache
        res = find_matching_facturas(facturas, 180.0, cod_cliente="C1", cache_pares=cache)
        assert res is not None
        assert len(res) == 3
        assert "C1" in cache

    def test_sin_cache_pares_funciona(self):
        """Sin cache_pares (llamada aislada) el NIVEL 3 sigue funcionando."""
        facturas = [_fac("C1", "F1", 60.0), _fac("C1", "F2", 60.0), _fac("C1", "F3", 60.0)]
        res = find_matching_facturas(facturas, 180.0, cod_cliente="C1")
        assert res is not None
        assert len(res) == 3
