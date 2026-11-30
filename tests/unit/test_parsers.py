"""Tests unitarios de parsers de banco y registro (despacho)."""

import pytest

from app.parsers.registry import PARSERS_BANCO, parse_banco

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------------------
# registry: despacho
# ---------------------------------------------------------------------------
class TestRegistry:
    def test_cuatro_bancos_registrados(self):
        assert set(PARSERS_BANCO.keys()) == {
            "davivienda", "agricola", "promerica", "bac",
        }

    def test_despacho_insensible_a_mayusculas(self, make_davivienda_file):
        path = make_davivienda_file([{"monto": 100.0, "depositante": "X"}])
        for nombre in ["Davivienda", "DAVIVIENDA", "davivienda", " Davivienda "]:
            movs = parse_banco(nombre, str(path))
            assert len(movs) == 1

    @pytest.mark.parametrize("nombre", ["bbva", "banesco", "", None, "  "])
    def test_banco_desconocido_lanza_valueerror(self, nombre):
        with pytest.raises(ValueError) as exc:
            parse_banco(nombre, "no_importa.xls")
        assert "no soportado" in str(exc.value)
        assert "davivienda" in str(exc.value)  # lista bancos disponibles


# ---------------------------------------------------------------------------
# parse_davivienda
# ---------------------------------------------------------------------------
class TestDavivienda:
    def test_extrae_abonos_positivos(self, make_davivienda_file):
        path = make_davivienda_file([
            {"monto": 150.0, "depositante": "EMPRESA DEMO", "fecha": "01/10/2026"},
            {"monto": 200.0, "depositante": "OTRA COSA", "fecha": "02/10/2026"},
        ])
        movs = parse_banco("davivienda", str(path))
        assert len(movs) == 2
        assert movs[0]["monto_abono"] == 150.0
        assert movs[0]["concepto_original"] == "EMPRESA DEMO"
        assert movs[0]["banco"] == "Davivienda"
        assert movs[0]["fecha"] == "01/10/2026"

    def test_filtra_abonos_cero(self, make_davivienda_file):
        # Solo agrega movimientos con monto > 0; el factory solo escribe >0.
        # Verificamos que un archivo con 1 movimiento devuelve 1.
        path = make_davivienda_file([{"monto": 0.01}])
        movs = parse_banco("davivienda", str(path))
        assert len(movs) == 1

    def test_archivo_invalido_lanza_valueerror(self, tmp_path):
        import pandas as pd
        path = tmp_path / "malformato.xls"
        pd.DataFrame([["a", "b"], ["c", "d"]]).to_excel(path, index=False, header=False)
        with pytest.raises(ValueError, match="Davivienda"):
            parse_banco("davivienda", str(path))


# ---------------------------------------------------------------------------
# parse_agricola
# ---------------------------------------------------------------------------
class TestAgricola:
    def test_extrae_abonos(self, make_agricola_file):
        path = make_agricola_file([
            {"concepto": "TRANSF. EMPRESA DEMO", "monto": 150.0},
            {"concepto": "REMESA JUAN PEREZ", "monto": 75.0},
        ])
        movs = parse_banco("agricola", str(path))
        assert len(movs) == 2
        assert movs[0]["banco"] == "Agricola"
        assert movs[0]["concepto_original"] == "TRANSF. EMPRESA DEMO"
        assert movs[1]["monto_abono"] == 75.0

    def test_archivo_invalido_lanza_valueerror(self, tmp_path):
        import pandas as pd
        path = tmp_path / "malformato.xls"
        pd.DataFrame([["a", "b"], ["c", "d"]]).to_excel(path, index=False, header=False)
        with pytest.raises(ValueError, match="Agricola"):
            parse_banco("agricola", str(path))


# ---------------------------------------------------------------------------
# parse_promerica
# ---------------------------------------------------------------------------
class TestPromerica:
    def test_extrae_creditos_y_numero_factura(self, make_promerica_file):
        path = make_promerica_file([
            {"concepto": "Pago dte 16687", "monto": 100.0},
            {"concepto": "Deposito en Cuenta", "monto": 50.0},
        ])
        movs = parse_banco("promerica", str(path))
        assert len(movs) == 2
        assert movs[0]["numero_factura_banco"] == "16687"
        assert movs[1]["numero_factura_banco"] is None
        assert movs[0]["banco"] == "Promerica"

    def test_extraer_numero_factura_patrones(self):
        from app.parsers.bank_promerica import extraer_numero_factura

        assert extraer_numero_factura("Pago dte 16687") == "16687"
        assert extraer_numero_factura("PAGO CF. NO. 17630") == "17630"
        assert extraer_numero_factura("pago factura 16473") == "16473"
        assert extraer_numero_factura("Deposito en Cuenta Corriente") is None
        assert extraer_numero_factura("") is None
        assert extraer_numero_factura(None) is None

    def test_archivo_invalido_lanza_valueerror(self, tmp_path):
        import pandas as pd
        path = tmp_path / "malformato.xls"
        pd.DataFrame([["a", "b"], ["c", "d"]]).to_excel(path, index=False, header=False)
        with pytest.raises(ValueError, match="Promerica"):
            parse_banco("promerica", str(path))


