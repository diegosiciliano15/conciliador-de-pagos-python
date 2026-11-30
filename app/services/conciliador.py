"""
Pipeline de conciliacion banco <-> ERP.

Extraido de main.py para que el endpoint y el script de evaluacion
(evaluar_matching.py) compartan exactamente la misma logica.

AGRUPACION POR RAZON SOCIAL: en el ERP, el codigo de cliente representa un
ESTABLECIMIENTO y varios codigos pueden compartir la misma razon social
(titular). Con AGRUPAR_POR_RAZON, el nombre/alias resuelven al GRUPO y el
monto se busca en la UNION de facturas de todos los codigos del grupo
(pagos combinados entre establecimientos). Cada factura sugerida conserva su
propio codigo_cliente, de modo que un pago INDIVIDUAL sigue atribuyendose al
establecimiento exacto.

Orden de niveles por movimiento bancario:

  NIVEL 1  ALIAS guardado manualmente        -> asigna (al grupo del codigo)
  NIVEL 2  Nombre FUERTE (>=2 palabras,
           cobertura >= COBERTURA_MINIMA,
           margen sobre el 2do mejor)        -> asigna
  NIVEL 2b RapidFuzz con >= 2 tokens en
           comun con la razon social         -> asigna
  NIVEL 3  MONTO exacto global (indice O(1)),
           elevado a nivel de grupo:
            - 1 grupo unico                  -> asigna
            - varios grupos -> se cruzan con
              los candidatos debiles del
              NIVEL 2 -> 1 solo: MONTO+PALABRA
  NIVEL 4  Nombre debil SIN monto:
            - mejor candidato claro          -> AMARILLO (sugerencia)
            - ambiguo                        -> ROJO

Semáforo:
  VERDE    el monto cuadra con factura(s) del grupo asignado
  AMARILLO grupo asignado pero requiere revision (monto no cuadra,
           evidencia debil, monto ambiguo, o etiqueta de saldo anterior)
  ROJO     sin grupo o sin evidencia suficiente

Etiquetas de saldo anterior (cliente conocido, monto sin factura):
  SIN_COINCIDENCIA  el deposito no cuadra con ninguna factura ni
                    combinacion -> posible pago parcial o saldo anterior
                    fuera del export del ERP.
  EXCEDE_PENDIENTE  el deposito excede la suma de TODO lo pendiente
                    exportado del grupo -> posible anticipo o saldo
                    anterior fuera del export.
  Ambas solo etiquetan (siguen AMARILLO); nunca cierran solas.
"""

from typing import Dict, List, Tuple

import re
from rapidfuzz import fuzz, process

from app.config import (
    AGRUPAR_POR_RAZON,
    FACTURAS_UNA_SOLA_VEZ,
    FUZZ_CUTOFF,
    MARGEN_AMBIGUEDAD,
    MIN_PALABRAS_COINCIDENTES,
    STOPWORDS_BANCO,
    STOPWORDS_CLIENTE,
    TOLERANCIA_MONTO,
)
from app.services.matching_engine import (
    construir_indice_montos,
    construir_indice_palabras,
    evaluar_nombre,
    find_matching_facturas,
    tokenizar,
    _cache_pares,
)
from app.services.normalizer import clean_text


def _construir_grupos(facturas: List[Dict]) -> Dict[str, Dict]:
    """
    Agrupa las facturas del ERP por razon social limpia (titular).

    Cada grupo:
      id                 clave del grupo (razon social limpia, o el codigo si
                         falta la razon)
      razon_social        texto original del titular
      razon_social_limpia texto normalizado para matching
      codigos             codigos de establecimiento del grupo (orden de
                          aparicion)
      facturas            union de facturas de todos los codigos; cada una
                          conserva su codigo_cliente y
                          nombre_establecimiento

    Con AGRUPAR_POR_RAZON=False cada codigo de cliente es su propio grupo
    (comportamiento anterior).
    """
    grupos: Dict[str, Dict] = {}

    if not AGRUPAR_POR_RAZON:
        for f in facturas:
            cod = f["codigo_cliente"]
            g = grupos.get(cod)
            if g is None:
                g = {
                    "id": cod,
                    "razon_social": f["razon_social"],
                    "razon_social_limpia": clean_text(f["razon_social"]),
                    "codigos": [cod],
                    "facturas": [],
                }
                grupos[cod] = g
            g["facturas"].append(f)
        return grupos

    for f in facturas:
        razon_limpia = clean_text(f["razon_social"])
        gid = razon_limpia or f["codigo_cliente"]
        g = grupos.get(gid)
        if g is None:
            g = {
                "id": gid,
                "razon_social": f["razon_social"],
                "razon_social_limpia": razon_limpia,
                "codigos": [],
                "facturas": [],
            }
            grupos[gid] = g
        if f["codigo_cliente"] not in g["codigos"]:
            g["codigos"].append(f["codigo_cliente"])
        g["facturas"].append(f)
    return grupos


