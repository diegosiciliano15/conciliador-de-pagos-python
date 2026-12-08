from typing import Dict, List, Optional

import pandas as pd

from app.parsers.base import (
    aplicar_encabezado,
    buscar_columna,
    detectar_fila_encabezado,
    extraer_numero_factura as _extraer,
    fecha_a_texto,
    limpiar_monto,
    nuevo_movimiento,
    texto_celda,
)


def extraer_numero_factura(descripcion: Optional[str]) -> Optional[str]:
    """
    Extrae el numero de factura/documento de la descripcion de Promerica.
    Palabra clave primero; FALLBACK: numero suelto de 5 digitos (formato
    observado en el banco). Devuelve None si la descripcion no lo trae
    (depositos genericos como "Deposito en Cuenta Corriente").
    """
    return _extraer(descripcion, fallback_suelto=True)


def parse_promerica(file_path: str) -> List[Dict]:
    """
    Lee el estado de cuenta de Promerica y extrae unicamente los ingresos
    (Creditos > 0).

    Diferencias clave respecto a Davivienda y Agricola:
    - NO existe columna de nombre de pagador: la 'Descripcion' trae
      referencias de documento ("Pago dte 16687", "PAGO CF. NO. 17630").
      El numero se extrae por regex y se guarda en 'numero_factura_banco'
      para que el conciliador haga matching DIRECTO contra las facturas
      del ERP (NIVEL 0).
    - La 'Fecha' es un datetime (no string) -> se formatea a ISO.
    - Columnas corrididas 1 posicion (primera columna NaN) -> se detectan
      por encabezado, no por posicion.
    - Filtro de ingresos: 'Creditos' > 0 (equivalente a 'Abono').
    """

    df = pd.read_excel(file_path, sheet_name=0, header=None)

    # Encabezados reales: fila con 'fecha' y 'credito' (el preambulo
    # trae cuenta/saldo/fechas).
    header_row_index = detectar_fila_encabezado(df, "fecha", "credito")
    if header_row_index is None:
        raise ValueError("No se encontro el formato valido en movimientos de Promerica.")

    df = aplicar_encabezado(df, header_row_index)

    # Columnas (insensibles a tildes). La primera columna es NaN y se ignora.
    col_fecha = buscar_columna(df, "fecha")
    col_ref = buscar_columna(df, "referencia") or buscar_columna(df, "documento")
    col_desc = buscar_columna(df, "descripcion")
    col_creditos = buscar_columna(df, "credito")

    if not col_creditos:
        raise ValueError(
            f"No se encontro la columna 'Creditos' en el archivo de Promerica. Columnas: {list(df.columns)}"
        )

    df[col_creditos] = limpiar_monto(df[col_creditos])

    # Filtrar estrictamente los ingresos
    df_abonos = df[df[col_creditos] > 0].copy()

    movimientos = []
    for _, row in df_abonos.iterrows():
        desc = texto_celda(row, col_desc)

        movimientos.append(nuevo_movimiento(
            banco="Promerica",
            fecha=fecha_a_texto(row.get(col_fecha)) if col_fecha else "",
            referencia=texto_celda(row, col_ref),
            documento="",
            concepto=desc,
            monto=row[col_creditos],
            # Numero de factura extraido de la descripcion (si la trae).
            # El conciliador lo usa como NIVEL 0 (matching directo por
            # documento) cuando no esta vacio.
            numero_factura_banco=extraer_numero_factura(desc),
        ))

    return movimientos