# ---------------------------------------------------------------------------
# parse_bac
# ---------------------------------------------------------------------------
class TestBAC:
    def test_extrae_creditos(self, make_bac_file):
        path = make_bac_file([
            {"concepto": "TEF DE CLAUDIA ELENA ROSALES", "monto": 150.0},
            {"concepto": "DEPOSITO EFECTIVO", "monto": 80.0, "fecha": "02/10/2026"},
        ])
        movs = parse_banco("bac", str(path))
        assert len(movs) == 2
        assert movs[0]["banco"] == "BAC"
        assert movs[0]["documento"] == "TF"  # codigo de tipo

    def test_dos_puntos_reemplazado_por_espacio(self, make_bac_file):
        """Regresión: 'DE:CLAUDIA' -> 'DE CLAUDIA' (no 'DECLAUDIA')."""
        path = make_bac_file([{"concepto": "TEF DE:CLAUDIA ELENA", "monto": 10.0}])
        movs = parse_banco("bac", str(path))
        assert movs[0]["concepto_original"] == "TEF DE CLAUDIA ELENA"

    def test_punto_reemplazado_por_espacio(self, make_bac_file):
        path = make_bac_file([{"concepto": "DEP.RAPIBAC JUAN", "monto": 10.0}])
        movs = parse_banco("bac", str(path))
        assert movs[0]["concepto_original"] == "DEP RAPIBAC JUAN"

    def test_filtra_fecha_invalida(self, make_bac_file):
        """Filas sin fecha DD/MM/YYYY (Cuadro de Resumen) se excluyen."""
        path = make_bac_file([
            {"concepto": "VALIDO", "monto": 10.0, "fecha": "01/10/2026"},
            {"concepto": "TOTAL", "monto": 999.0, "fecha": "Totales"},
        ])
        movs = parse_banco("bac", str(path))
        assert len(movs) == 1
        assert movs[0]["concepto_original"] == "VALIDO"

    def test_extraer_numero_factura_solo_keyword(self):
        from app.parsers.bank_bac import extraer_numero_factura

        # Con keyword -> extrae
        assert extraer_numero_factura("SERVICIO DTE 16368") == "16368"
        # Sin keyword (solo digitos sueltos) -> None (evita falsos positivos)
        assert extraer_numero_factura("PAGO 16368") is None
        assert extraer_numero_factura("TEF DE CLAUDIA 12345") is None
        assert extraer_numero_factura("") is None
        assert extraer_numero_factura(None) is None

    def test_archivo_invalido_lanza_valueerror(self, tmp_path):
        import pandas as pd
        path = tmp_path / "malformato.xls"
        pd.DataFrame([["a", "b"], ["c", "d"]]).to_excel(path, index=False, header=False)
        with pytest.raises(ValueError, match="BAC"):
            parse_banco("bac", str(path))


# ---------------------------------------------------------------------------
# parse_erp_facturas
# ---------------------------------------------------------------------------
class TestERP:
    def test_extrae_facturas_pendientes(self, make_erp_file):
        path = make_erp_file([
            {"numero_factura": "FAC001", "codigo_cliente": "C001",
             "razon_social": "EMPRESA DEMO", "saldo": 150.0},
            {"numero_factura": "FAC002", "codigo_cliente": "C002",
             "razon_social": "OTRA EMPRESA", "saldo": 200.0},
        ])
        from app.parsers.erp_parser import parse_erp_facturas

        facturas = parse_erp_facturas(str(path))
        assert len(facturas) == 2
        assert facturas[0]["numero_factura"] == "FAC001"
        assert facturas[0]["saldo_pendiente"] == 150.0
        assert facturas[0]["codigo_cliente"] == "C001"

    def test_filtra_saldo_cero(self, make_erp_file):
        path = make_erp_file([
            {"numero_factura": "FAC001", "codigo_cliente": "C001",
             "razon_social": "X", "saldo": 150.0},
            {"numero_factura": "FAC002", "codigo_cliente": "C001",
             "razon_social": "X", "saldo": 0.0},
        ])
        from app.parsers.erp_parser import parse_erp_facturas

        facturas = parse_erp_facturas(str(path))
        assert len(facturas) == 1
        assert facturas[0]["numero_factura"] == "FAC001"

    def test_archivo_sin_columna_saldo_lanza_valueerror(self, tmp_path):
        import pandas as pd
        from app.parsers.erp_parser import parse_erp_facturas

        path = tmp_path / "sin_saldo.xlsx"
        pd.DataFrame([
            ["Número de factura", "Código de cliente"],
            ["F1", "C1"],
        ]).to_excel(path, index=False, header=False)
        with pytest.raises(ValueError, match="saldo"):
            parse_erp_facturas(str(path))
