"""
Fixtures compartidas para toda la suite.

Aislamiento de base de datos: cada test usa un SQLite temporal (tmp_path)
parcheando engine/SessionLocal en app.database.models y app.main, de modo
que nunca se toca conciliador.db real.

Caché global: matching_engine._cache_pares se limpia en cada test para
evitar fugas entre tests (y para poder detectar el bug de cache stale).
"""

import os
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Raiz del proyecto: los tests corren con CWD en la raiz (GET / lee
# app/templates/index.html con ruta relativa).
RAIZ = Path(__file__).resolve().parents[1]
os.chdir(RAIZ)


# ---------------------------------------------------------------------------
# Aislamiento de BD + cliente API
# ---------------------------------------------------------------------------
@pytest.fixture()
def test_db(tmp_path, monkeypatch):
    """SQLite temporal por test. Devuelve el sessionmaker parcheado."""
    db_path = tmp_path / "test_conciliador.db"
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False},
    )
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    import app.database.models as models
    import app.main as main_mod

    monkeypatch.setattr(models, "engine", engine)
    monkeypatch.setattr(models, "SessionLocal", SessionLocal)
    monkeypatch.setattr(main_mod, "SessionLocal", SessionLocal)

    models.Base.metadata.create_all(bind=engine)

    yield SessionLocal
    engine.dispose()


@pytest.fixture()
def client(test_db):
    """TestClient de FastAPI con la BD aislada del test."""
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def _limpiar_cache_pares():
    """Limpia la cache global de pares antes/después de cada test."""
    from app.services import matching_engine

    matching_engine._cache_pares.clear()
    yield
    matching_engine._cache_pares.clear()


# ---------------------------------------------------------------------------
# Fabricas de archivos sinteticos (pandas -> .xlsx / .xls)
# ---------------------------------------------------------------------------
@pytest.fixture()
def make_erp_file(tmp_path):
    """
    Crea un ERP .xlsx con las columnas reales del export.
    facturas: lista de dicts con claves
      numero_factura, codigo_cliente, razon_social,
      nombre_establecimiento, total, saldo
    """
    def _make(facturas: list) -> Path:
        header = [
            "Número de factura", "Código de cliente", "Razón Social",
            "Nombre de establecimiento", "Período de servicio", "Fecha",
            "Días", "Total", "Saldo pendiente", "Mensajero",
        ]
        rows = [header]
        for f in facturas:
            rows.append([
                f.get("numero_factura", ""),
                f.get("codigo_cliente", ""),
                f.get("razon_social", ""),
                f.get("nombre_establecimiento", ""),
                f.get("periodo", "Octubre 2026"),
                f.get("fecha", "01/10/2026"),
                f.get("dias", 30),
                f.get("total", f.get("saldo", 0.0)),
                f.get("saldo", 0.0),
                f.get("mensajero", ""),
            ])
        path = tmp_path / "erp_sintetico.xlsx"
        pd.DataFrame(rows).to_excel(path, index=False, header=False)
        return path

    return _make


@pytest.fixture()
def make_davivienda_file(tmp_path):
    """Archivo Davivienda sintetico: fila institucional + fila encabezados."""
    def _make(movimientos: list) -> Path:
        rows = [
            ["BANCO DAVIVIENDA EL SALVADOR", "", "", "", "", ""],
            ["Cuenta: 0123456789", "", "", "", "", ""],
            ["No.", "Fecha", "T.T", "Referencia", "Abono", "Abonado por"],
        ]
        for i, m in enumerate(movimientos, 1):
            rows.append([
                str(i),
                m.get("fecha", "01/10/2026"),
                m.get("tt", "TEF"),
                m.get("referencia", f"REF{i:03d}"),
                m.get("monto", 100.0),
                m.get("depositante", ""),
            ])
        path = tmp_path / "davivienda_sintetico.xls"
        pd.DataFrame(rows).to_excel(path, index=False, header=False)
        return path

    return _make


