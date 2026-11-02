"""
Registro de parsers de estados de cuenta bancarios.

Cada banco tiene su propio parser (un archivo por banco) que produce la
MISMA salida: {banco, fecha, referencia, documento, concepto_original,
monto_abono}. El motor de conciliacion (app/services/conciliador.py) no
depende del banco: solo consume movimientos ya normalizados.

Para agregar un banco nuevo: crear app/parsers/bank_<banco>.py con su
funcion y registrarla aqui.
"""

from typing import Callable, Dict, List

from app.parsers.bank_agricola import parse_agricola
from app.parsers.bank_bac import parse_bac
from app.parsers.bank_davivienda import parse_davivienda
from app.parsers.bank_promerica import parse_promerica

PARSERS_BANCO: Dict[str, Callable[[str], List[Dict]]] = {
    "davivienda": parse_davivienda,
    "agricola": parse_agricola,
    "promerica": parse_promerica,
    "bac": parse_bac,
}


def parse_banco(nombre_banco: str, file_path: str) -> List[Dict]:
    """
    Despacha al parser del banco indicado (insensible a mayusculas).
    Lanza ValueError con los bancos disponibles si el nombre no esta
    registrado.
    """
    parser = PARSERS_BANCO.get((nombre_banco or "").strip().lower())
    if parser is None:
        bancos = ", ".join(sorted(PARSERS_BANCO))
        raise ValueError(
            f"Banco '{nombre_banco}' no soportado. Bancos disponibles: {bancos}"
        )
    return parser(file_path)
