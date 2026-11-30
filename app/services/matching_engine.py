"""
Motor de conciliacion.

Dos motores complementarios:
- Por NOMBRE: indice invertido de palabras con peso por rareza (df) para
  exigir >= MIN_PALABRAS_COINCIDENTES palabras y cobertura minima, en vez
  de aceptar con una sola palabra compartida.
- Por MONTO: 1 factura O(1), 2 facturas O(n), 3 facturas meet-in-the-middle
  O(n) con cache de pares (sin explosion combinatoria).
"""

import math
from typing import Dict, List, Optional, Set

from app.config import (
    TOLERANCIA_MONTO,
    MAX_FACTURAS_COMBO,
    MIN_PALABRAS_COINCIDENTES,
    MIN_PALABRA_SIGNIFICATIVA,
    COBERTURA_MINIMA,
    MARGEN_AMBIGUEDAD_SCORE,
)

# Cache de sumas de pares por codigo de cliente:
# {cod_cliente: (huella_facturas, {suma: "clave_i+clave_j"})}
# La huella evita reusar pares de una corrida anterior con montos distintos
# (mismo codigo_cliente pero ERP nuevo -> datos stale).
_cache_pares: Dict[str, tuple] = {}


def _redondear(x: float) -> float:
    """Redondea a 2 decimales para usar como clave de dict de forma estable."""
    return round(float(x), 2)


def _huella_facturas(facturas: List[Dict]) -> tuple:
    """Huella ordenada de (clave_factura, saldo) para detectar cambios."""
    return tuple(sorted(
        (_clave_factura(f), _redondear(f["saldo_pendiente"]))
        for f in facturas
    ))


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


def _clave_factura(fac: Dict) -> str:
    """
    Clave interna unica de una factura: "CODIGO|NUMERO".
    Dos establecimientos del mismo grupo pueden repetir el numero de factura.
    """
    return f"{fac.get('codigo_cliente', '')}|{fac['numero_factura']}"


def _obtener_cache_pares(clave_cache: str, facturas_cliente: List[Dict]) -> Dict[float, str]:
    """
    Construye (y cachea) un dict de suma de PARES de facturas -> par de claves
    internas "clave_i+clave_j". Se construye solo la primera vez que un
    cliente/grupo necesita busqueda de 3 facturas.

    La cache se invalida automaticamente si cambian los saldos/facturas
    del cliente (huella), evitando resultados stale entre corridas con
    un ERP distinto.
    """
    huella = _huella_facturas(facturas_cliente)
    entrada = _cache_pares.get(clave_cache)
    if entrada is not None and entrada[0] == huella:
        return entrada[1]

    pares: Dict[float, str] = {}
    n = len(facturas_cliente)
    for i in range(n):
        si = _redondear(facturas_cliente[i]["saldo_pendiente"])
        ki = _clave_factura(facturas_cliente[i])
        for j in range(i + 1, n):
            sj = _redondear(facturas_cliente[j]["saldo_pendiente"])
            suma = _redondear(si + sj)
            pares.setdefault(suma, f"{ki}+{_clave_factura(facturas_cliente[j])}")

    _cache_pares[clave_cache] = (huella, pares)
    return pares