@pytest.fixture()
def make_agricola_file(tmp_path):
    """Archivo Agricola sintetico: encabezados con 'Transaccion' y 'Abono'."""
    def _make(movimientos: list) -> Path:
        rows = [
            ["BANCO AGRICOLA", "", "", "", ""],
            ["Cuenta: 987654321", "", "", "", ""],
            ["Fecha Transaccion", "Transaccion", "Referencia", "Abono", "Saldo"],
        ]
        for i, m in enumerate(movimientos, 1):
            rows.append([
                m.get("fecha", "01/10/2026"),
                m.get("concepto", "TRANSF. CLIENTE DEMO"),
                m.get("referencia", f"REF{i:03d}"),
                m.get("monto", 100.0),
                1000.0,
            ])
        path = tmp_path / "agricola_sintetico.xls"
        pd.DataFrame(rows).to_excel(path, index=False, header=False)
        return path

    return _make


@pytest.fixture()
def make_promerica_file(tmp_path):
    """Archivo Promerica sintetico: header=None, fila con 'Fecha'+'Creditos'."""
    def _make(movimientos: list) -> Path:
        rows = [
            ["PROMERICA", "", "", "", ""],
            ["Cuenta: 555555", "", "", "", ""],
            [None, "Fecha", "Referencia", "Descripcion", "Creditos"],
        ]
        for i, m in enumerate(movimientos, 1):
            rows.append([
                None,
                m.get("fecha", "01/10/2026"),
                m.get("referencia", f"REF{i:03d}"),
                m.get("concepto", "Pago dte 16687"),
                m.get("monto", 100.0),
            ])
        path = tmp_path / "promerica_sintetico.xls"
        pd.DataFrame(rows).to_excel(path, index=False, header=False)
        return path

    return _make


@pytest.fixture()
def make_bac_file(tmp_path):
    """Archivo BAC sintetico: header=None, fecha DD/MM/YYYY + Creditos."""
    def _make(movimientos: list) -> Path:
        rows = [
            ["BAC CREDIT CARD", "", "", "", "", ""],
            ["Cuenta: 111222", "", "", "", "", ""],
            ["Fecha", "Referencia", "Codigo", "Descripcion", "", "Creditos"],
        ]
        for i, m in enumerate(movimientos, 1):
            rows.append([
                m.get("fecha", "01/10/2026"),
                m.get("referencia", f"REF{i:03d}"),
                m.get("codigo", "TF"),
                m.get("concepto", "TEF DE CLAUDIA ELENA ROSALES"),
                "",
                m.get("monto", 100.0),
            ])
        path = tmp_path / "bac_sintetico.xls"
        pd.DataFrame(rows).to_excel(path, index=False, header=False)
        return path

    return _make


# ---------------------------------------------------------------------------
# Datos de ejemplo para tests de conciliador / matching
# ---------------------------------------------------------------------------
@pytest.fixture()
def facturas_ejemplo() -> list:
    """3 facturas de 2 clientes distintos (para tests unitarios)."""
    return [
        {
            "numero_factura": "FAC001",
            "codigo_cliente": "C001",
            "razon_social": "EMPRESA DEMO S.A. DE C.V.",
            "razon_social_limpia": "EMPRESA DEMO",
            "nombre_establecimiento": "Local Centro",
            "saldo_pendiente": 150.0,
            "total_factura": 150.0,
        },
        {
            "numero_factura": "FAC002",
            "codigo_cliente": "C002",
            "razon_social": "OTRA EMPRESA LTDA",
            "razon_social_limpia": "OTRA EMPRESA",
            "nombre_establecimiento": "Sucursal 2",
            "saldo_pendiente": 200.0,
            "total_factura": 200.0,
        },
        {
            "numero_factura": "FAC003",
            "codigo_cliente": "C001",
            "razon_social": "EMPRESA DEMO S.A. DE C.V.",
            "razon_social_limpia": "EMPRESA DEMO",
            "nombre_establecimiento": "Local Centro",
            "saldo_pendiente": 50.0,
            "total_factura": 50.0,
        },
    ]


@pytest.fixture()
def movimiento_ejemplo() -> dict:
    """Movimiento bancario generico con las claves que exige conciliar()."""
    return {
        "banco": "Davivienda",
        "fecha": "01/10/2026",
        "referencia": "REF001",
        "documento": "",
        "concepto_original": "TEF DE EMPRESA DEMO",
        "monto_abono": 150.0,
    }
