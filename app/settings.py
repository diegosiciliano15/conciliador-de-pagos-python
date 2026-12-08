"""
Configuracion por variables de entorno.

Todos los valores tienen defaults locales para que la app funcione en
desarrollo sin definir nada. En la nube se sobrescriben via env vars
(ver .env.example en la raiz del repositorio).
"""

import os
from pathlib import Path

# Base de datos. SQLite por defecto (archivo relativo al CWD).
# En la nube: postgresql://user:pass@host/db (fase futura)
DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./conciliador.db")

# Origenes permitidos para CORS (separados por coma).
# Default: solo la interfaz local. En la nube: el dominio publico.
CORS_ORIGINS = [
    o.strip()
    for o in os.environ.get("CORS_ORIGINS", "http://localhost:8000").split(",")
    if o.strip()
]

# Credenciales del login (un solo usuario).
APP_USER = os.environ.get("APP_USER", "admin")
APP_PASSWORD = os.environ.get("APP_PASSWORD", "admin")

# Secreto para firmar la cookie de sesion. DEBE cambiarse en la nube.
SESSION_SECRET = os.environ.get("SESSION_SECRET", "dev-secret-cambiar-en-produccion")

# Tamano maximo de archivo subido (bytes). Default 50 MB.
MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_BYTES", str(50 * 1024 * 1024)))

# Directorio del proyecto (para referencias relativas estables)
BASE_DIR = Path(__file__).resolve().parent.parent