def find_matching_facturas(
    facturas_cliente: List[Dict],
    monto_deposito: float,
    cod_cliente: str = "",
    tolerance: float = TOLERANCIA_MONTO,
    excluidas: Optional[Set[str]] = None,
) -> Optional[List[Dict]]:
    """
    Busca 1 factura o una combinacion de 2 o 3 facturas cuya suma coincida
    con el monto del deposito (tolerancia de centavos).

    facturas_cliente puede ser la UNION de facturas de varios establecimientos
    (grupo por razon social): cada factura conserva su codigo_cliente y el
    resultado lo devuelve por factura, de modo que un pago individual sigue
    atribuyendose al establecimiento exacto.

    excluidas: claves internas "CODIGO|NUMERO" de facturas ya consumidas por
    depositos anteriores de la MISMA corrida (FACTURAS_UNA_SOLA_VEZ). Esas
    facturas se omiten del pool, de modo que el siguiente deposito toma la
    SIGUIENTE factura disponible del mismo monto.
    """
    if not facturas_cliente or monto_deposito <= 0:
        return None

    # Excluir facturas ya consumidas por depositos anteriores de la corrida
    facturas_disponibles = facturas_cliente
    if excluidas:
        facturas_disponibles = [
            f for f in facturas_cliente
            if _clave_factura(f) not in excluidas
        ]
        if not facturas_disponibles:
            return None

    # Index de saldos exactos -> clave interna (O(1) para 1 sola factura)
    saldos_map: Dict[float, str] = {}
    for fac in facturas_disponibles:
        saldo = _redondear(fac["saldo_pendiente"])
        if saldo <= 0:
            continue
        saldos_map.setdefault(saldo, _clave_factura(fac))

    def _armar_resultado(claves: List[str]) -> List[Dict]:
        by_clave = {_clave_factura(f): f for f in facturas_disponibles}
        resultado = []
        for k in claves:
            f = by_clave[k]
            item = {
                "factura": f["numero_factura"],
                "monto": _redondear(f["saldo_pendiente"]),
                "codigo_cliente": f.get("codigo_cliente", ""),
            }
            est = f.get("nombre_establecimiento", "")
            if est:
                item["establecimiento"] = est
            resultado.append(item)
        return resultado

    # --- NIVEL 1: 1 sola factura (O(1)) ---
    objetivo = _redondear(monto_deposito)
    if objetivo in saldos_map:
        return _armar_resultado([saldos_map[objetivo]])

    # --- NIVEL 2: combinacion de 2 facturas (O(n)) ---
    # Por cada factura f, buscamos si existe otra g tal que:
    # saldo_f + saldo_g == monto  =>  saldo_g == monto - saldo_f
    for fac in facturas_disponibles:
        saldo_f = _redondear(fac["saldo_pendiente"])
        if saldo_f <= 0 or saldo_f >= objetivo:
            continue
        complemento = _redondear(objetivo - saldo_f)
        if complemento in saldos_map:
            k_g = saldos_map[complemento]
            k_f = _clave_factura(fac)
            if k_g != k_f:
                return _armar_resultado([k_f, k_g])

    # --- NIVEL 3: combinacion de 3 facturas (meet-in-the-middle, O(n)) ---
    if MAX_FACTURAS_COMBO >= 3 and len(facturas_disponibles) >= 3:
        # El cache de pares esta construido sobre el pool COMPLETO del
        # cliente: con exclusiones activas puede contener pares que ya no
        # existen, por eso solo se usa cuando excluidas esta vacio.
        if excluidas:
            pares_map: Dict[float, str] = {}
            n = len(facturas_disponibles)
            for i in range(n):
                si = _redondear(facturas_disponibles[i]["saldo_pendiente"])
                ki = _clave_factura(facturas_disponibles[i])
                for j in range(i + 1, n):
                    sj = _redondear(facturas_disponibles[j]["saldo_pendiente"])
                    suma = _redondear(si + sj)
                    pares_map.setdefault(suma, f"{ki}+{_clave_factura(facturas_disponibles[j])}")
        else:
            pares_map = _obtener_cache_pares(cod_cliente or "_anon", facturas_cliente)
        for fac in facturas_disponibles:
            saldo_f = _redondear(fac["saldo_pendiente"])
            if saldo_f <= 0 or saldo_f >= objetivo:
                continue
            complemento = _redondear(objetivo - saldo_f)
            if complemento in pares_map:
                par_str = pares_map[complemento]  # "clave_i+clave_j"
                k_i, k_j = par_str.split("+")
                k_f = _clave_factura(fac)
                if k_i != k_f and k_j != k_f:
                    return _armar_resultado([k_f, k_i, k_j])

    return None


def tokenizar(texto_limpio: str, stopwords: set) -> Set[str]:
    """
    Extrae tokens significativos de un texto ya limpiado (clean_text).
    Filtra stopwords y tokens con digitos (referencias bancarias, numeros de
    documento, etc.) que no aportan identidad de cliente.
    """
    tokens: Set[str] = set()
    for p in texto_limpio.split():
        if len(p) < 3 or p in stopwords:
            continue
        # Descartar tokens que contengan digitos (ej. "12345", "FAC123")
        if any(ch.isdigit() for ch in p):
            continue
        tokens.add(p)
    return tokens


