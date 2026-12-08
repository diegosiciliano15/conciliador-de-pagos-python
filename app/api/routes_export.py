"""
Endpoint de exportacion: descarga el Excel de una conciliacion.
"""

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_auth
from app.services.exporter import exportar_excel, nombre_archivo
from app.services.repository import resolver_conciliacion

router = APIRouter(
    prefix="/api",
    tags=["export"],
    dependencies=[Depends(require_auth)],
)


@router.get("/exportar/excel")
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
    try:
        conciliacion_id, banco_nombre, fecha_proceso = resolver_conciliacion(
            db, conciliacion_id
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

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
