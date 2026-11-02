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


# Patron para extraer el NUMERO DE FACTURA de la descripcion de BAC.
# La descripcion de BAC trae principalmente nombre de pagador
# ("TEF DE:CLAUDIA ELENA ROSALES L"); solo algunos creditos citan un
# documento ("SERVICIO SEPTIEMBRE DTE 16368"). Se usa SOLO el patron
# por palabra clave (sin fallback de digitos sueltos) para evitar
# falsos positivos con numeros de referencia u otros digitos.
_PATRON_CLAVE = re.compile(
    r"(?:dte|factura|cf|no|doc|fct)\D{0,5}(\d{4,6})",
    re.IGNORECASE,
)


def extraer_numero_factura(descripcion: str) -> Optional[str]:
    """
    Extrae el numero de factura/documento de la descripcion de BAC.
    Devuelve el numero como string, o None si la descripcion no lo trae
    (la mayoria de creditos de BAC son nombre de pagador, no documento).
    """
    if not descripcion:
        return None
    m = _PATRON_CLAVE.search(descripcion)
    if m:
        return m.group(1)
    return None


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
        raise ValueError("No se encontro el formato valido en movimientos de BAC.")

    df.columns = [str(col).strip() for col in df.iloc[header_row_index].values]
    df = df.iloc[header_row_index + 1:].reset_index(drop=True)

    # Columnas (insensibles a tildes). Las columnas NaN se ignoran.
    col_fecha = _buscar_columna(df, "fecha")
    col_ref = _buscar_columna(df, "referencia")
    col_codigo = _buscar_columna(df, "codigo")
    col_desc = _buscar_columna(df, "descripcion")
    col_creditos = _buscar_columna(df, "credito")

    if not col_creditos:
        raise ValueError(
            f"No se encontro la columna 'Creditos' en el archivo de BAC. Columnas: {list(df.columns)}"
        )

    # Convertir Creditos a numero
    df[col_creditos] = pd.to_numeric(
        df[col_creditos].astype(str).str.replace("$", "").str.replace(",", ""),
        errors="coerce",
    ).fillna(0.0)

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
        desc = str(row.get(col_desc, "")).strip() if col_desc else ""
        if desc in ["nan", "NaN"]:
            desc = ""

        # Reemplazar ':' y '.' por espacio para que clean_text no fusione
        # palabras ("TEF DE:NOMBRE" -> "TEF DE NOMBRE", no "TEF DENOMBRE").
        desc = desc.replace(":", " ").replace(".", " ")

        movimientos.append({
            "banco": "BAC",
            "fecha": str(row.get(col_fecha, "")).strip() if col_fecha else "",
            "referencia": str(row.get(col_ref, "")).strip() if col_ref else "",
            # Codigo de tipo de movimiento (TF, CR, DP, TS, TM) como
            # metadata de depuracion.
            "documento": str(row.get(col_codigo, "")).strip() if col_codigo else "",
            "concepto_original": desc,
            "monto_abono": round(float(row[col_creditos]), 2),
            # Numero de factura extraido de la descripcion (si la trae).
            # La mayoria de creditos de BAC son nombre de pagador; solo
            # unos pocos citan un documento ("DTE 16368").
            "numero_factura_banco": extraer_numero_factura(desc),
        })

    return movimientos
