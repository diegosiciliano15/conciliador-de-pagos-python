"""
Endpoint de procesamiento: sube banco + ERP, concilia y persiste.
"""

import logging
import os
import tempfile

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_auth
from app.database.models import AliasClienteModel
from app.parsers.erp_parser import parse_erp_facturas
from app.parsers.registry import parse_banco
from app.services.conciliador import conciliar
from app.services.repository import guardar_conciliacion, registrar_clientes
from app.settings import MAX_UPLOAD_BYTES

logger = logging.getLogger("conciliador.api")

router = APIRouter(
    prefix="/api",
    tags=["procesar"],
    dependencies=[Depends(require_auth)],
)


@router.post("/procesar")
async def procesar_conciliacion(
    request: Request,
    file_banco: UploadFile = File(...),
    file_erp: UploadFile = File(...),
    banco_nombre: str = Form("Davivienda"),
    db: Session = Depends(get_db),
):
    """
    Procesa los dos archivos subidos y realiza la coincidencia automatica.
    La logica de matching vive en app/services/conciliador.py.
    """
    # Limite de tamano por archivo (DoS por archivos gigantes)
    data_banco = await file_banco.read()
    data_erp = await file_erp.read()
    if len(data_banco) > MAX_UPLOAD_BYTES or len(data_erp) > MAX_UPLOAD_BYTES:
        return JSONResponse(
            status_code=413,
            content={
                "status": "error",
                "message": (
                    f"Archivo demasiado grande (maximo "
                    f"{MAX_UPLOAD_BYTES // (1024 * 1024)} MB)."
                ),
            },
        )

    # 1. Guardar archivos temporalmente para su lectura
    with tempfile.NamedTemporaryFile(delete=False, suffix=".xls") as tmp_banco:
        tmp_banco.write(data_banco)
        path_banco = tmp_banco.name

    with tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx") as tmp_erp:
        tmp_erp.write(data_erp)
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
        # Los codigos que comparten razon social se manejan como un GRUPO
        # (varios establecimientos del mismo titular).
        resultados, grupos = conciliar(movimientos, facturas, alias_map)

        total_codigos = sum(len(g["codigos"]) for g in grupos.values())
        logger.info(
            "Total de grupos (razon social): %d | codigos: %d",
            len(grupos), total_codigos,
        )

        # 5. Registrar/Actualizar Clientes en SQLite
        registrar_clientes(db, grupos)

        for r in resultados:
            r["banco"] = banco_nombre

        # 6. Persistir el resultado de la conciliacion en SQLite.
        #    Se guarda SIEMPRE una corrida nueva (historial completo).
        try:
            guardar_conciliacion(db, banco_nombre, path_banco, path_erp, resultados)
        except Exception as e:
            # No fallar el endpoint por un error de persistencia;
            # el matching ya esta calculado y se devuelve igual.
            logger.warning("No se pudo guardar la conciliacion: %s", e)

        return {"status": "success", "total_movimientos": len(resultados), "data": resultados}

    finally:
        os.remove(path_banco)
        os.remove(path_erp)
