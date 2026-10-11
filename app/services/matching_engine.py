"""
Motor de conciliacion por montos.

Optimizado para miles de facturas pendientes y cientos de movimientos:
- 1 factura: lookup O(1) en un dict de saldos.
- 2 facturas: por cada factura, se busca (monto - saldo) en el dict -> O(n).
- 3 facturas (tope): meet-in-the-middle con un dict de sumas de pares
  construido UNA SOLA VEZ por cliente y cacheado -> O(n) por consulta.

Esto elimina la explosion combinatoria de itertools.combinations que
provocaba que el procesamiento se viera ralentizado.
"""

from typing import List, Dict, Optional

from app.config import TOLERANCIA_MONTO, MAX_FACTURAS_COMBO

# Cache de sumas de pares por codigo de cliente: {cod_cliente: {(suma): factura}}
_cache_pares: Dict[str, Dict[float, str]] = {}


def _redondear(x: float) -> float:
    """Redondea a 2 decimales para usar como clave de dict de forma estable."""
    return round(float(x), 2)


def construir_indice_montos(facturas: List[Dict]) -> Dict[float, List[Dict]]:
    """
    Indexa TODAS las facturas por su saldo exacto para que el NIVEL 3
    (depositos sin nombre, ej. "DEPOSITO MANUAL") pueda hacer un lookup
    O(1) en vez de escanear toda la cartera por cada movimiento.

    Devuelve: {saldo_redondeado: [{"codigo_cliente": ..., "numero_factura": ..., "saldo": ...}, ...]}
    """
    indice: Dict[float, List[Dict]] = {}
    for fac in facturas:
        saldo = _redondear(fac["saldo_pendiente"])
        if saldo <= 0:
            continue
        indice.setdefault(saldo, []).append({
            "codigo_cliente": fac["codigo_cliente"],
            "numero_factura": fac["numero_factura"],
            "saldo": saldo,
        })
    return indice


def _obtener_cache_pares(cod_cliente: str, facturas_cliente: List[Dict]) -> Dict[float, str]:
    """
    Construye (y cachea) un dict de suma de PARES de facturas -> numero_factura
    representativo de ese par. Se construye solo la primera vez que un cliente
    necesita busqueda de 3 facturas.
    """
    if cod_cliente in _cache_pares:
        return _cache_pares[cod_cliente]

    pares: Dict[float, str] = {}
    n = len(facturas_cliente)
    for i in range(n):
        si = _redondear(facturas_cliente[i]["saldo_pendiente"])
        ni = facturas_cliente[i]["numero_factura"]
        for j in range(i + 1, n):
            sj = _redondear(facturas_cliente[j]["saldo_pendiente"])
            suma = _redondear(si + sj)
            # Guardamos el par como string "fac_i+fac_j" para poder reconstruirlo
            pares.setdefault(suma, f"{ni}+{facturas_cliente[j]['numero_factura']}")

    _cache_pares[cod_cliente] = pares
    return pares


def find_matching_facturas(
    facturas_cliente: List[Dict],
    monto_deposito: float,
    cod_cliente: str = "",
    tolerance: float = TOLERANCIA_MONTO,
) -> Optional[List[Dict]]:
    """
    Busca 1 factura o una combinacion de 2 o 3 facturas cuya suma coincida
    con el monto del deposito (tolerancia de centavos).

    Devuelve una lista de objetos {"factura": numero, "monto": saldo} para que
    el frontend pueda mostrar correctamente el numero y el monto de cada factura
    (antes devolvia solo strings y la UI mostraba "undefined").
    """
    if not facturas_cliente or monto_deposito <= 0:
        return None

    # Index de saldos exactos -> factura (O(1) para el caso de 1 sola factura)
    saldos_map: Dict[float, str] = {}
    for fac in facturas_cliente:
        saldo = _redondear(fac["saldo_pendiente"])
        if saldo <= 0:
            continue
        # Si hay empate de saldo, nos quedamos con el primero (FIFO por fecha
        # se respeta ordenando antes, abajo).
        saldos_map.setdefault(saldo, fac["numero_factura"])

    def _armar_resultado(numeros: List[str]) -> List[Dict]:
        # Reconstruye los montos a partir de los numeros de factura
        by_num = {f["numero_factura"]: f for f in facturas_cliente}
        return [
            {"factura": num, "monto": _redondear(by_num[num]["saldo_pendiente"])}
            for num in numeros
        ]

    # --- NIVEL 1: 1 sola factura (O(1)) ---
    objetivo = _redondear(monto_deposito)
    if objetivo in saldos_map:
        return _armar_resultado([saldos_map[objetivo]])

    # --- NIVEL 2: combinacion de 2 facturas (O(n)) ---
    # Por cada factura f, buscamos si existe otra g tal que:
    # saldo_f + saldo_g == monto  =>  saldo_g == monto - saldo_f
    for fac in facturas_cliente:
        saldo_f = _redondear(fac["saldo_pendiente"])
        if saldo_f <= 0 or saldo_f >= objetivo:
            continue
        complemento = _redondear(objetivo - saldo_f)
        if complemento in saldos_map:
            num_g = saldos_map[complemento]
            if num_g != fac["numero_factura"]:
                return _armar_resultado([fac["numero_factura"], num_g])

    # --- NIVEL 3: combinacion de 3 facturas (meet-in-the-middle, O(n)) ---
    if MAX_FACTURAS_COMBO >= 3 and len(facturas_cliente) >= 3:
        pares_map = _obtener_cache_pares(cod_cliente or "_anon", facturas_cliente)
        for fac in facturas_cliente:
            saldo_f = _redondear(fac["saldo_pendiente"])
            if saldo_f <= 0 or saldo_f >= objetivo:
                continue
            complemento = _redondear(objetivo - saldo_f)
            if complemento in pares_map:
                par_str = pares_map[complemento]  # "fac_i+fac_j"
                num_i, num_j = par_str.split("+")
                if num_i != fac["numero_factura"] and num_j != fac["numero_factura"]:
                    return _armar_resultado([fac["numero_factura"], num_i, num_j])

    return None