def construir_indice_palabras(
    clientes_dict: Dict[str, Dict],
    stopwords: set,
) -> Dict[str, List[str]]:
    """
    Indice invertido palabra -> [codigo_cliente] construido UNA SOLA VEZ.
    La longitud de cada lista es la frecuencia documental (df) de la palabra,
    que se usa para ponderar su rareza en evaluar_nombre().
    """
    indice: Dict[str, List[str]] = {}
    for cod, data in clientes_dict.items():
        razon_limpia = data.get("razon_social_limpia", "")
        if not razon_limpia:
            continue
        for palabra in tokenizar(razon_limpia, stopwords):
            indice.setdefault(palabra, []).append(cod)
    return indice


def evaluar_nombre(
    tokens_banco: Set[str],
    indice_palabras: Dict[str, List[str]],
    total_clientes: int,
) -> Dict:
    """
    Evalua que tan bien explica un concepto bancario a los clientes del ERP.

    Puntaje por cliente = suma de log(N/df) de cada palabra compartida:
    una palabra que tienen pocos clientes (ej. "OFLET") pesa mucho mas que
    un apellido comun (ej. "MARTINEZ").

    Devuelve:
      estado:    "FUERTE"   -> >= MIN_PALABRAS_COINCIDENTES palabras,
                              cobertura >= COBERTURA_MINIMA y sin empate
                              cercano; puede asignar por nombre solo.
                 "DEBIL"    -> hay solapamiento pero no llega a fuerte;
                               solo sirve como sugerencia o para cruzar
                               con el monto.
                 "AMBIGUO"  -> el mejor y el segundo estan separados por
                               menos de MARGEN_AMBIGUEDAD_SCORE; jamas
                               asigna por nombre, solo cruza con monto.
                 "NINGUNO"  -> ninguna palabra del concepto esta en el ERP.
      mejor_cod: codigo del mejor candidato (o None).
      conteo:    palabras del concepto que comparte mejor_cod.
      cobertura: conteo / total de palabras significativas del concepto.
      candidatos: todos los codigos con solapamiento, mejor primero.
      palabra_larga: True si alguna palabra compartida alcanza
                     MIN_PALABRA_SIGNIFICATIVA (para sugerencias debiles).
    """
    resultado = {
        "estado": "NINGUNO",
        "mejor_cod": None,
        "conteo": 0,
        "cobertura": 0.0,
        "ambiguo": False,
        "candidatos": [],
        "palabra_larga": False,
    }
    if not tokens_banco or not indice_palabras or total_clientes <= 0:
        return resultado

    scores: Dict[str, float] = {}
    coincidentes: Dict[str, Set[str]] = {}
    for tok in tokens_banco:
        cods = indice_palabras.get(tok)
        if not cods:
            continue
        df = len(cods)
        peso = math.log(total_clientes / df) if df < total_clientes else 0.0
        for cod in cods:
            scores[cod] = scores.get(cod, 0.0) + peso
            coincidentes.setdefault(cod, set()).add(tok)

    if not scores:
        return resultado

    ranking = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    mejor_cod, mejor_score = ranking[0]
    segundo_score = ranking[1][1] if len(ranking) > 1 else None
    ambiguo = (
        segundo_score is not None
        and (mejor_score - segundo_score) < MARGEN_AMBIGUEDAD_SCORE
    )

    tokens_mejor = coincidentes[mejor_cod]
    conteo = len(tokens_mejor)
    cobertura = conteo / len(tokens_banco)
    palabra_larga = any(len(t) >= MIN_PALABRA_SIGNIFICATIVA for t in tokens_mejor)

    if ambiguo:
        estado = "AMBIGUO"
    elif conteo >= MIN_PALABRAS_COINCIDENTES and cobertura >= COBERTURA_MINIMA:
        estado = "FUERTE"
    else:
        estado = "DEBIL"

    resultado.update({
        "estado": estado,
        "mejor_cod": mejor_cod,
        "conteo": conteo,
        "cobertura": cobertura,
        "ambiguo": ambiguo,
        "candidatos": [cod for cod, _ in ranking],
        "palabra_larga": palabra_larga,
    })
    return resultado
