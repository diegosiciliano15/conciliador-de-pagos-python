"""
Exportacion de resultados de conciliacion a Excel.

Genera un .xlsx con los pagos de una corrida de conciliacion usando
openpyxl. Columnas: Fecha, Banco, Referencia, Codigo Cliente,
Razon Social, Concepto Banco, Facturas, Monto, Estado.
"""

from io import BytesIO
from typing import Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import text
from sqlalchemy.orm import Session

# Cabeceras del reporte (orden fijo)
COLUMNAS = [
    ("Fecha", "fecha_transaccion", 14),
    ("Banco", "banco_nombre", 14),
    ("Referencia", "referencia_banco", 16),
    ("Codigo Cliente", "codigo_cliente", 16),
    ("Razon Social", "razon_social", 40),
    ("Concepto Banco", "depositante_banco", 42),
    ("Facturas", "facturas", 35),
    ("Monto", "monto_depositante", 12),
    ("Estado", "estado", 12),
]

# Colores de relleno por estado (para rapida identificacion visual)
RELLENO_ESTADO = {
    "VERDE": PatternFill(start_color="C6EFCE", end_color="C6EFCE", fill_type="solid"),
    "AMARILLO": PatternFill(start_color="FFEB9C", end_color="FFEB9C", fill_type="solid"),
    "ROJO": PatternFill(start_color="FFC7CE", end_color="FFC7CE", fill_type="solid"),
}


def exportar_excel(db: Session, conciliacion_id: Optional[int] = None) -> bytes:
    """
    Genera un .xlsx con los pagos de una conciliacion.

    - conciliacion_id: si es None, usa la conciliacion mas reciente.
    - Incluye TODOS los estados (VERDE, AMARILLO, ROJO).
    - 'Concepto Banco' siempre esta lleno (viene del archivo bancario).
    - Los ROJO quedan con Codigo/Razon Social/Facturas vacios.
    - Devuelve los bytes del archivo .xlsx.
    """
    # Resolver conciliacion a exportar
    if conciliacion_id is None:
        row = db.execute(text(
            "SELECT id FROM conciliaciones ORDER BY id DESC LIMIT 1"
        )).first()
        if row is None:
            raise ValueError("No hay conciliaciones registradas en la base de datos.")
        conciliacion_id = row[0]

    # Query: pagos JOIN conciliacion, LEFT JOIN clientes y detalle_facturas
    # GROUP_CONCAT agrupa las facturas de cada pago en una sola celda.
    query = text("""
        SELECT
            p.fecha_transaccion,
            c.banco_nombre,
            p.referencia_banco,
            p.codigo_cliente,
            COALESCE(cl.razon_social, '') AS razon_social,
            COALESCE(p.depositante_banco, '') AS depositante_banco,
            COALESCE(GROUP_CONCAT(d.numero_factura, ', '), '') AS facturas,
            p.monto_depositado,
            p.estado
        FROM pagos_conciliados p
        JOIN conciliaciones c ON p.conciliacion_id = c.id
        LEFT JOIN clientes cl ON p.codigo_cliente = cl.codigo_cliente
        LEFT JOIN detalle_facturas d ON d.pago_conciliado_id = p.id
        WHERE p.conciliacion_id = :cid
        GROUP BY p.id
        ORDER BY p.fecha_transaccion, p.id
    """)
    rows = db.execute(query, {"cid": conciliacion_id}).fetchall()

    if not rows:
        raise ValueError(
            f"La conciliacion {conciliacion_id} no tiene pagos registrados."
        )

    # --- Construir workbook ---
    wb = Workbook()
    ws = wb.active
    ws.title = "Conciliacion"

    # Cabecera
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="305496", end_color="305496", fill_type="solid")
    for col_idx, (titulo, _, ancho) in enumerate(COLUMNAS, 1):
        cell = ws.cell(row=1, column=col_idx, value=titulo)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.column_dimensions[get_column_letter(col_idx)].width = ancho

    # Filas de datos (rows son tuplas posicionales en el mismo orden
    # que COLUMNAS)
    for row_idx, row in enumerate(rows, 2):
        for col_idx, (titulo, _, _) in enumerate(COLUMNAS, 1):
            valor = row[col_idx - 1]
            cell = ws.cell(row=row_idx, column=col_idx, value=valor)

            # Formato de monto
            if titulo == "Monto" and valor is not None:
                cell.number_format = "#,##0.00"
                cell.alignment = Alignment(horizontal="right")

            # Relleno por estado
            if titulo == "Estado" and valor in RELLENO_ESTADO:
                cell.fill = RELLENO_ESTADO[valor]
                cell.alignment = Alignment(horizontal="center")

    # Filtro automatico en la cabecera
    last_col = get_column_letter(len(COLUMNAS))
    ws.auto_filter.ref = f"A1:{last_col}{len(rows) + 1}"

    # Congregar la primera fila (cabecera visible al hacer scroll)
    ws.freeze_panes = "A2"

    # Guardar en memoria
    buffer = BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    return buffer.getvalue()


def nombre_archivo(conciliacion: dict) -> str:
    """
    Genera un nombre de archivo descriptivo:
    conciliacion_{banco}_{fecha}.xlsx
    """
    banco = (conciliacion.get("banco_nombre") or "banco").lower()
    fecha = (conciliacion.get("fecha_proceso") or "")[:10]
    return f"conciliacion_{banco}_{fecha}.xlsx"
