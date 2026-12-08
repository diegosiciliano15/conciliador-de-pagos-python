"""
Utilidades compartidas entre los parsers de bancos y del ERP.

Antes cada parser duplicaba _sin_tildes / _buscar_columna / la deteccion
de fila de encabezados / la limpieza de montos (~150 lineas repetidas).
Aqui vive una sola copia de cada una.
"""

import re
import unicodedata
from typing import Dict, List, Optional

import pandas as pd


def sin_tildes(texto: str) -> str:
    """Quita acentos/tildes de un string para comparaciones robustas."""
    nfkd = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def buscar_columna(df: pd.DataFrame, *claves: str) -> Optional[str]:
    """
    Busca la primera columna del DataFrame cuyo nombre (sin tildes, en
    minusculas) contenga alguna de las claves dadas. Devuelve el nombre
    REAL de la columna (con tildes originales) o None.
    """
    claves_norm = [sin_tildes(c).lower() for c in claves]
    for col in df.columns:
        col_norm = sin_tildes(str(col)).lower()
        if any(clave in col_norm for clave in claves_norm):
            return col
    return None


def buscar_columna_exacta(df: pd.DataFrame, nombre: str) -> Optional[str]:
    """Busca una columna cuyo nombre (normalizado) sea EXACTAMENTE el dado."""
    objetivo = sin_tildes(nombre).strip().lower()
    for col in df.columns:
        if sin_tildes(str(col)).strip().lower() == objetivo:
            return col
    return None


def detectar_fila_encabezado(df: pd.DataFrame, *requeridas: str) -> Optional[int]:
    """
    Devuelve el indice de la primera fila que contenga TODAS las cadenas
    `requeridas` (sin tildes, en minusculas) en alguna celda. None si no
    existe. Los archivos bancarios traen un preambulo institucional antes
    de los encabezados reales.
    """
    for idx, row in df.iterrows():
        row_norm = [sin_tildes(str(v)).lower() for v in row.values]
        if all(any(req in v for v in row_norm) for req in requeridas):
            return idx
    return None


def aplicar_encabezado(df: pd.DataFrame, header_index: int) -> pd.DataFrame:
    """Usa la fila `header_index` como columnas y descarta el preambulo."""
    df.columns = [str(col).strip() for col in df.iloc[header_index].values]
    return df.iloc[header_index + 1:].reset_index(drop=True)


def limpiar_monto(serie: pd.Series) -> pd.Series:
    """Convierte una columna monetaria ('$1,000.00' o 1000) a float (0.0 si no)."""
    return pd.to_numeric(
        serie.astype(str).str.replace("$", "").str.replace(",", "").str.strip(),
        errors="coerce",
    ).fillna(0.0)


def texto_celda(row, col: Optional[str]) -> str:
    """
    Valor de una celda como texto limpio: str + strip, con 'nan'/'NaN'
    normalizado a "". Si `col` es None (columna ausente) devuelve "".
    """
    if not col:
        return ""
    valor = str(row.get(col, "")).strip()
    return "" if valor in ("nan", "NaN") else valor


def fecha_a_texto(valor) -> str:
    """Fecha de pandas (datetime/str/NaN) a texto; NaN -> ""."""
    if valor is None or (isinstance(valor, float) and pd.isna(valor)):
        return ""
    if hasattr(valor, "strftime"):
        return valor.strftime("%Y-%m-%d %H:%M:%S")
    return str(valor).strip()


def nuevo_movimiento(
    banco: str,
    fecha: str,
    referencia: str,
    documento: str,
    concepto: str,
    monto,
    **extras,
) -> Dict:
    """Dict estandar de movimiento bancario (los parsers solo varian extras)."""
    mov = {
        "banco": banco,
        "fecha": fecha,
        "referencia": referencia,
        "documento": documento,
        "concepto_original": concepto,
        "monto_abono": round(float(monto), 2),
    }
    mov.update(extras)
    return mov


# Patron para extraer el NUMERO DE FACTURA de la descripcion:
# palabra clave (dte/factura/cf/no/doc/fct) seguida de 4-6 digitos.
_PATRON_CLAVE = re.compile(
    r"(?:dte|factura|cf|no|doc|fct)\D{0,5}(\d{4,6})",
    re.IGNORECASE,
)
# Fallback opcional: numero suelto de 5 digitos (formato Promerica).
_PATRON_SUELTO = re.compile(r"(?<!\d)(\d{5})(?!\d)")


def extraer_numero_factura(
    descripcion: Optional[str], fallback_suelto: bool = False
) -> Optional[str]:
    """
    Extrae el numero de factura/documento de una descripcion bancaria.

    - Siempre intenta el patron por palabra clave ("DTE 16368").
    - Con fallback_suelto=True (Promerica) acepta ademas un numero de
      5 digitos sin keyword; BAC lo desactiva para evitar falsos
      positivos con numeros de referencia.
    - Devuelve el numero como string o None.
    """
    if not descripcion:
        return None
    m = _PATRON_CLAVE.search(descripcion)
    if m:
        return m.group(1)
    if fallback_suelto:
        m = _PATRON_SUELTO.search(descripcion)
        if m:
            return m.group(1)
    return None
