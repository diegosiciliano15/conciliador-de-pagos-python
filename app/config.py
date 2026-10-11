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

# Longitud minima de una palabra "significativa" para aceptar un match
# del indice invertido con una sola palabra (ej. "OFLET").
MIN_PALABRA_SIGNIFICATIVA = 6

# Minimo de palabras del banco que deben coincidir con la razon social
# cuando ninguna palabra individual alcanza MIN_PALABRA_SIGNIFICATIVA.
MIN_PALABRAS_COINCIDENTES = 2

# --- Matching por monto ---
# Tolerancia en centavos para considerar que dos montos coinciden.
TOLERANCIA_MONTO = 0.01

# Tope de facturas que se pueden combinar para cuadrar un deposito.
# 3 es el punto optimal: cubre la mayoria de los casos reales sin riesgo
# de explosion combinatoria.
MAX_FACTURAS_COMBO = 3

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
STOPWORDS_BANCO = STOPWORDS_CLIENTE | {
    "PAGO", "PAGOS", "TRANSFERENCIA", "TRANSF", "DEPOSITO", "DEP",
    "EFECTIVO", "CONSIGNA", "CONSIGNACION", "RECIBO", "RECIBOS",
    "CLIENTE", "CLIENTES", "REFERENCIA", "REF", "NUM", "NUMERO",
    "CANCELACION", "ABONO", "ABONOS", "COBRO", "COBROS", "BANCO",
    "SALDO", "FACTURA", "FACTURAS", "COMPROBANTE", "ORDEN",
    "TRANSFERIDO", "TRANSFERIDA", "DEPOSITADO", "DEPOSITADA",
    "REMITENTE", "EMISOR", "BENEFICIARIO", "PAGADO", "PAGADA",
}
