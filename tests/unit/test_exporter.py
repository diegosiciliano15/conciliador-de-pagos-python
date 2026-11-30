"""Tests unitarios de app.services.exporter."""

import pytest
from openpyxl import load_workbook
from io import BytesIO

pytestmark = pytest.mark.unit


def _seed_conciliacion(test_db, estado="VERDE"):
    """Crea una conciliacion de prueba con 1 pago en la BD aislada."""
    from app.database.models import (
        ConciliacionModel, DetalleFacturaModel, PagoConciliadoModel,
    )

    db = test_db()
    try:
        conc = ConciliacionModel(
            banco_nombre="Davivienda",
            archivo_banco="test.xls",
            archivo_erp="test.xlsx",
            total_procesado=150.0,
            total_verde=1 if estado == "VERDE" else 0,
            total_amarillo=1 if estado == "AMARILLO" else 0,
            total_rojo=1 if estado == "ROJO" else 0,
        )
        db.add(conc)
        db.flush()

        pago = PagoConciliadoModel(
            conciliacion_id=conc.id,
            codigo_cliente="C001" if estado != "ROJO" else None,
            fecha_transaccion="01/10/2026",
            referencia_banco="REF001",
            depositante_banco="TEF DE EMPRESA DEMO",
            monto_depositado=150.0,
            has_transaccion="hash1",
            estado=estado,
            metodo_match="TEST",
        )
        db.add(pago)
        db.flush()

        if estado != "ROJO":
            db.add(DetalleFacturaModel(
                pago_conciliado_id=pago.id,
                numero_factura="FAC001",
                monto_aplicado=150.0,
            ))
        db.commit()
        return conc.id
    finally:
        db.close()


class TestExportarExcel:
    def test_genera_bytes_validos(self, test_db):
        from app.services.exporter import exportar_excel

        cid = _seed_conciliacion(test_db)
        db = test_db()
        try:
            contenido = exportar_excel(db, cid)
        finally:
            db.close()
        assert isinstance(contenido, bytes)
        assert len(contenido) > 0

    def test_nueve_columnas(self, test_db):
        from app.services.exporter import exportar_excel

        cid = _seed_conciliacion(test_db)
        db = test_db()
        try:
            contenido = exportar_excel(db, cid)
        finally:
            db.close()

        wb = load_workbook(BytesIO(contenido))
        ws = wb.active
        header = [ws.cell(row=1, column=c).value for c in range(1, 10)]
        assert header == [
            "Fecha", "Banco", "Referencia", "Codigo Cliente",
            "Razon Social", "Concepto Banco", "Facturas", "Monto", "Estado",
        ]

    def test_concepto_banco_lleno(self, test_db):
        from app.services.exporter import exportar_excel

        cid = _seed_conciliacion(test_db, estado="ROJO")
        db = test_db()
        try:
            contenido = exportar_excel(db, cid)
        finally:
            db.close()

        wb = load_workbook(BytesIO(contenido))
        ws = wb.active
        # ROJO: concepto (col 6) lleno, codigo/razon/facturas (4,5,7) vacios
        assert ws.cell(row=2, column=6).value == "TEF DE EMPRESA DEMO"
        assert ws.cell(row=2, column=4).value is None
        assert ws.cell(row=2, column=5).value in (None, "")
        assert ws.cell(row=2, column=7).value in (None, "")

    def test_verde_con_factura(self, test_db):
        from app.services.exporter import exportar_excel

        cid = _seed_conciliacion(test_db, estado="VERDE")
        db = test_db()
        try:
            contenido = exportar_excel(db, cid)
        finally:
            db.close()

        wb = load_workbook(BytesIO(contenido))
        ws = wb.active
        assert ws.cell(row=2, column=4).value == "C001"
        assert ws.cell(row=2, column=7).value == "FAC001"
        assert ws.cell(row=2, column=9).value == "VERDE"

    def test_ultima_conciliacion_default(self, test_db):
        """Sin conciliacion_id usa la mas reciente."""
        from app.services.exporter import exportar_excel

        _seed_conciliacion(test_db)  # id=1
        _seed_conciliacion(test_db, estado="ROJO")  # id=2

        db = test_db()
        try:
            contenido = exportar_excel(db, None)  # default -> id=2
        finally:
            db.close()

        wb = load_workbook(BytesIO(contenido))
        ws = wb.active
        assert ws.cell(row=2, column=9).value == "ROJO"

    def test_sin_conciliaciones_lanza_error(self, test_db):
        from app.services.exporter import exportar_excel

        db = test_db()
        try:
            with pytest.raises(ValueError, match="No hay conciliaciones"):
                exportar_excel(db, None)
        finally:
            db.close()

    def test_id_inexistente_lanza_error(self, test_db):
        from app.services.exporter import exportar_excel

        db = test_db()
        try:
            with pytest.raises(ValueError, match="no tiene pagos"):
                exportar_excel(db, 99999)
        finally:
            db.close()

    def test_auto_filter_y_freeze(self, test_db):
        from app.services.exporter import exportar_excel

        cid = _seed_conciliacion(test_db)
        db = test_db()
        try:
            contenido = exportar_excel(db, cid)
        finally:
            db.close()

        wb = load_workbook(BytesIO(contenido))
        ws = wb.active
        assert ws.auto_filter.ref.startswith("A1:I")
        assert ws.freeze_panes == "A2"


class TestNombreArchivo:
    def test_nombre_descriptivo(self):
        from app.services.exporter import nombre_archivo

        nombre = nombre_archivo({
            "banco_nombre": "Davivienda",
            "fecha_proceso": "2026-11-04 12:00:00",
        })
        assert nombre == "conciliacion_davivienda_2026-11-04.xlsx"

    def test_banco_vacio_default(self):
        from app.services.exporter import nombre_archivo

        nombre = nombre_archivo({"banco_nombre": None, "fecha_proceso": None})
        assert nombre.startswith("conciliacion_banco_")
