"""
Endpoint de alias: guarda alias bancarios aprendidos manualmente.
"""

from fastapi import APIRouter, Depends, Form
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_auth
from app.database.models import AliasClienteModel, ClienteModel
from app.services.normalizer import clean_text

router = APIRouter(
    prefix="/api",
    tags=["alias"],
    dependencies=[Depends(require_auth)],
)


@router.post("/alias")
def guardar_alias(
    codigo_cliente: str = Form(default=""),
    alias_bancario: str = Form(default=""),
    db: Session = Depends(get_db),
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
