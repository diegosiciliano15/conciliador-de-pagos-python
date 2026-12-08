import hashlib
import json
import logging
import tempfile
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, UploadFile, File, Form, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from sqlalchemy.orm import Session
from sqlalchemy import text

from app.database.models import (
    init_db, SessionLocal,
    ClienteModel, AliasClienteModel,
    ConciliacionModel, PagoConciliadoModel, DetalleFacturaModel,
)
from app.parsers.registry import parse_banco
from app.parsers.erp_parser import parse_erp_facturas
from app.services.normalizer import clean_text
from app.services.conciliador import conciliar
from app.services.exporter import exportar_excel, nombre_archivo
from app.settings import CORS_ORIGINS

logger = logging.getLogger("conciliador")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(name)s %(levelname)s %(message)s",
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Conciliador Bancario", lifespan=lifespan)

# Ruta absoluta al template: funciona con cualquier CWD
_INDEX_HTML = Path(__file__).resolve().parent / "templates" / "index.html"

# Origenes permitidos para CORS (variable de entorno CORS_ORIGINS)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _hash_transaccion(fecha: str, referencia: str, monto: float) -> str:
    """Hash estable de una transaccion para referencia/dedup."""
    raw = f"{fecha}|{referencia}|{monto:.2f}"
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


def _guardar_conciliacion(
    db: Session,
    banco_nombre: str,
    path_banco: str,
    path_erp: str,
    resultados: list,
) -> None:
    """
    Persiste los resultados de una corrida de conciliacion en SQLite.

    Crea una fila en conciliaciones (cabecera + totales), un pago por
    movimiento bancario, y una fila en detalle_facturas por cada factura
    sugerida. El historial se acumula: cada procesamiento crea una
    conciliacion nueva.
    """
    # Totales por estado
    total_verde = sum(1 for r in resultados if r["estado"] == "VERDE")
    total_amarillo = sum(1 for r in resultados if r["estado"] == "AMARILLO")
    total_rojo = sum(1 for r in resultados if r["estado"] == "ROJO")
    total_monto = round(sum(r["monto"] for r in resultados), 2)

    conciliacion = ConciliacionModel(
        banco_nombre=banco_nombre,
        archivo_banco=os.path.basename(path_banco),
        archivo_erp=os.path.basename(path_erp),
        total_procesado=total_monto,
        total_verde=total_verde,
        total_amarillo=total_amarillo,
        total_rojo=total_rojo,
    )
    db.add(conciliacion)
    db.flush()  # obtener conciliacion.id

    for r in resultados:
        pago = PagoConciliadoModel(
            conciliacion_id=conciliacion.id,
            codigo_cliente=r.get("codigo_cliente") or None,
            fecha_transaccion=r.get("fecha", ""),
            referencia_banco=r.get("referencia", ""),
            depositante_banco=r.get("depositante_original", ""),
            monto_depositado=round(float(r["monto"]), 2),
            has_transaccion=_hash_transaccion(
                r.get("fecha", ""), r.get("referencia", ""), r["monto"]
            ),
            estado=r["estado"],
            metodo_match=r.get("metodo_match"),
            facturas_sugeridas_json=(
                json.dumps(r["facturas_sugeridas"], ensure_ascii=False)
                if r.get("facturas_sugeridas") else None
            ),
        )
        db.add(pago)
        db.flush()  # obtener pago.id

        for f in r.get("facturas_sugeridas", []):
            db.add(DetalleFacturaModel(
                pago_conciliado_id=pago.id,
                numero_factura=f.get("factura", ""),
                monto_aplicado=round(float(f.get("monto", 0.0)), 2),
            ))

    db.commit()


# Servir la interfaz web principal
@app.get("/", response_class=HTMLResponse)
async def read_item():
    return _INDEX_HTML.read_text(encoding="utf-8")


