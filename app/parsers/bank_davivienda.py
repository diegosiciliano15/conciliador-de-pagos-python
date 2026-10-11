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


def parse_davivienda(file_path: str) -> List[Dict]:
    """
    Lee el archivo de Davivienda y extrae unicamente los ingresos (Abonos>0)
    """

    # Leer el excel (pandas consume la primera fila como columnas; los
    # encabezados reales de Davivienda aparecen como una fila de datos mas
    # abajo, tras las filas institucionales).
    df = pd.read_excel(file_path, sheet_name=0)

    # Encontrar la fila que contiene los encabezados reales ('No.', 'Fecha',
    # 'T.T', 'Abono', etc). Se compara de forma insensible a tildes.
    header_row_index = None
    for idx, row in df.iterrows():
        row_norm = [_sin_tildes(str(v)).lower() for v in row.values]
        if any("t.t" in v for v in row_norm) and any("abono" in v for v in row_norm):
            header_row_index = idx
            break

    if header_row_index is None:
        raise ValueError("No se encontró el formato válido en movimientos de Davivienda.")

    # Ajustar encabezados
    df.columns = [str(col).strip() for col in df.iloc[header_row_index].values]
    df = df.iloc[header_row_index + 1:].reset_index(drop=True)

    # Detectar columnas de forma insensible a tildes
    col_abono = _buscar_columna(df, "abono")
    col_fecha = _buscar_columna(df, "fecha")
    col_ref = _buscar_columna(df, "referencia")
    col_doc = _buscar_columna(df, "no. doc", "no doc")
    col_abonado = _buscar_columna(df, "abonado por")
    col_desc = _buscar_columna(df, "descripcion")

    if not col_abono:
        raise ValueError(
            f"No se encontró la columna 'Abono' en el archivo de Davivienda. Columnas: {list(df.columns)}"
        )

    # Convertir columna Abono a numero
    df[col_abono] = pd.to_numeric(
        df[col_abono].astype(str).str.replace("$", "").str.replace(",", ""),
        errors="coerce",
    ).fillna(0.0)

    # Filtrar estrictamente los ingresos
    df_abonos = df[df[col_abono] > 0].copy()

    movimientos = []
    for _, row in df_abonos.iterrows():
        # Tomar 'Abonado por' o usar 'Descripcion' como fallback
        depositante = str(row.get(col_abonado, "")).strip() if col_abonado else ""
        if depositante in ["", "nan", "NaN"]:
            depositante = str(row.get(col_desc, "")).strip() if col_desc else ""

        movimientos.append({
            "banco": "Davivienda",
            "fecha": str(row.get(col_fecha, "")).strip() if col_fecha else "",
            "referencia": str(row.get(col_ref, "")).strip() if col_ref else "",
            "documento": str(row.get(col_doc, "")).strip() if col_doc else "",
            "concepto_original": depositante,
            "monto_abono": round(float(row[col_abono]), 2),
        })

    return movimientos
