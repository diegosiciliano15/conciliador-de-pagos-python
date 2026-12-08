from typing import Dict, List

import pandas as pd

from app.parsers.base import (
    aplicar_encabezado,
    buscar_columna,
    detectar_fila_encabezado,
    limpiar_monto,
    nuevo_movimiento,
    texto_celda,
)


def parse_davivienda(file_path: str) -> List[Dict]:
    """
    Lee el archivo de Davivienda y extrae unicamente los ingresos (Abonos>0)
    """

    # Leer el excel (pandas consume la primera fila como columnas; los
    # encabezados reales de Davivienda aparecen como una fila de datos mas
    # abajo, tras las filas institucionales).
    df = pd.read_excel(file_path, sheet_name=0)

    # Encabezados reales: fila con 't.t' y 'abono' (insensible a tildes)
    header_row_index = detectar_fila_encabezado(df, "t.t", "abono")
    if header_row_index is None:
        raise ValueError("No se encontró el formato válido en movimientos de Davivienda.")

    df = aplicar_encabezado(df, header_row_index)

    # Detectar columnas de forma insensible a tildes
    col_abono = buscar_columna(df, "abono")
    col_fecha = buscar_columna(df, "fecha")
    col_ref = buscar_columna(df, "referencia")
    col_doc = buscar_columna(df, "no. doc", "no doc")
    col_abonado = buscar_columna(df, "abonado por")
    col_desc = buscar_columna(df, "descripcion")

    if not col_abono:
        raise ValueError(
            f"No se encontró la columna 'Abono' en el archivo de Davivienda. Columnas: {list(df.columns)}"
        )

    df[col_abono] = limpiar_monto(df[col_abono])

    # Filtrar estrictamente los ingresos
    df_abonos = df[df[col_abono] > 0].copy()

    movimientos = []
    for _, row in df_abonos.iterrows():
        # Tomar 'Abonado por' o usar 'Descripcion' como fallback
        depositante = texto_celda(row, col_abonado)
        if not depositante:
            depositante = texto_celda(row, col_desc)

        movimientos.append(nuevo_movimiento(
            banco="Davivienda",
            fecha=texto_celda(row, col_fecha),
            referencia=texto_celda(row, col_ref),
            documento=texto_celda(row, col_doc),
            concepto=depositante,
            monto=row[col_abono],
        ))

    return movimientos