@app.post("/api/procesar")
async def procesar_conciliacion(
    file_banco: UploadFile = File(...),
    file_erp: UploadFile = File(...),
    banco_nombre: str = Form("Davivienda"),
    db: Session = Depends(get_db)
):
    """
    Procesa los dos archivos subidos y realiza la coincidencia automatica.
    La logica de matching vive en app/services/conciliador.py (compartida
    con el script de evaluacion evaluar_matching.py).
    """
    # 1. Guardar archivos temporalmente para su lectura
    with tempfile.NamedTemporaryFile(delete=False, suffix=".xls") as tmp_banco:
        tmp_banco.write(await file_banco.read())
        path_banco = tmp_banco.name

    with tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx") as tmp_erp:
        tmp_erp.write(await file_erp.read())
        path_erp = tmp_erp.name

    try:
        # 2. Extraer datos con los parsers (despacho por banco_nombre:
        # Davivienda, Agricola, ... ver app/parsers/registry.py)
        try:
            movimientos = parse_banco(banco_nombre, path_banco)
        except ValueError as e:
            return JSONResponse(status_code=400, content={"status": "error", "message": str(e)})
        except Exception as e:
            return JSONResponse(
                status_code=400,
                content={"status": "error", "message": f"Error leyendo el archivo del banco: {e}"},
            )
        try:
            facturas = parse_erp_facturas(path_erp)
        except ValueError as e:
            return JSONResponse(status_code=400, content={"status": "error", "message": str(e)})
        except Exception as e:
            return JSONResponse(
                status_code=400,
                content={"status": "error", "message": f"Error leyendo el archivo ERP: {e}"},
            )

        # 3. Cargar mapa de Alias desde SQLite
        alias_db = db.query(AliasClienteModel).all()
        alias_map = {a.alias_limpio: a.codigo_cliente for a in alias_db}

        logger.info("Total de facturas leidas del ERP: %d", len(facturas))

        # 4. Matching (nombre fuerte -> monto -> cruce monto/débil -> débil).
        # Los códigos que comparten razón social se manejan como un GRUPO
        # (varios establecimientos del mismo titular).
        resultados, grupos = conciliar(movimientos, facturas, alias_map)

        total_codigos = sum(len(g["codigos"]) for g in grupos.values())
        logger.info(
            "Total de grupos (razon social): %d | codigos: %d",
            len(grupos), total_codigos,
        )

        # 5. Registrar/Actualizar Clientes en SQLite (una fila POR CODIGO,
        # como hasta ahora: la tabla clientes es por codigo de establecimiento)
        existing_codes = set()
        codigos = [cod for g in grupos.values() for cod in g["codigos"]]
        if codigos:
            rows = db.query(ClienteModel.codigo_cliente) \
                .filter(ClienteModel.codigo_cliente.in_(codigos)).all()
            existing_codes = {r[0] for r in rows}

        nuevos_clientes = []
        for g in grupos.values():
            for cod in g["codigos"]:
                if cod not in existing_codes:
                    nuevos_clientes.append(ClienteModel(
                        codigo_cliente=cod,
                        razon_social=g["razon_social"],
                        razon_social_limpia=g["razon_social_limpia"],
                    ))
        if nuevos_clientes:
            db.bulk_save_objects(nuevos_clientes)
            db.commit()

        for r in resultados:
            r["banco"] = banco_nombre

        # 6. Persistir el resultado de la conciliacion en SQLite.
        #    Se guarda SIEMPRE una corrida nueva (historial completo):
        #    - ConciliacionModel: cabecera con totales por estado
        #    - PagoConciliadoModel: un registro por movimiento bancario
        #    - DetalleFacturaModel: una fila por factura sugerida
        try:
            _guardar_conciliacion(db, banco_nombre, path_banco, path_erp, resultados)
        except Exception as e:
            # No fallar el endpoint por un error de persistencia;
            # el matching ya esta calculado y se devuelve igual.
            logger.warning("No se pudo guardar la conciliacion: %s", e)

        return {"status": "success", "total_movimientos": len(resultados), "data": resultados}

    finally:
        os.remove(path_banco)
        os.remove(path_erp)


