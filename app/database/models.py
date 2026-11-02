from sqlalchemy import create_engine, Column, Integer, String, Float, DateTime, Text, ForeignKey
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import relationship , sessionmaker
import datetime

#Conexión a la base de datos SQLite local(se creara un archivo conciliador.db)
DATABASE_URL = "sqlite:///./conciliador.db"

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

class ClienteModel(Base):
    __tablename__ = "clientes"
    
    codigo_cliente = Column(String, primary_key=True, index=True)
    razon_social = Column(String, nullable=False)
    razon_social_limpia = Column(String, index=True)
    nombre_cliente = Column(String, nullable=True)
    nombre_cliente_limpio = Column(String, index=True, nullable=True)
    
    aliases = relationship("AliasClienteModel", back_populates="cliente")

class AliasClienteModel(Base):
    __tablename__ = "alias_clientes"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    codigo_cliente = Column(String, ForeignKey("clientes.codigo_cliente"), nullable=False)
    alias_bancario = Column(String, nullable=False)
    alias_limpio = Column(String, index=True, nullable=False)
    origen = Column(String, default="MANUAL") #'AUTO' o 'MANUAL'
    fecha_creacion = Column(DateTime, default=datetime.datetime.utcnow)
    
    cliente = relationship("ClienteModel", back_populates ="aliases")

class ConciliacionModel(Base):
    __tablename__ = "conciliaciones"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    fecha_proceso= Column(DateTime, default=datetime.datetime.utcnow)
    banco_nombre = Column(String, nullable=False)
    archivo_banco = Column(String)
    archivo_erp = Column(String)
    total_procesado = Column(Float, default=0.0)
    # Resumen de estados para consulta rapila sin contar pagos individualmente
    total_verde = Column(Integer, default=0)
    total_amarillo = Column(Integer, default=0)
    total_rojo = Column(Integer, default=0)
    
    pagos = relationship("PagoConciliadoModel", back_populates="conciliacion")

class PagoConciliadoModel(Base):
    __tablename__ = "pagos_conciliados"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    conciliacion_id = Column(Integer, ForeignKey("conciliaciones.id"))
    # nullable=True: los movimientos ROJO pueden no tener codigo asignado
    codigo_cliente = Column(String, nullable=True)
    fecha_transaccion = Column(String)
    referencia_banco = Column(String)
    depositante_banco = Column(String)
    monto_depositado = Column(Float, nullable=False)
    # Hash de referencia (fecha+referencia+monto); NO unico: el historial
    # guarda la misma transaccion en multiples corridas.
    has_transaccion = Column(String, index=True)
    # 'VERDE' | 'AMARILLO' | 'ROJO'
    estado = Column(String)
    # Como se encontro el match: ALIAS, INDEX_MATCH, FUZZY, MONTO_EXACTO_GLOBAL,
    # MONTO+PALABRA, NOMBRE_DEBIL, NUMERO_FACTURA, etc.
    metodo_match = Column(String)
    # Facturas sugeridas como JSON ligero (ademas de detalle_facturas)
    facturas_sugeridas_json = Column(Text)
    
    conciliacion = relationship("ConciliacionModel", back_populates="pagos")
    facturas_detalles = relationship("DetalleFacturaModel", back_populates="pago")
    
class DetalleFacturaModel(Base):
    __tablename__ = "detalle_facturas"
    
    id= Column(Integer, primary_key=True, autoincrement=True)
    pago_conciliado_id = Column(Integer, ForeignKey("pagos_conciliados.id"))
    numero_factura = Column(String, nullable=False)
    monto_aplicado = Column(Float, nullable=False)
    
    pago = relationship("PagoConciliadoModel", back_populates="facturas_detalles")
    
def init_db():
    """
    Inicializa la base de datos. Si las tablas de conciliacion existen con
    el schema viejo (sin metodo_match o con has_transaccion unique), se
    eliminan y recrean (estan vacias o su contenido es prescindible).
    Las tablas clientes y alias_clientes se preservan siempre.
    """
    from sqlalchemy import inspect, text

    inspector = inspect(engine)
    tablas = inspector.get_table_names()

    # Migracion: recrear tablas de conciliacion si tienen el schema viejo
    tablas_conciliacion = ["detalle_facturas", "pagos_conciliados", "conciliaciones"]
    necesita_migracion = False

    if "pagos_conciliados" in tablas:
        cols = {c["name"] for c in inspector.get_columns("pagos_conciliados")}
        if "metodo_match" not in cols:
            necesita_migracion = True

    if necesita_migracion:
        with engine.connect() as conn:
            # Orden inverso de dependencias (hijos primero)
            for tabla in tablas_conciliacion:
                conn.execute(text(f"DROP TABLE IF EXISTS {tabla}"))
            conn.commit()

    Base.metadata.create_all(bind=engine)