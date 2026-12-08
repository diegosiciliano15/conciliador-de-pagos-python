FROM python:3.13-slim

WORKDIR /app

# Dependencias primero (capa cacheable entre builds)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Codigo de la aplicacion
COPY app ./app

# SQLite dentro del contenedor: montar un volumen en /data para que
# el historial sobreviva a reinicios. Alternativa: DATABASE_URL externo.
VOLUME ["/data"]
ENV DATABASE_URL=sqlite:////data/conciliador.db

# Credenciales y secretos: definirlos en runtime (APP_USER, APP_PASSWORD,
# SESSION_SECRET). Sin definir, aplican los defaults de desarrollo
# (admin/admin) - NO sirven para produccion.

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
