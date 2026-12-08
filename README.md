# Conciliador de Pagos Bancario

**Autor:** Diego Siciliano

MVP v1.0 — Herramienta para conciliar automáticamente los pagos y depósitos
recibidos en cuentas bancarias contra las facturas pendientes de un ERP.

## Características

- **Multi-banco:** Davivienda, Agrícola, Promerica y BAC (despacho por nombre).
- Carga de dos archivos Excel: estado de cuenta bancario y reporte de facturas del ERP.
- Coincidencia automática mediante 4 niveles: alias aprendidos, índice de
  palabras clave, fuzzy matching (RapidFuzz) y búsqueda por monto exacto
  (incluyendo combinaciones de hasta 3 facturas).
- Semáforo de resultados: verde (exacto), amarillo (requiere revisión),
  rojo (desconocido).
- Aprendizaje: al guardar un alias manualmente, el sistema lo recuerda para
  futuras conciliaciones.
- **Persistencia:** historial de conciliaciones en base de datos.
- **Reporte Excel** con 9 columnas (incluye Concepto Banco), coloreado por estado.
- **Login por sesión** (un usuario, credenciales por variable de entorno).
- Interfaz web con filtros por estado y paginación.

## Instalación y uso (desarrollo local)

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload
# o en Windows: run.bat
```

Abrir `http://127.0.0.1:8000` e iniciar sesión (por defecto `admin` / `admin`),
cargar ambos archivos Excel y presionar "Iniciar Conciliación".

## Variables de entorno

Todos los valores tienen defaults locales; en el servidor se definen en el
entorno (ver `.env.example`):

| Variable | Default | Descripción |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./conciliador.db` | URL de la base de datos |
| `CORS_ORIGINS` | `http://localhost:8000` | Orígenes CORS (coma-separados) |
| `APP_USER` | `admin` | Usuario del login |
| `APP_PASSWORD` | `admin` | Contraseña del login (**cambiar en prod**) |
| `SESSION_SECRET` | valor de desarrollo | Secreto de la cookie de sesión (**cambiar en prod**) |
| `MAX_UPLOAD_BYTES` | 52428800 (50 MB) | Límite de tamaño por archivo |

## Tests

```bash
pip install -r requirements-dev.txt
pytest                  # suite completa (unit + integration + e2e)
pytest -m unit          # solo unitarios
pytest --cov=app        # con cobertura
```

Los tests E2E usan archivos bancarios/ERP reales de `assets/`; si no existen
se omiten automáticamente. La BD de tests es un SQLite temporal por test.

## Docker

```bash
docker build -t conciliador .
docker run -p 8000:8000 \
  -e APP_PASSWORD=SU_CLAVE \
  -e SESSION_SECRET=SU_SECRETO \
  -v conciliador-data:/data \
  conciliador
```

El volumen `/data` conserva el historial entre reinicios.

## Formato de archivos esperado

**Archivo bancario (.xls/.xlsx):** debe contener una fila con los encabezados
reales (`T.T`, `Fecha`, `Referencia`, `Abonado por`, `Abono`, etc.) debajo de
las filas institucionales. Solo se procesan los abonos (ingresos).

**Archivo ERP (.xlsx):** debe contener una fila de encabezados con
`Número de factura`, `Código de cliente`, `Razón social` y una columna de
saldo. Solo se consideran facturas con saldo pendiente mayor a cero.

## Cómo funciona el matching

1. **Alias** — coincidencia exacta con alias guardados previamente.
2. **Índice de palabras** — compara palabras significativas del depositante
   contra las razones sociales del ERP.
3. **Fuzzy matching** — tolera errores de ortografía y ruido bancario
   (ej. "PAGO FACTURA ...") con umbral de precisión alto.
4. **Monto exacto** — resuelve depósitos sin nombre si el monto coincide de
   forma única con una factura; también detecta combinaciones de 2 o 3
   facturas del mismo cliente.

## Estructura del proyecto

```
conciliador-pagos/
├── app/
│   ├── main.py                  # App FastAPI: middleware + montaje de routers
│   ├── settings.py              # Config por variables de entorno
│   ├── config.py                # Umbrales y stopwords del motor
│   ├── api/
│   │   ├── deps.py              # get_db, require_auth
│   │   ├── routes_auth.py       # /login, /logout
│   │   ├── routes_procesar.py   # POST /api/procesar
│   │   ├── routes_alias.py      # POST /api/alias
│   │   └── routes_export.py     # GET /api/exportar/excel
│   ├── parsers/
│   │   ├── base.py              # Helpers compartidos (columnas, montos, etc.)
│   │   ├── bank_davivienda.py   # + agricola, bac, promerica
│   │   ├── erp_parser.py        # Parser del reporte de facturas ERP
│   │   └── registry.py          # Despacho por nombre de banco
│   ├── services/
│   │   ├── conciliador.py       # Pipeline de matching (5 niveles)
│   │   ├── matching_engine.py   # Motor de coincidencia por montos
│   │   ├── normalizer.py        # Limpieza de texto (tildes, enye)
│   │   ├── repository.py        # Persistencia (conciliaciones, clientes)
│   │   └── exporter.py          # Reporte Excel (openpyxl)
│   ├── database/
│   │   └── models.py            # Modelos SQLAlchemy + engine
│   └── templates/
│       ├── index.html           # Interfaz web (Alpine.js + Tailwind)
│       └── login.html           # Pantalla de login
├── tests/                       # pytest: unit + integration + e2e (166 tests)
├── requirements.txt
├── requirements-dev.txt
├── Dockerfile
├── .env.example
└── README.md
```

## Estado del proyecto

MVP v1.0 — motor de matching, multi-banco, persistencia, reporte Excel,
autenticación por sesión y suite de tests (166 tests, cobertura ~97%)
funcionales. Pendiente a futuro: migración a Postgres/Alembic cuando se
requiera escalar la base de datos.
