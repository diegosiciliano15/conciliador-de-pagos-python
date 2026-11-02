"""
Evaluacion del motor de conciliacion sobre los archivos de ejemplo.

Ejecuta exactamente el mismo pipeline que la API (app/services/conciliador.py)
y reporta, por cada movimiento bancario, las palabras que se compararon,
el cliente asignado, el metodo y el semaforo.

Uso:
    python evaluar_matching.py [archivo_banco] [archivo_erp] [tipo_banco]

tipo_banco: davivienda | agricola (default: se infiere del nombre del
archivo; si no, davivienda).
"""

import sys
from collections import Counter
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from app.parsers.registry import parse_banco
from app.parsers.erp_parser import parse_erp_facturas
from app.services.conciliador import conciliar

RAIZ = Path(__file__).resolve().parent
BANCO_DEFECTO = RAIZ / "Davivienda-Octubre 2026.xls"
ERP_DEFECTO = RAIZ / "Listado de facturas (1).xlsx"

ICONOS = {"VERDE": "OK ", "AMARILLO": "REV", "ROJO": "RO "}


def _inferir_tipo_banco(path: Path) -> str:
    nombre = path.name.upper()
    if "AGRICOLA" in nombre:
        return "agricola"
    if "DAVIVIENDA" in nombre:
        return "davivienda"
    if "PROMERICA" in nombre:
        return "promerica"
    if "BAC" in nombre:
        return "bac"
    return "davivienda"


def _cortar(texto: str, ancho: int) -> str:
    texto = texto or ""
    return texto if len(texto) <= ancho else texto[: ancho - 1] + "\u2026"


def main():
    path_banco = Path(sys.argv[1]) if len(sys.argv) > 1 else BANCO_DEFECTO
    path_erp = Path(sys.argv[2]) if len(sys.argv) > 2 else ERP_DEFECTO

    if not path_banco.exists():
        print(f"No se encontro el archivo del banco: {path_banco}")
        sys.exit(1)
    if not path_erp.exists():
        print(f"No se encontro el archivo del ERP: {path_erp}")
        sys.exit(1)

    tipo_banco = sys.argv[3] if len(sys.argv) > 3 else _inferir_tipo_banco(path_banco)
    movimientos = parse_banco(tipo_banco, str(path_banco))
    facturas = parse_erp_facturas(str(path_erp))

    resultados, grupos = conciliar(movimientos, facturas, {})
    total_codigos = sum(len(g["codigos"]) for g in grupos.values())

    print(f"Banco:  {path_banco.name} ({len(movimientos)} movimientos)")
    print(f"ERP:    {path_erp.name} ({len(facturas)} facturas, "
          f"{len(grupos)} grupos / {total_codigos} codigos)\n")

    cabecera = (
        f"{'#':>3}  {'EST':3}  {'MONTO':>10}  {'DEPOSITANTE / CONCEPTO':38}  "
        f"{'TOKENS':30}  {'METODO':36}  CLIENTE"
    )
    print(cabecera)
    print("-" * len(cabecera))

    for i, r in enumerate(resultados, 1):
        tokens = ", ".join(r.get("tokens_banco", [])[:6])
        cliente = ""
        if r["codigo_cliente"]:
            n_est = r.get("total_establecimientos", 1)
            sufijo = f" ({n_est} est)" if n_est > 1 else ""
            cliente = f"{r['codigo_cliente']}{sufijo} {_cortar(r['razon_social'], 32)}"
        print(
            f"{i:>3}  {ICONOS.get(r['estado'], '???'):3}  "
            f"{r['monto']:>10,.2f}  {_cortar(r['depositante_original'], 38):38}  "
            f"{_cortar(tokens, 30):30}  {_cortar(r['metodo_match'] or '-', 36):36}  "
            f"{cliente}"
        )

    # --- Resumen ---
    por_estado = Counter(r["estado"] for r in resultados)
    por_metodo = Counter(r["metodo_match"] or "-" for r in resultados)

    print("\nRESUMEN POR ESTADO")
    for estado in ("VERDE", "AMARILLO", "ROJO"):
        n = por_estado.get(estado, 0)
        pct = (100 * n / len(resultados)) if resultados else 0
        print(f"  {estado:9} {n:>4}  ({pct:.0f}%)")

    print("\nRESUMEN POR METODO")
    for metodo, n in por_metodo.most_common():
        print(f"  {metodo:40} {n:>4}")

    # --- Casos que deben quedar bien (regresion manual) ---
    focos = ("ESCOBAR", "OFLET", "LABORATORIO")
    casos = [
        r for r in resultados
        if any(p in (r.get("tokens_banco") or []) for p in focos)
    ]
    if casos:
        print("\nCASOS DE CONTROL")
        for r in casos:
            facs = ", ".join(
                f"[{f.get('codigo_cliente', '')}] {f['factura']} (${f['monto']})"
                for f in r.get("facturas_sugeridas", [])
            )
            extra = f" | facturas: {facs}" if facs else ""
            print(
                f"  [{ICONOS.get(r['estado'], '???')}] "
                f"{_cortar(r['depositante_original'], 40):40} -> "
                f"{r['codigo_cliente'] or '(sin asignar)'} "
                f"{_cortar(r['razon_social'], 30)} | {r['metodo_match']}{extra}"
            )


if __name__ == "__main__":
    main()
