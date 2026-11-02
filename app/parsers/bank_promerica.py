import re
import pandas as pd
import unicodedata
from typing import List, Dict, Optional


def _sin_tildes(texto: str) -> str:
    """Quita acentos/tildes de un string para comparaciones robustas."""
    nfkd = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def _buscar_columna(df: pd.DataFrame, *claves: str) -> Optional[str]:
    """
    Busca la primera columna del DataFrame cuyo nombre (sin tildes, en
    minusculas) contenga alguna de las claves dadas. Devuelve el nombre
    REAL de la columna o None.
    """
    claves_norm = [_sin_tildes(c).lower() for c in claves]
    for col in df.columns:
        col_norm = _sin_tildes(str(col)).lower()
        if any(clave in col_norm for clave in claves_norm):
            return col
    return None


# Patron para extraer el NUMERO DE FACTURA de la descripcion de Promerica.
# La descripcion no trae nombre de pagador: trae referencias de documento
# ("Pago dte 16687", "PAGO CF. NO. 17630", "pago factura 16473").
# 1) Palabra clave (dte/factura/cf/no/doc/fct) seguida de 4-6 digitos.
# 2) Fallback: numero suelto de 5 digitos (formato observado en el banco).
_PATRON_CLAVE = re.compile(
    r"(?:dte|factura|cf|no|doc|fct)\D{0,5}(\d{4,6})",
    re.IGNORECASE,
)
_PATRON_SUELTO = re.compile(r"(?<!\d)(\d{5})(?!\d)")


def extraer_numero_factura(descripcion: str) -> Optional[str]:
    """
    Extrae el numero de factura/documento de la descripcion de Promerica.
    Devuelve el numero como string, o None si la descripcion no lo trae
    (depositos genericos como "Deposito en Cuenta Corriente").
    """
    if not descripcion:
        return None
    m = _PATRON_CLAVE.search(descripcion)
    if m:
        return m.group(1)
    m = _PATRON_SUELTO.search(descripcion)
    if m:
        return m.group(1)
    return None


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

    # Encontrar la fila de encabezados reales: debe tener 'fecha' y
    # 'credito' en la misma fila (el preambulo trae cuenta/saldo/fechas).
    header_row_index = None
    for idx, row in df.iterrows():
        row_norm = [_sin_tildes(str(v)).lower() for v in row.values]
        if any("fecha" in v for v in row_norm) and any(
            "credito" in v for v in row_norm
        ):
            header_row_index = idx
            break

    if header_row_index is None:
        raise ValueError("No se encontro el formato valido en movimientos de Promerica.")

    df.columns = [str(col).strip() for col in df.iloc[header_row_index].values]
    df = df.iloc[header_row_index + 1:].reset_index(drop=True)

    # Columnas (insensibles a tildes). La primera columna es NaN y se ignora.
    col_fecha = _buscar_columna(df, "fecha")
    col_ref = _buscar_columna(df, "referencia") or _buscar_columna(df, "documento")
    col_desc = _buscar_columna(df, "descripcion")
    col_creditos = _buscar_columna(df, "credito")

    if not col_creditos:
        raise ValueError(
            f"No se encontro la columna 'Creditos' en el archivo de Promerica. Columnas: {list(df.columns)}"
        )

    # Convertir Creditos a numero
    df[col_creditos] = pd.to_numeric(
        df[col_creditos].astype(str).str.replace("$", "").str.replace(",", ""),
        errors="coerce",
    ).fillna(0.0)

    # Filtrar estrictamente los ingresos
    df_abonos = df[df[col_creditos] > 0].copy()

    movimientos = []
    for _, row in df_abonos.iterrows():
        desc = str(row.get(col_desc, "")).strip() if col_desc else ""
        if desc in ["nan", "NaN"]:
            desc = ""

        # Fecha: puede venir como datetime de pandas -> formatear a ISO
        fecha_raw = row.get(col_fecha)
        if fecha_raw is None or (isinstance(fecha_raw, float) and pd.isna(fecha_raw)):
            fecha = ""
        elif hasattr(fecha_raw, "strftime"):
            fecha = fecha_raw.strftime("%Y-%m-%d %H:%M:%S")
        else:
            fecha = str(fecha_raw).strip()

        movimientos.append({
            "banco": "Promerica",
            "fecha": fecha,
            "referencia": str(row.get(col_ref, "")).strip() if col_ref else "",
            "documento": "",
            "concepto_original": desc,
            "monto_abono": round(float(row[col_creditos]), 2),
            # Numero de factura extraido de la descripcion (si la trae).
            # El conciliador lo usa como NIVEL 0 (matching directo por
            # documento) cuando no esta vacio.
            "numero_factura_banco": extraer_numero_factura(desc),
        })

    return movimientos
