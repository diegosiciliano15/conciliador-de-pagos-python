import logging
from typing import Dict, List

import pandas as pd

from app.parsers.base import (
    aplicar_encabezado,
    buscar_columna,
    detectar_fila_encabezado,
    limpiar_monto,
    sin_tildes,
    texto_celda,
)

logger = logging.getLogger("conciliador.erp")


def parse_erp_facturas(file_path: str) -> List[Dict]:
    """
    Lee la exportacion de facturas del ERP y extrae solo las que tiene saldo pendiente >0
    """

    df = pd.read_excel(file_path, header=None)

    # Buscar la fila de encabezados reales ('Numero de factura',
    # 'Codigo de cliente', etc). Se compara sin tildes para ser robusto
    # ante variaciones del ERP.
    header_index = detectar_fila_encabezado(
        df, "numero de factura", "codigo de cliente"
    )

    # Aplicamos el corte SOLO SI encontramos el indice de encabezado
    if header_index is not None:
        df = aplicar_encabezado(df, header_index)
        logger.info("Columnas encontradas en el ERP: %s", df.columns.tolist())
    else:
        # Si no lo encuentra por texto, asumimos por defecto la primera fila (0)
        df.columns = [str(col).strip() for col in df.columns]

    # Detectar columnas de forma insensible a tildes
    col_numero = buscar_columna(df, "numero de factura")
    col_cliente = buscar_columna(df, "codigo de cliente")
    col_razon = buscar_columna(df, "razon social")
    col_establecimiento = buscar_columna(df, "establecimiento")
    col_periodo = buscar_columna(df, "periodo de servicio")
    col_fecha = buscar_columna(df, "fecha")
    col_saldo = buscar_columna(df, "saldo")
    col_total = None
    for col in df.columns:
        col_lower = sin_tildes(str(col)).lower()
        if ("total" in col_lower or "valor" in col_lower) and "saldo" not in col_lower:
            col_total = col
            break

    if not col_saldo:
        raise ValueError(
            f"No se encontró ninguna columna de saldo en el ERP. Columnas disponibles: {list(df.columns)}"
        )
    if not col_total:
        col_total = col_saldo  # Fallback

    # Limpiar columnas monetarias
    for col in [col_total, col_saldo]:
        df[col] = limpiar_monto(df[col])

    # Filtrar solo facturas con saldo positivo > 0
    df_pendientes = df[df[col_saldo] > 0].copy()

    facturas = []
    for _, row in df_pendientes.iterrows():
        facturas.append({
            "numero_factura": texto_celda(row, col_numero),
            "codigo_cliente": texto_celda(row, col_cliente),
            "razon_social": texto_celda(row, col_razon),
            "nombre_establecimiento": texto_celda(row, col_establecimiento),
            "periodo": texto_celda(row, col_periodo),
            "fecha_emision": texto_celda(row, col_fecha),
            "total_factura": round(float(row.get(col_total, 0.0)), 2),
            "saldo_pendiente": round(float(row.get(col_saldo, 0.0)), 2),
        })

    return facturas
