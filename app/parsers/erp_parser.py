import logging
import unicodedata
from typing import List, Dict, Optional

import pandas as pd

logger = logging.getLogger("conciliador.erp")


def _sin_tildes(texto: str) -> str:
    """Quita acentos/tildes de un string para comparaciones robustas."""
    nfkd = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def _buscar_columna(df: pd.DataFrame, *claves: str) -> Optional[str]:
    """
    Busca la primera columna del DataFrame cuyo nombre (sin tildes, en
    minusculas) contenga alguna de las claves dadas. Devuelve el nombre
    REAL de la columna (con tildes originales) o None.
    """
    claves_norm = [_sin_tildes(c).lower() for c in claves]
    for col in df.columns:
        col_norm = _sin_tildes(str(col)).lower()
        if any(clave in col_norm for clave in claves_norm):
            return col
    return None


def parse_erp_facturas(file_path: str) -> List[Dict]:
    """
    Lee la exportacion de facturas del ERP y extrae solo las que tiene saldo pendiente >0
    """

    df = pd.read_excel(file_path, header=None)

    # Buscar la fila de encabezados reales ('Numero de factura', 'Codigo de cliente', etc)
    # Se compara sin tildes para ser robusto ante variaciones del ERP.
    header_index = None
    for idx, row in df.iterrows():
        row_str_values = [str(val) for val in row.values]
        row_norm = [_sin_tildes(v).lower() for v in row_str_values]
        if any("numero de factura" in v for v in row_norm) and any(
            "codigo de cliente" in v for v in row_norm
        ):
            header_index = idx
            break

    # Aplicamos el corte SOLO SI encontramos el indice de encabezado
    if header_index is not None:
        df.columns = [str(col).strip() for col in df.iloc[header_index].values]
        df = df.iloc[header_index + 1:].reset_index(drop=True)
        logger.info("Columnas encontradas en el ERP: %s", df.columns.tolist())
    else:
        # Si no lo encuentra por texto, asumimos por defecto la primera fila (0)
        df.columns = [str(col).strip() for col in df.columns]

    # Detectar columnas de forma insensible a tildes
    col_numero = _buscar_columna(df, "numero de factura")
    col_cliente = _buscar_columna(df, "codigo de cliente")
    col_razon = _buscar_columna(df, "razon social")
    col_establecimiento = _buscar_columna(df, "establecimiento")
    col_periodo = _buscar_columna(df, "periodo de servicio")
    col_fecha = _buscar_columna(df, "fecha")
    col_saldo = _buscar_columna(df, "saldo")
    col_total = None
    for col in df.columns:
        col_lower = _sin_tildes(str(col)).lower()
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
        df[col] = pd.to_numeric(
            df[col].astype(str).str.replace("$", "").str.replace(",", "").str.strip(),
            errors="coerce",
        ).fillna(0.0)

    # Filtrar solo facturas con saldo positivo > 0
    df_pendientes = df[df[col_saldo] > 0].copy()

    facturas = []
    for _, row in df_pendientes.iterrows():
        facturas.append({
            "numero_factura": str(row.get(col_numero, "")).strip() if col_numero else "",
            "codigo_cliente": str(row.get(col_cliente, "")).strip() if col_cliente else "",
            "razon_social": str(row.get(col_razon, "")).strip() if col_razon else "",
            "nombre_establecimiento": str(row.get(col_establecimiento, "")).strip() if col_establecimiento else "",
            "periodo": str(row.get(col_periodo, "")).strip() if col_periodo else "",
            "fecha_emision": str(row.get(col_fecha, "")).strip() if col_fecha else "",
            "total_factura": round(float(row.get(col_total, 0.0)), 2),
            "saldo_pendiente": round(float(row.get(col_saldo, 0.0)), 2),
        })

    return facturas
