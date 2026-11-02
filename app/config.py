"""
Configuracion centralizada del motor de conciliacion.
Todos los umbrales de matching viven aqui para poder ajustarlos sin tocar la logica.
"""

# --- Matching por nombre (texto) ---
# Umbral alto de RapidFuzz para priorizar precision sobre recall.
FUZZ_CUTOFF = 80

# Diferencia minima de score que debe haber entre el mejor y el segundo mejor
# candidato para considerar que la deteccion no es ambigua.
MARGEN_AMBIGUEDAD = 5

# Longitud minima de una palabra para considerarla "debil" (unica palabra
# coincidente). NO acepta por si sola: solo se usa como candidata para
# cruzarla con el monto (ver NIVEL 4 del pipeline).
MIN_PALABRA_SIGNIFICATIVA = 6

# Minimo OBLIGATORIO de palabras del banco que deben coincidir con la
# razon social para aceptar un match de nombre AUTONOMO (sin respaldo
# del monto). Coincidir con menos palabras => nombre "debil".
MIN_PALABRAS_COINCIDENTES = 2

# Fraccion minima de las palabras significativas del concepto bancario
# que deben estar en la razon social del cliente (cobertura del banco).
# 0.5: mitad del concepto; evita aceptar por 2 palabras de un concepto largo.
COBERTURA_MINIMA = 0.5

# Margen minimo entre el puntaje del mejor y el segundo mejor cliente
# (puntaje ponderado por rareza de la palabra) para no considerar
# la deteccion de nombre como ambigua.
MARGEN_AMBIGUEDAD_SCORE = 1.0

# --- Matching por monto ---
# Tolerancia en centavos para considerar que dos montos coinciden.
TOLERANCIA_MONTO = 0.01

# Tope de facturas que se pueden combinar para cuadrar un deposito.
# 3 es el punto optimal: cubre la mayoria de los casos reales sin riesgo
# de explosion combinatoria.
MAX_FACTURAS_COMBO = 3

# --- Facturas consumidas (una sola vez por corrida) ---
# Cuando un deposito cierra con factura(s) sugerida(s) (VERDE o AMARILLO),
# esas facturas se marcan como consumidas y los SIGUIENTES depositos de la
# misma corrida no pueden volver a sugerirlas: buscan la siguiente factura
# disponible del mismo monto (en cualquier establecimiento del grupo).
# Evita que varios pagos del mismo monto sugieran la misma factura.
# El consumo es en memoria y dura solo la corrida (cada subida recalcula).
FACTURAS_UNA_SOLA_VEZ = True

# --- Agrupacion por razon social ---
# Los codigos de cliente del ERP representan ESTABLECIMIENTOS; varios codigos
# pueden compartir la misma razon social (titular). Con esta bandera, el
# nombre/alias resuelven al GRUPO y el monto se busca en la union de facturas
# de todos los codigos del grupo (pagos combinados entre establecimientos).
# Cada factura sugerida conserva su propio codigo_cliente.
AGRUPAR_POR_RAZON = True

# --- Stopwords ---
# Palabras genericas del lado del cliente (razon social) que no aportan
# identidad y deben ignorarse al construir el indice de palabras.
# Incluye sufijos legales (S.A., C.V., LTD...) y terminos comerciales
# genericos muy comunes en razones sociales de El Salvador que por si solos
# no identifican a un cliente (ej. "SERVICIOS", "EMPRESA", "GRUPO").
STOPWORDS_CLIENTE = {
    # Sufijos legales / abreviaturas
    "DEL", "LAS", "LOS", "POR", "CON", "UNA", "PAG", "DE", "LA", "EL",
    "SA", "CV", "SAS", "LTDA", "LTD", "INC", "LLC", "THE", "AND", "PARA",
    "DES", "TODO", "TODOS",
    # Terminos comerciales genericos (no identifican por si solos)
    "EMPRESA", "EMPRESAS", "SERVICIO", "SERVICIOS", "COMERCIAL", "COMERCIALES",
    "GRUPO", "INTERNACIONAL", "INTERNACIONALES", "DISTRIBUIDORA", "DISTRIBUIDORES",
    "SOLUCIONES", "SOLUCION", "INDUSTRIAL", "INDUSTRIALES", "GENERAL", "GENERALES",
    "ESPECIALIZADA", "ESPECIALIZADOS", "SISTEMAS", "SISTEMA", "CONSULTORIA",
    "CONSULTORES", "ASOCIACION", "COOPERATIVA", "FUNDACION", "CENTRO", "CENTROS",
    "TIENDA", "TIENDAS", "ALMACEN", "ALMACENES", "MERCADO", "MERCADOS",
    "IMPORTADORA", "EXPORTADORA", "IMPORT", "EXPORT", "PROVEEDORA", "PROVEEDORES",
    "DISTRIBUIDOR", "CORPORACION", "CORPORATIVA", "CORPORATIVO", "CONSTRUCTORA",
    "CONSTRUCCIONES", "TRANSPORTES", "TRANSPORTE", "LOGISTICA", "AGENCIA", "AGENCIAS",
}

# Palabras genericas del lado bancario (depositante/concepto) que suelen
# aparecer en movimientos bancarios pero no identifican al cliente.
# Incluye prefijos y conceptos tipicos de Agricola (REMESA, NOTA DE ABONO,
# CTA.CTE., TEF) ademas de los generales de Davivienda.
STOPWORDS_BANCO = STOPWORDS_CLIENTE | {
    "PAGO", "PAGOS", "TRANSFERENCIA", "TRANSF", "DEPOSITO", "DEP",
    "EFECTIVO", "CONSIGNA", "CONSIGNACION", "RECIBO", "RECIBOS",
    "CLIENTE", "CLIENTES", "REFERENCIA", "REF", "NUM", "NUMERO",
    "CANCELACION", "ABONO", "ABONOS", "COBRO", "COBROS", "BANCO",
    "SALDO", "FACTURA", "FACTURAS", "COMPROBANTE", "ORDEN",
    "TRANSFERIDO", "TRANSFERIDA", "DEPOSITADO", "DEPOSITADA",
    "REMITENTE", "EMISOR", "BENEFICIARIO", "PAGADO", "PAGADA",
    # Agricola / generales de otros bancos
    "REMESA", "REMESAS", "NOTA", "CTA", "CTE", "TEF",
}
