"""
Aplicacion FastAPI: ensambla middleware, routers y sirve la UI.

La logica de negocio vive en:
  app/api/*       endpoints (routers)
  app/services/*  conciliacion, matching, export, persistencia
  app/parsers/*   lectura de archivos bancarios y ERP
  app/settings.py configuracion por variables de entorno
"""

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.middleware.sessions import SessionMiddleware

from app.api.routes_alias import router as alias_router
from app.api.routes_auth import router as auth_router
from app.api.routes_export import router as export_router
from app.api.routes_procesar import router as procesar_router
from app.database.models import init_db
from app.settings import CORS_ORIGINS, SESSION_SECRET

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

# Origenes permitidos para CORS (variable de entorno CORS_ORIGINS)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Sesion de login: cookie firmada con SESSION_SECRET
app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    same_site="lax",
    https_only=False,
)

# Routers de la API (todos protegidos con require_auth)
app.include_router(auth_router)
app.include_router(procesar_router)
app.include_router(alias_router)
app.include_router(export_router)

# Ruta absoluta al template: funciona con cualquier CWD
_INDEX_HTML = Path(__file__).resolve().parent / "templates" / "index.html"


@app.get("/", response_class=HTMLResponse)
def read_item(request: Request):
    """Sirve la UI principal; sin sesion redirige al login."""
    if not request.session.get("user"):
        return RedirectResponse("/login", status_code=303)
    return _INDEX_HTML.read_text(encoding="utf-8")
