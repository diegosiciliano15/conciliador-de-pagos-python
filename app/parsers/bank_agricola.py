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


def _buscar_columna_exacta(df: pd.DataFrame, nombre: str) -> Optional[str]:
    """Busca una columna cuyo nombre (normalizado) sea EXACTAMENTE el dado."""
    objetivo = _sin_tildes(nombre).strip().lower()
    for col in df.columns:
        if _sin_tildes(str(col)).strip().lower() == objetivo:
            return col
    return None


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

    # Encontrar la fila de encabezados reales: debe tener 'transaccion' y
    # 'abono' en la misma fila (el preambulo trae cuenta/saldo/fechas).
    header_row_index = None
    for idx, row in df.iterrows():
        row_norm = [_sin_tildes(str(v)).lower() for v in row.values]
        if any("transaccion" in v for v in row_norm) and any(
            "abono" in v for v in row_norm
        ):
            header_row_index = idx
            break

    if header_row_index is None:
        raise ValueError("No se encontro el formato valido en movimientos de Agricola.")

    df.columns = [str(col).strip() for col in df.iloc[header_row_index].values]
    df = df.iloc[header_row_index + 1:].reset_index(drop=True)

    # Columnas. OJO: 'Fecha Transaccion' tambien contiene la palabra
    # 'transaccion', por eso la columna de concepto se busca EXACTA.
    col_abono = _buscar_columna(df, "abono")
    col_transaccion = _buscar_columna_exacta(df, "transaccion")
    if col_transaccion is None:
        col_transaccion = _buscar_columna(df, "transaccion")
    col_fecha = _buscar_columna(df, "fecha transaccion") or _buscar_columna(df, "fecha")
    col_ref = _buscar_columna(df, "referencia")

    if not col_abono:
        raise ValueError(
            f"No se encontro la columna 'Abono' en el archivo de Agricola. Columnas: {list(df.columns)}"
        )

    # Convertir Abono a numero (por si viniera como texto)
    df[col_abono] = pd.to_numeric(
        df[col_abono].astype(str).str.replace("$", "").str.replace(",", ""),
        errors="coerce",
    ).fillna(0.0)

    # Filtrar estrictamente los ingresos
    df_abonos = df[df[col_abono] > 0].copy()

    movimientos = []
    for _, row in df_abonos.iterrows():
        concepto = str(row.get(col_transaccion, "")).strip() if col_transaccion else ""
        if concepto in ["nan", "NaN"]:
            concepto = ""

        movimientos.append({
            "banco": "Agricola",
            "fecha": str(row.get(col_fecha, "")).strip() if col_fecha else "",
            "referencia": str(row.get(col_ref, "")).strip() if col_ref else "",
            "documento": "",
            "concepto_original": concepto,
            "monto_abono": round(float(row[col_abono]), 2),
        })

    return movimientos
