"""
Persistencia de conciliaciones, clientes y resolucion de ids.

Toda la logica de escritura/lectura a SQLite vive aqui (antes estaba
mezclada en main.py), de modo que los endpoints solo orquestan.
"""

import hashlib
import json
import logging
import os
from typing import Dict, List, Optional, Tuple

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.database.models import (
    ClienteModel,
    ConciliacionModel,
    DetalleFacturaModel,
    PagoConciliadoModel,
)

logger = logging.getLogger("conciliador.repository")


def hash_transaccion(fecha: str, referencia: str, monto: float) -> str:
    """Hash estable de una transaccion para referencia/dedup."""
    raw = f"{fecha}|{referencia}|{monto:.2f}"
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


def guardar_conciliacion(
    db: Session,
    banco_nombre: str,
    path_banco: str,
    path_erp: str,
    resultados: List[Dict],
) -> None:
    """
    Persiste los resultados de una corrida de conciliacion.

    Crea una fila en conciliaciones (cabecera + totales), un pago por
    movimiento bancario, y una fila en detalle_facturas por cada factura
    sugerida. El historial se acumula: cada procesamiento crea una
    conciliacion nueva.
    """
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
            has_transaccion=hash_transaccion(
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


def registrar_clientes(db: Session, grupos: Dict[str, Dict]) -> None:
    """
    Registra/actualiza clientes en SQLite (una fila POR CODIGO, como
    hasta ahora: la tabla clientes es por codigo de establecimiento).
    """
    codigos = [cod for g in grupos.values() for cod in g["codigos"]]
    if not codigos:
        return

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


def resolver_conciliacion(
    db: Session, conciliacion_id: Optional[int] = None
) -> Tuple[int, str, str]:
    """
    Resuelve que conciliacion exportar.

    - Si conciliacion_id es None, usa la mas reciente.
    - Devuelve (id, banco_nombre, fecha_proceso_str).
    - Lanza ValueError si no existe (el caller lo traduce a 404).
    """
    if conciliacion_id is None:
        row = db.execute(text(
            "SELECT id, banco_nombre, fecha_proceso FROM conciliaciones "
            "ORDER BY id DESC LIMIT 1"
        )).first()
        if row is None:
            raise ValueError("No hay conciliaciones registradas.")
        return row[0], row[1], str(row[2])

    row = db.execute(text(
        "SELECT banco_nombre, fecha_proceso FROM conciliaciones WHERE id = :cid"
    ), {"cid": conciliacion_id}).first()
    if row is None:
        raise ValueError(f"Conciliacion {conciliacion_id} no encontrada.")
    return conciliacion_id, row[0], str(row[1])
