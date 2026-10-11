# Conciliador de Pagos Bancario

**Autor:** Diego Siciliano

MVP v1.0 — Herramienta para conciliar automáticamente los pagos y depósitos
recibidos en cuentas bancarias contra las facturas pendientes de un ERP.

## Características (v1.0)

- Carga de dos archivos Excel: estado de cuenta bancario y reporte de facturas del ERP.
- Coincidencia automática mediante 4 niveles: alias aprendidos, índice de
  palabras clave, fuzzy matching (RapidFuzz) y búsqueda por monto exacto
  (incluyendo combinaciones de hasta 3 facturas).
- Semáforo de resultados: verde (exacto), amarillo (requiere revisión),
  rojo (desconocido).
- Aprendizaje: al guardar un alias manualmente, el sistema lo recuerda para
  futuras conciliaciones.
- Interfaz web local con filtros por estado.

## Requisitos

- Python 3.10 o superior.
- Dependencias listadas en `requirements.txt`.

## Instalación y uso

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Abrir `http://127.0.0.1:8000` en el navegador, cargar ambos archivos Excel
y presionar "Iniciar Conciliación".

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
│   ├── main.py                  # API FastAPI y pipeline de matching
│   ├── config.py                # Umbrales y stopwords del motor
│   ├── parsers/
│   │   ├── bank_davivienda.py   # Parser del estado de cuenta bancario
│   │   └── erp_parser.py        # Parser del reporte de facturas ERP
│   ├── services/
│   │   ├── matching_engine.py   # Motor de coincidencia por montos
│   │   ├── normalizer.py        # Limpieza de texto (tildes, sufijos)
│   │   └── exporter.py          # (pendiente)
│   ├── database/
│   │   └── models.py            # Modelos SQLite (clientes, alias)
│   └── templates/
│       └── index.html           # Interfaz web (Alpine.js + Tailwind)
├── requirements.txt
└── README.md
```

## Estado del proyecto

MVP v1.0 — versión inicial en desarrollo. El motor de matching y la interfaz
están funcionales; las tablas de resultados y exportación se irán completando
en próximas versiones.
