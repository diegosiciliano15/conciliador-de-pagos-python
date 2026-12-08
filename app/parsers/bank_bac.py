import re
from typing import Dict, List, Optional

import pandas as pd

from app.parsers.base import (
    aplicar_encabezado,
    buscar_columna,
    detectar_fila_encabezado,
    extraer_numero_factura as _extraer,
    limpiar_monto,
    nuevo_movimiento,
    texto_celda,
)


def extraer_numero_factura(descripcion: Optional[str]) -> Optional[str]:
    """
    Extrae el numero de factura/documento de la descripcion de BAC.
    SOLO el patron por palabra clave (sin fallback de digitos sueltos)
    para evitar falsos positivos con numeros de referencia u otros digitos.
    """
    return _extraer(descripcion, fallback_suelto=False)


def parse_bac(file_path: str) -> List[Dict]:
    """
    Lee el estado de cuenta de BAC y extrae unicamente los ingresos
    (Creditos > 0).

    Diferencias clave respecto a otros bancos:
    - La 'Descripcion' trae el nombre del pagador con prefijos
      ("TEF DE:NOMBRE", "DEPOSITO NOMBRE", "T365 DE: NOMBRE"). El
      matching normal despacha igual (clean_text + stopwords + fuzzy).
    - La columna 'Codigo' indica el tipo de movimiento (TF=transferencia,
      CR=nota de credito, DP=deposito, TS=SINPE, TM=transfer365). Se
      conserva en 'documento' como metadata de depuracion.
    - Columnas con NaN intercaladas (como Promerica) -> se detectan por
      encabezado, no por posicion.
    - Filtro de ingresos: 'Creditos' > 0 (los debitos ISSS/AFP/cheques
      se excluyen automaticamente).
    - La Descripcion trae ':' y '.' entre palabras ("TEF DE:NOMBRE",
      "DEP.RAPIBAC") que clean_text fusionaria ("DECLAUDIA"). El parser
      los reemplaza por espacio ANTES de devolver la descripcion.
    """

    df = pd.read_excel(file_path, sheet_name=0, header=None)

    # Encabezados reales: fila con 'fecha' y 'credito' (el preambulo
    # trae cuenta/saldo/fechas).
    header_row_index = detectar_fila_encabezado(df, "fecha", "credito")
    if header_row_index is None:
        raise ValueError("No se encontro el formato valido en movimientos de BAC.")

    df = aplicar_encabezado(df, header_row_index)

    # Columnas (insensibles a tildes). Las columnas NaN se ignoran.
    col_fecha = buscar_columna(df, "fecha")
    col_ref = buscar_columna(df, "referencia")
    col_codigo = buscar_columna(df, "codigo")
    col_desc = buscar_columna(df, "descripcion")
    col_creditos = buscar_columna(df, "credito")

    if not col_creditos:
        raise ValueError(
            f"No se encontro la columna 'Creditos' en el archivo de BAC. Columnas: {list(df.columns)}"
        )

    df[col_creditos] = limpiar_monto(df[col_creditos])

    # Filtrar estrictamente los ingresos
    df_abonos = df[df[col_creditos] > 0].copy()

    # Excluir filas del "Cuadro de Resumen" (leyenda inferior): esas filas
    # tienen codigos de tipo ("TF", "CK", "Totales") en la columna de
    # Fecha y totales agregados en Creditos. Solo se conservan filas
    # con fecha valida DD/MM/YYYY.
    if col_fecha:
        _patron_fecha = re.compile(r"^\d{2}/\d{2}/\d{4}$")
        df_abonos = df_abonos[
            df_abonos[col_fecha].astype(str).str.strip().apply(
                lambda v: bool(_patron_fecha.match(v))
            )
        ].copy()

    movimientos = []
    for _, row in df_abonos.iterrows():
        desc = texto_celda(row, col_desc)

        # Reemplazar ':' y '.' por espacio para que clean_text no fusione
        # palabras ("TEF DE:NOMBRE" -> "TEF DE NOMBRE", no "TEF DENOMBRE").
        desc = desc.replace(":", " ").replace(".", " ")

        movimientos.append(nuevo_movimiento(
            banco="BAC",
            fecha=texto_celda(row, col_fecha),
            referencia=texto_celda(row, col_ref),
            # Codigo de tipo de movimiento (TF, CR, DP, TS, TM) como
            # metadata de depuracion.
            documento=texto_celda(row, col_codigo),
            concepto=desc,
            monto=row[col_creditos],
            # Numero de factura extraido de la descripcion (si la trae).
            # La mayoria de creditos de BAC son nombre de pagador; solo
            # unos pocos citan un documento ("DTE 16368").
            numero_factura_banco=extraer_numero_factura(desc),
        ))

    return movimientos
