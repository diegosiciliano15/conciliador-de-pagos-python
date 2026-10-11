from fastapi import FastAPI, UploadFile, File, Form, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from rapidfuzz import fuzz, process
from sqlalchemy.orm import Session
import tempfile
import os

from app.database.models import init_db, SessionLocal, ClienteModel, AliasClienteModel
from app.parsers.bank_davivienda import parse_davivienda
from app.parsers.erp_parser import parse_erp_facturas
from app.services.normalizer import clean_text
from app.services.matching_engine import find_matching_facturas, construir_indice_montos
from app.config import (
    FUZZ_CUTOFF,
    MARGEN_AMBIGUEDAD,
    MIN_PALABRA_SIGNIFICATIVA,
    MIN_PALABRAS_COINCIDENTES,
    STOPWORDS_BANCO,
    STOPWORDS_CLIENTE,
)

app = FastAPI(title="Conciliador Bancario")

# Permitir peticiones desde la interfaz web local
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)


@app.on_event("startup")
def startup_event():
    init_db()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _tokenizar(texto_limpio: str, stopwords: set) -> set:
    """
    Extrae tokens significativos de un texto ya limpiado (clean_text).
    Filtra stopwords y tokens con digitos (referencias bancarias, numeros de
    documento, etc.) que no aportan identidad de cliente.
    """
    tokens = set()
    for p in texto_limpio.split():
        if len(p) < 3 or p in stopwords:
            continue
        # Descartar tokens que contengan digitos (ej. "12345", "FAC123")
        if any(ch.isdigit() for ch in p):
            continue
        tokens.add(p)
    return tokens


# Servir la interfaz web principal
@app.get("/", response_class=HTMLResponse)
async def read_item():
    with open("app/templates/index.html", "r", encoding="utf-8") as f:
        return f.read()


