"""
Login/logout: un solo usuario configurado por APP_USER / APP_PASSWORD
(variables de entorno, ver app/settings.py). La sesion vive en una
cookie firmada (SessionMiddleware en main.py).
"""

from pathlib import Path

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.settings import APP_PASSWORD, APP_USER

router = APIRouter(tags=["auth"])

_LOGIN_HTML = Path(__file__).resolve().parents[1] / "templates" / "login.html"


@router.get("/login", response_class=HTMLResponse)
def pagina_login(request: Request, error: str = ""):
    """Pantalla de login (o redirect a / si ya hay sesion)."""
    if request.session.get("user"):
        return RedirectResponse("/", status_code=303)
    html = _LOGIN_HTML.read_text(encoding="utf-8")
    if error:
        html = html.replace(
            "<!--ERROR-->",
            '<p class="mb-4 rounded-lg bg-red-50 border border-red-200 '
            'text-red-700 text-sm px-4 py-3">Usuario o contrasena '
            'incorrectos.</p>',
        )
    else:
        html = html.replace("<!--ERROR-->", "")
    return html


@router.post("/login")
def login(request: Request, username: str = Form(...), password: str = Form(...)):
    """Valida credenciales y crea la sesion (cookie firmada)."""
    if username == APP_USER and password == APP_PASSWORD:
        request.session["user"] = username
        return RedirectResponse("/", status_code=303)
    return RedirectResponse("/login?error=1", status_code=303)


@router.post("/logout")
def logout(request: Request):
    """Destruye la sesion y vuelve al login."""
    request.session.clear()
    return RedirectResponse("/login", status_code=303)