@app.post("/api/alias")
def guardar_alias(
    codigo_cliente: str = Form(default=""),
    alias_bancario: str = Form(default=""),
    db: Session = Depends(get_db)
):
    """
    Guarda o actualiza un alias asignado manualmente para aprendizaje futuro.

    - Valida que el codigo exista en la tabla clientes (se carga en cada
      procesamiento del ERP) para evitar alias con codigos inexistentes.
    - Si el alias ya existe con OTRO codigo, lo actualiza (permite corregir
      una confirmacion erronea desde la interfaz).
    - Si el alias ya existe con el MISMO codigo, responde status "info".
    """
    codigo_cliente = codigo_cliente.strip()
    alias_limpio = clean_text(alias_bancario)

    if not codigo_cliente or not alias_limpio:
        return {"status": "error", "message": "El codigo de cliente o el alias estan vacios."}

    existe_cliente = db.query(ClienteModel.codigo_cliente).filter(
        ClienteModel.codigo_cliente == codigo_cliente
    ).first()
    if not existe_cliente:
        return {
            "status": "error",
            "message": (
                f"El codigo '{codigo_cliente}' no existe en el ERP. "
                "Procesa los archivos primero o verifica el codigo."
            ),
        }

    existente = db.query(AliasClienteModel).filter(
        AliasClienteModel.alias_limpio == alias_limpio
    ).first()

    if not existente:
        db.add(AliasClienteModel(
            codigo_cliente=codigo_cliente,
            alias_bancario=alias_bancario,
            alias_limpio=alias_limpio,
            origen="MANUAL"
        ))
        db.commit()
        return {"status": "success", "message": "Alias guardado correctamente."}

    if existente.codigo_cliente == codigo_cliente:
        return {"status": "info", "message": "El alias ya existia con ese codigo de cliente."}

    codigo_anterior = existente.codigo_cliente
    existente.codigo_cliente = codigo_cliente
    existente.alias_bancario = alias_bancario
    db.commit()
    return {
        "status": "success",
        "message": f"Alias actualizado: {codigo_anterior} -> {codigo_cliente}.",
    }


@app.get("/api/exportar/excel")
def exportar_excel_endpoint(
    conciliacion_id: int = None,
    db: Session = Depends(get_db),
):
    """
    Descarga un .xlsx con los pagos de una conciliacion.

    - conciliacion_id opcional: si no se pasa, usa la mas reciente.
    - Incluye todos los estados (VERDE/AMARILLO/ROJO) con sus facturas.
    - Devuelve el archivo como descarga (attachment).
    """
    # Resolver conciliacion (ultima si no se especifica)
    if conciliacion_id is None:
        row = db.execute(text(
            "SELECT id, banco_nombre, fecha_proceso FROM conciliaciones "
            "ORDER BY id DESC LIMIT 1"
        )).first()
        if row is None:
            raise HTTPException(status_code=404, detail="No hay conciliaciones registradas.")
        conciliacion_id, banco_nombre, fecha_proceso = row[0], row[1], str(row[2])
    else:
        row = db.execute(text(
            "SELECT banco_nombre, fecha_proceso FROM conciliaciones WHERE id = :cid"
        ), {"cid": conciliacion_id}).first()
        if row is None:
            raise HTTPException(status_code=404, detail=f"Conciliacion {conciliacion_id} no encontrada.")
        banco_nombre, fecha_proceso = row[0], str(row[1])

    # Generar Excel
    try:
        contenido = exportar_excel(db, conciliacion_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    nombre = nombre_archivo({
        "banco_nombre": banco_nombre,
        "fecha_proceso": fecha_proceso,
    })

    return StreamingResponse(
        iter([contenido]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{nombre}"'},
    )
