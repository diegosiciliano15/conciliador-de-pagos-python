"""
Dependencias compartidas de los routers: sesion de BD y auth.
"""

from fastapi import HTTPException, Request
from sqlalchemy.orm import Session

from app.database import models


def get_db():
    """Sesion de BD por request (se cierra al terminar)."""
    db = models.SessionLocal()
    try:
        yield db
    finally:
        db.close()


def require_auth(request: Request) -> str:
    """
    Protege endpoints /api/*: exige sesion de login activa.
    Devuelve el usuario autenticado o lanza 401 (JSON).
    """
    usuario = request.session.get("user")
    if not usuario:
        raise HTTPException(status_code=401, detail="No autenticado. Inicia sesion.")
    return usuario