@app.post("/api/procesar")
async def procesar_conciliacion(
    file_banco: UploadFile = File(...),
    file_erp: UploadFile = File(...),
    banco_nombre: str = Form("Davivienda"),
    db: Session = Depends(get_db)
):
    """
    Procesa los dos archivos subidos y realiza la coincidencia automatica.
    """
    # 1. Guardar archivos temporalmente para su lectura
    with tempfile.NamedTemporaryFile(delete=False, suffix=".xls") as tmp_banco:
        tmp_banco.write(await file_banco.read())
        path_banco = tmp_banco.name

    with tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx") as tmp_erp:
        tmp_erp.write(await file_erp.read())
        path_erp = tmp_erp.name

    try:
        # 2. Extraer datos con los parsers
        movimientos = parse_davivienda(path_banco)
        facturas = parse_erp_facturas(path_erp)

        # 3. Registrar/Actualizar Clientes en SQLite a partir del ERP
        clientes_dict = {}
        for f in facturas:
            cod = f['codigo_cliente']
            if cod not in clientes_dict:
                clientes_dict[cod] = {
                    "razon_social": f['razon_social'],
                    "razon_social_limpia": clean_text(f['razon_social']),
                    "facturas": []
                }

        # Batch: un solo query para saber que clientes ya existen (evita N+1)
        codigos = list(clientes_dict.keys())
        existing_codes = set()
        if codigos:
            rows = db.query(ClienteModel.codigo_cliente) \
                .filter(ClienteModel.codigo_cliente.in_(codigos)).all()
            existing_codes = {r[0] for r in rows}

        nuevos_clientes = []
        for cod, data in clientes_dict.items():
            if cod not in existing_codes:
                nuevos_clientes.append(ClienteModel(
                    codigo_cliente=cod,
                    razon_social=data["razon_social"],
                    razon_social_limpia=data["razon_social_limpia"],
                ))
        if nuevos_clientes:
            db.bulk_save_objects(nuevos_clientes)
            db.commit()

        # Agrupar facturas pendientes por cliente
        for f in facturas:
            clientes_dict[f['codigo_cliente']]["facturas"].append(f)

        # 4. Cargar mapa de Alias desde SQLite
        alias_db = db.query(AliasClienteModel).all()
        alias_map = {a.alias_limpio: a.codigo_cliente for a in alias_db}

        print(f"Total de facturas leídas del ERP: {len(facturas)}")
        print(f"Total de clientes únicos en clientes_dict: {len(clientes_dict)}")

        # 5. Algoritmo de Coincidencia Optimizado
        resultados = []

        # PASO PREVIO A: Índice invertido de palabras clave de los clientes
        # (Ocurre UNA SOLA VEZ). Mapea cada palabra única -> lista de códigos.
        indice_palabras = {}
        for cod, data in clientes_dict.items():
            razon_limpia = data.get('razon_social_limpia', '')
            if not razon_limpia:
                continue
            palabras = _tokenizar(razon_limpia, STOPWORDS_CLIENTE)
            for palabra in palabras:
                indice_palabras.setdefault(palabra, []).append(cod)

        # PASO PREVIO B: Lista de razones sociales limpias para RapidFuzz.
        # Se usa solo en el NIVEL 2b para los pocos movimientos que no
        # matchearon por alias ni por indice de palabras.
        razones_limpias = []
        codigos_por_razon = []
        for cod, data in clientes_dict.items():
            r = data.get('razon_social_limpia', '')
            if r:
                razones_limpias.append(r)
                codigos_por_razon.append(cod)

        # PASO PREVIO C: Índice global de montos exactos -> [(cod_cliente, factura)]
        # Permite resolver "DEPOSITO MANUAL" u otros conceptos sin nombre en O(1),
        # sin escanear toda la cartera por cada movimiento.
        indice_montos_global = construir_indice_montos(facturas)

        # Procesar movimientos del banco
        for mov in movimientos:
            concepto_orig = mov['concepto_original']
            concepto_limpio = clean_text(concepto_orig)
            monto = mov['monto_abono']

            cod_cliente_detectado = None
            metodo_match = None
            facturas_sugeridas = []
            estado_semaforo = "ROJO"

            # NIVEL 1: Búsqueda exacta por Alias guardado
            if concepto_limpio in alias_map:
                cod_cliente_detectado = alias_map[concepto_limpio]
                metodo_match = "ALIAS"

            # NIVEL 2: Índice invertido de palabras (O(palabras del concepto))
            if not cod_cliente_detectado:
                palabras_banco = _tokenizar(concepto_limpio, STOPWORDS_BANCO)

                conteo_clientes = {}
                for palabra in palabras_banco:
                    if palabra in indice_palabras:
                        for cod in indice_palabras[palabra]:
                            conteo_clientes[cod] = conteo_clientes.get(cod, 0) + 1

                if conteo_clientes:
                    # Ordenar por conteo descendente
                    ranking = sorted(conteo_clientes.items(), key=lambda kv: kv[1], reverse=True)
                    mejor_cod, mejor_conteo = ranking[0]

                    # Guardia de ambigüedad: si hay empate con otro cliente,
                    # no se asigna (priorizamos precisión sobre recall).
                    es_ambiguo = (
                        len(ranking) > 1 and ranking[1][1] == mejor_conteo
                    )

                    # Regla de aceptación:
                    # - >= MIN_PALABRAS_COINCIDENTES palabras coincidentes, O
                    # - 1 sola palabra pero suficientemente larga (>= MIN_PALABRA_SIGNIFICATIVA)
                    palabras_largas = [
                        p for p in palabras_banco
                        if p in indice_palabras and len(p) >= MIN_PALABRA_SIGNIFICATIVA
                    ]
                    acepta_por_larga = any(
                        mejor_cod in indice_palabras[p] for p in palabras_largas
                    )
                    acepta_por_cantidad = mejor_conteo >= MIN_PALABRAS_COINCIDENTES

                    if not es_ambiguo and (acepta_por_larga or acepta_por_cantidad):
                        cod_cliente_detectado = mejor_cod
                        metodo_match = f"INDEX_MATCH ({mejor_conteo} palabras)"

            # NIVEL 2b: RapidFuzz token_set_ratio (solo si el índice falló)
            # Umbral alto (80) + margen sobre el 2do mejor para priorizar precisión.
            # Guardia extra: el concepto bancario debe contener al menos 1 token
            # significativo tras quitar stopwords/numeros. Esto evita falsos
            # positivos genericos como "SERVICIOS" -> "SERVICIOS GENERALES".
            if not cod_cliente_detectado and razones_limpias:
                tokens_banco_significativos = _tokenizar(concepto_limpio, STOPWORDS_BANCO)
                if tokens_banco_significativos:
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
                        # Rechazar si es ambiguo (muy pegado al segundo mejor)
                        if (score1 - score2) >= MARGEN_AMBIGUEDAD:
                            cod_cliente_detectado = codigos_por_razon[idx1]
                            metodo_match = f"FUZZY ({score1:.0f}%)"

            # NIVEL 3: Búsqueda Global por Monto Exacto (O(1) via índice)
            # Para depósitos sin nombre ("DEPOSITO MANUAL") u otros.
            if not cod_cliente_detectado and monto > 0:
                candidatos = indice_montos_global.get(round(float(monto), 2), [])
                # Solo aceptar si hay UN ÚNICO candidato global.
                # Si varios clientes tienen facturas con ese mismo monto,
                # es ambiguo -> se deja ROJO (precisión > recall).
                if len(candidatos) == 1:
                    unico = candidatos[0]
                    cod_cliente_detectado = unico["codigo_cliente"]
                    facturas_sugeridas = [{
                        "factura": unico["numero_factura"],
                        "monto": unico["saldo"],
                    }]
                    metodo_match = "MONTO_EXACTO_GLOBAL"
                    estado_semaforo = "VERDE"
                elif len(candidatos) > 1:
                    metodo_match = "MONTO_AMBIGUO"
                    # No se asigna cliente; queda ROJO para revisión manual.

            # Evaluación final: si ya tenemos cliente, buscar facturas por monto
            if cod_cliente_detectado and cod_cliente_detectado in clientes_dict:
                facs_cliente = clientes_dict[cod_cliente_detectado]["facturas"]

                if not facturas_sugeridas:
                    coincidencias = find_matching_facturas(
                        facs_cliente, monto, cod_cliente=cod_cliente_detectado
                    )
                    if coincidencias:
                        facturas_sugeridas = coincidencias
                        estado_semaforo = "VERDE"
                    else:
                        # Cliente hallado pero el monto no cuadra con ninguna
                        # factura ni combinación -> requiere revisión.
                        estado_semaforo = "AMARILLO"
                else:
                    estado_semaforo = "VERDE"

            resultados.append({
                "banco": banco_nombre,
                "fecha": mov['fecha'],
                "referencia": mov['referencia'],
                "depositante_original": concepto_orig,
                "monto": monto,
                "codigo_cliente": cod_cliente_detectado,
                "razon_social": clientes_dict[cod_cliente_detectado]["razon_social"] if cod_cliente_detectado and cod_cliente_detectado in clientes_dict else "",
                "facturas_sugeridas": facturas_sugeridas,
                "estado": estado_semaforo,
                "metodo_match": metodo_match
            })

        return {"status": "success", "total_movimientos": len(resultados), "data": resultados}

    finally:
        os.remove(path_banco)
        os.remove(path_erp)


@app.post("/api/alias")
def guardar_alias(
    codigo_cliente: str = Form(...),
    alias_bancario: str = Form(...),
    db: Session = Depends(get_db)
):
    """
    Guarda un nuevo alias asignado manualmente para aprendizaje futuro.
    """
    alias_limpio = clean_text(alias_bancario)

    # Verificar si ya existe
    existente = db.query(AliasClienteModel).filter(
        AliasClienteModel.alias_limpio == alias_limpio
    ).first()
    if not existente:
        nuevo_alias = AliasClienteModel(
            codigo_cliente=codigo_cliente,
            alias_bancario=alias_bancario,
            alias_limpio=alias_limpio,
            origen="MANUAL"
        )
        db.add(nuevo_alias)
        db.commit()
        return {"status": "success", "message": "Alias guardado correctamente."}

    return {"status": "info", "message": "El alias ya existia en la base de datos."}
