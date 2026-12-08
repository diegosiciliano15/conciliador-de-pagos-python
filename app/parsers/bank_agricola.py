from typing import Dict, List

import pandas as pd

from app.parsers.base import (
    aplicar_encabezado,
    buscar_columna,
    buscar_columna_exacta,
    detectar_fila_encabezado,
    limpiar_monto,
    nuevo_movimiento,
    texto_celda,
)


def parse_agricola(file_path: str) -> List[Dict]:
    """
    Lee el estado de cuenta de Agricola y extrae unicamente los ingresos
    (Abonos > 0).

    Diferencias clave respecto a Davivienda:
    - No existe columna 'Abonado por': el nombre del pagador viene DENTRO
      de la columna 'Transaccion', con prefijos ("TRANSF.", "PAGO DE",
      "REMESA", "TRANSFER365", "NOTA DE ABONO") y truncado a ~27 caracteres.
      El matching normal despacha igual (clean_text + stopwords + fuzzy).
    - Trae dos fechas: se usa 'Fecha Transaccion' para la vista.
    - Los montos vienen numericos (sin '$' ni comas); la limpieza extra no
      hace danio y mantiene el parser robusto ante variaciones.
    """

    df = pd.read_excel(file_path, sheet_name=0)

    # Encabezados reales: fila con 'transaccion' y 'abono' (el preambulo
    # trae cuenta/saldo/fechas).
    header_row_index = detectar_fila_encabezado(df, "transaccion", "abono")
    if header_row_index is None:
        raise ValueError("No se encontro el formato valido en movimientos de Agricola.")

    df = aplicar_encabezado(df, header_row_index)

    # Columnas. OJO: 'Fecha Transaccion' tambien contiene la palabra
    # 'transaccion', por eso la columna de concepto se busca EXACTA.
    col_abono = buscar_columna(df, "abono")
    col_transaccion = buscar_columna_exacta(df, "transaccion")
    if col_transaccion is None:
        col_transaccion = buscar_columna(df, "transaccion")
    col_fecha = buscar_columna(df, "fecha transaccion") or buscar_columna(df, "fecha")
    col_ref = buscar_columna(df, "referencia")

    if not col_abono:
        raise ValueError(
            f"No se encontro la columna 'Abono' en el archivo de Agricola. Columnas: {list(df.columns)}"
        )

    df[col_abono] = limpiar_monto(df[col_abono])

    # Filtrar estrictamente los ingresos
    df_abonos = df[df[col_abono] > 0].copy()

    movimientos = []
    for _, row in df_abonos.iterrows():
        movimientos.append(nuevo_movimiento(
            banco="Agricola",
            fecha=texto_celda(row, col_fecha),
            referencia=texto_celda(row, col_ref),
            documento="",
            concepto=texto_celda(row, col_transaccion),
            monto=row[col_abono],
        ))

    return movimientos