def conciliar(
    movimientos: List[Dict],
    facturas: List[Dict],
    alias_map: Dict[str, str] = None,
) -> Tuple[List[Dict], Dict[str, Dict]]:
    """
    Ejecuta el matching de todos los movimientos bancarios contra las
    facturas del ERP. Devuelve (resultados, grupos_dict).

    alias_map: {alias_limpio: codigo_cliente} — el codigo se eleva al grupo
    que lo contiene; si el codigo ya no existe en el ERP, el alias se ignora.
    """
    alias_map = alias_map or {}

    # Invalidar la cache de pares del motor: cada corrida puede traer un
    # ERP distinto (mismos codigos, otros saldos). Sin este clear, los
    # pares cacheados de la corrida anterior se reusarian (datos stale).
    _cache_pares.clear()

    grupos = _construir_grupos(facturas)
    grupos_por_codigo: Dict[str, str] = {}
    for gid, g in grupos.items():
        for cod in g["codigos"]:
            grupos_por_codigo[cod] = gid

    # --- Precomputos (una sola vez, O(facturas + palabras)) ---
    indice_palabras = construir_indice_palabras(grupos, STOPWORDS_CLIENTE)
    total_grupos = len(grupos)

    razones_limpias: List[str] = []
    grupos_por_razon: List[str] = []
    tokens_por_razon: List[set] = []
    for gid, g in grupos.items():
        r = g.get("razon_social_limpia", "")
        if r:
            razones_limpias.append(r)
            grupos_por_razon.append(gid)
            tokens_por_razon.append(tokenizar(r, STOPWORDS_CLIENTE))

    indice_montos_global = construir_indice_montos(facturas)

    # NIVEL 0 (Promerica y otros bancos que citan el documento): indice de
    # sufijos numericos de las facturas ERP -> factura. El banco da el
    # numero "16687"; la factura del ERP es "CCFE016687". Se normaliza por
    # entero para ignorar ceros a la izquierda.
    indice_sufijos_factura: Dict[str, List[Dict]] = {}
    for f in facturas:
        num = str(f.get("numero_factura", ""))
        m = re.search(r"(\d{4,})$", num)
        if m:
            clave = str(int(m.group(1)))
            indice_sufijos_factura.setdefault(clave, []).append(f)

    resultados = []
    # Facturas ya asignadas a depositos anteriores de esta corrida
    # (FACTURAS_UNA_SOLA_VEZ): los depositos siguientes no pueden volver a
    # sugerirlas; buscan la siguiente factura disponible del mismo monto.
    facturas_consumidas: set = set()

    for mov in movimientos:
        # Entradas tolerantes: un movimiento incompleto no debe tumbar la
        # corrida (KeyError/TypeError -> 500). Se normaliza a valores seguros.
        concepto_orig = mov.get("concepto_original") or ""
        concepto_limpio = clean_text(concepto_orig)
        raw_monto = mov.get("monto_abono")
        monto = float(raw_monto) if isinstance(raw_monto, (int, float)) else 0.0

        gid_asignado = None
        cod_alias = None  # codigo concreto elegido via alias (si aplica)
        metodo_match = None
        facturas_sugeridas = []
        estado_semaforo = "ROJO"
        # True -> el monto cuadra pero la evidencia es debil, forzar AMARILLO
        forzar_revision = False

        tokens_banco = tokenizar(concepto_limpio, STOPWORDS_BANCO)
        evaluacion = evaluar_nombre(tokens_banco, indice_palabras, total_grupos)
        candidatos_nombre = evaluacion["candidatos"]  # gids

        # Nota para depurar un numero de factura del banco no hallado en ERP
        nota_numero = None

        # NIVEL 0: Numero de FACTURA citado por el banco (Promerica y otros).
        # La descripcion del banco trae el numero del documento ("Pago dte
        # 16687"); se busca la factura ERP cuyo numero termine con ese
        # valor. Es la evidencia mas directa: asigna el grupo de esa
        # factura y la sugiere aunque el monto no cuadre (pago parcial).
        num_banco = mov.get("numero_factura_banco")
        if not gid_asignado and num_banco:
            clave_num = str(int(num_banco)) if str(num_banco).isdigit() else str(num_banco)
            candidatos_factura = indice_sufijos_factura.get(clave_num, [])
            # Elegir la primera factura NO consumida de ese numero
            factura_elegida = None
            for fac in candidatos_factura:
                clave_int = f"{fac.get('codigo_cliente', '')}|{fac['numero_factura']}"
                if FACTURAS_UNA_SOLA_VEZ and clave_int in facturas_consumidas:
                    continue
                factura_elegida = fac
                break

            if factura_elegida is not None:
                gid_asignado = grupos_por_codigo.get(factura_elegida["codigo_cliente"])
                if gid_asignado is not None:
                    monto_factura = round(float(factura_elegida["saldo_pendiente"]), 2)
                    item = {
                        "factura": factura_elegida["numero_factura"],
                        "monto": monto_factura,
                        "codigo_cliente": factura_elegida.get("codigo_cliente", ""),
                    }
                    est = factura_elegida.get("nombre_establecimiento", "")
                    if est:
                        item["establecimiento"] = est
                    facturas_sugeridas = [item]
                    metodo_match = f"NUMERO_FACTURA (banco {num_banco})"
                    # El monto no cuadra con la factura citada -> pago
                    # parcial o excedente; no cerrar en VERDE.
                    if abs(monto - monto_factura) > TOLERANCIA_MONTO:
                        forzar_revision = True
            else:
                # Tenia numero de factura pero no hay factura pendiente
                # (o ya fue consumida) en el ERP.
                nota_numero = f"FACTURA_NO_ENCONTRADA (numero {num_banco})"

        # NIVEL 1: Búsqueda exacta por Alias guardado
        if concepto_limpio in alias_map:
            cod = alias_map[concepto_limpio]
            gid = grupos_por_codigo.get(cod)
            if gid is not None:
                # El alias tiene prioridad: si el NIVEL 0 habia asignado OTRO
                # grupo con su factura, descartarla para no mezclar grupos.
                if gid_asignado is not None and gid != gid_asignado:
                    facturas_sugeridas = []
                    forzar_revision = False
                gid_asignado = gid
                cod_alias = cod
                metodo_match = "ALIAS"

        # NIVEL 2: Nombre FUERTE (>= MIN_PALABRAS_COINCIDENTES palabras,
        # cobertura suficiente y margen sobre el segundo mejor grupo)
        if not gid_asignado and evaluacion["estado"] == "FUERTE":
            gid_asignado = evaluacion["mejor_cod"]
            metodo_match = (
                f"INDEX_MATCH ({evaluacion['conteo']} palabras, "
                f"cobertura {evaluacion['cobertura']:.0%})"
            )

        # NIVEL 2b: RapidFuzz token_set_ratio (solo si el indice no asigno).
        # Guardia multi-palabra: la razon social elegida debe compartir al
        # menos MIN_PALABRAS_COINCIDENTES tokens con el concepto bancario.
        if not gid_asignado and razones_limpias and tokens_banco:
            matches = process.extract(
                concepto_limpio,
                razones_limpias,
                scorer=fuzz.token_set_ratio,
                score_cutoff=FUZZ_CUTOFF,
                limit=2,
            )
            if matches:
                (_, score1, idx1) = matches[0]
                score2 = matches[1][1] if len(matches) > 1 else 0
                compartidos = tokens_banco & tokens_por_razon[idx1]
                if (
                    (score1 - score2) >= MARGEN_AMBIGUEDAD
                    and len(compartidos) >= MIN_PALABRAS_COINCIDENTES
                ):
                    gid_asignado = grupos_por_razon[idx1]
                    metodo_match = f"FUZZY ({score1:.0f}%)"

        # NIVEL 3: Monto exacto global (indice O(1)), elevado a nivel de
        # grupo: varios candidatos del MISMO grupo dejan de ser ambiguos.
        if not gid_asignado and monto > 0:
            candidatos = indice_montos_global.get(round(float(monto), 2), [])

            gids_por_monto: List[str] = []
            for c in candidatos:
                gid = grupos_por_codigo.get(c["codigo_cliente"])
                if gid is not None and gid not in gids_por_monto:
                    gids_por_monto.append(gid)

            if len(gids_por_monto) == 1:
                gid_asignado = gids_por_monto[0]
                metodo_match = "MONTO_EXACTO_GLOBAL"
                # El monto dice un grupo pero el concepto nombra a otro
                # (debil) -> no cerrar solo, dejar a revision.
                if candidatos_nombre and gid_asignado not in candidatos_nombre:
                    metodo_match += " (conflicto nombre)"
                    forzar_revision = True
            elif len(gids_por_monto) > 1:
                # Monto ambiguo entre grupos: el nombre debil sirve
                # para desempatar.
                conjunto_nombre = set(candidatos_nombre)
                gids_inter: List[str] = []
                if conjunto_nombre:
                    for gid in gids_por_monto:
                        if gid in conjunto_nombre and gid not in gids_inter:
                            gids_inter.append(gid)
                if len(gids_inter) == 1:
                    gid_asignado = gids_inter[0]
                    metodo_match = "MONTO+PALABRA"
                    # El monto global es ambiguo aunque el nombre apunte a
                    # un solo grupo -> requiere revision humana.
                    forzar_revision = True
                else:
                    metodo_match = "MONTO_AMBIGUO"
                    # No se asigna grupo; queda ROJO para revision manual.

        # NIVEL 4: Nombre debil/deambiguo SIN respaldo de monto.
        # Solo se sugiere (AMARILLO) si hay UN mejor candidato claro;
        # no se escribe nada en base de datos.
        if not gid_asignado and evaluacion["estado"] == "DEBIL":
            if (
                evaluacion["conteo"] >= MIN_PALABRAS_COINCIDENTES
                or evaluacion["palabra_larga"]
            ):
                gid_asignado = evaluacion["mejor_cod"]
                nota_monto = " monto ambiguo" if metodo_match == "MONTO_AMBIGUO" else ""
                metodo_match = (
                    f"NOMBRE_DEBIL ({evaluacion['conteo']} palabra"
                    f"{'s' if evaluacion['conteo'] != 1 else ''}, "
                    f"cobertura {evaluacion['cobertura']:.0%});{nota_monto}"
                )

        # Evaluacion final: el grupo asignado debe cuadrar por MONTO para
        # cerrar en VERDE; si no, queda AMARILLO a revision (con etiqueta
        # de saldo anterior cuando el deposito no cuadra con nada exportado).
        razon_social_fila = ""
        codigos_fila: List[str] = []
        if gid_asignado and gid_asignado in grupos:
            g = grupos[gid_asignado]
            razon_social_fila = g["razon_social"]
            codigos_fila = g["codigos"]

            if not facturas_sugeridas:
                coincidencias = find_matching_facturas(
                    g["facturas"], monto, cod_cliente=gid_asignado,
                    excluidas=facturas_consumidas if FACTURAS_UNA_SOLA_VEZ else None,
                )
                if coincidencias:
                    facturas_sugeridas = coincidencias
                    estado_semaforo = "AMARILLO" if forzar_revision else "VERDE"
                else:
                    # Grupo hallado pero el monto no cuadra con ninguna
                    # factura ni combinacion -> revision, con etiqueta que
                    # explica al revisor que puede ser un saldo anterior.
                    estado_semaforo = "AMARILLO"
                    total_pendiente = round(
                        sum(f["saldo_pendiente"] for f in g["facturas"]), 2
                    )
                    if monto > total_pendiente + TOLERANCIA_MONTO:
                        etiqueta = "EXCEDE_PENDIENTE (posible anticipo o saldo anterior)"
                    else:
                        etiqueta = "SIN_COINCIDENCIA (posible pago parcial o saldo anterior)"
                    metodo_match = f"{metodo_match} | {etiqueta}" if metodo_match else etiqueta
            else:
                estado_semaforo = "AMARILLO" if forzar_revision else "VERDE"

        # Codigo de la fila: el del establecimiento de la factura que cuadro
        # (pago individual -> su codigo exacto); si no hay factura, el codigo
        # del alias si vino de ahi, si no el representante del grupo.
        codigo_fila = None
        if facturas_sugeridas and facturas_sugeridas[0].get("codigo_cliente"):
            codigo_fila = facturas_sugeridas[0]["codigo_cliente"]
        elif cod_alias:
            codigo_fila = cod_alias
        elif codigos_fila:
            codigo_fila = codigos_fila[0]

        # FACTURAS_UNA_SOLA_VEZ: consumir las facturas sugeridas por ESTE
        # deposito (VERDE o AMARILLO con sugerencia) para que los depositos
        # siguientes no vuelvan a proponerlas. Clave = "CODIGO|NUMERO" en el
        # mismo formato que _clave_factura (facturas_sugeridas son dicts
        # ligeros con "factura", no el dict original del ERP).
        if FACTURAS_UNA_SOLA_VEZ and facturas_sugeridas:
            for f in facturas_sugeridas:
                facturas_consumidas.add(
                    f"{f.get('codigo_cliente', '')}|{f.get('factura', '')}"
                )

        # El banco cito un numero de factura que no esta en el ERP (o ya se
        # consumio): dejar constancia en el metodo aunque quede ROJO.
        if nota_numero and estado_semaforo == "ROJO":
            metodo_match = (
                f"{metodo_match} | {nota_numero}" if metodo_match else nota_numero
            )

        resultados.append({
            "banco": "",
            "fecha": mov.get("fecha", ""),
            "referencia": mov.get("referencia", ""),
            "depositante_original": concepto_orig,
            "monto": monto,
            "codigo_cliente": codigo_fila,
            "razon_social": razon_social_fila,
            "total_establecimientos": len(codigos_fila),
            "facturas_sugeridas": facturas_sugeridas,
            "estado": estado_semaforo,
            "metodo_match": metodo_match,
            "tokens_banco": sorted(tokens_banco),
        })

    return resultados, grupos
