from sqlalchemy import create_engine, Column, Integer, String, Float, DateTime, Text, ForeignKey
from sqlalchemy.orm import DeclarativeBase, relationship, sessionmaker
import datetime

from app.settings import DATABASE_URL


class Base(DeclarativeBase):
    pass


# SQLite local por defecto (conciliador.db en el CWD). En la nube se
# sobrescribe con la variable de entorno DATABASE_URL.
_engine_kwargs = {}
if DATABASE_URL.startswith("sqlite"):
    _engine_kwargs["connect_args"] = {"check_same_thread": False}

engine = create_engine(DATABASE_URL, **_engine_kwargs)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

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
    Crea las tablas si no existen (create_all, no destructivo).

    NOTA: no hay migraciones (Alembic) todavia; los cambios de schema
    futuros deben manejarse aparte. Nunca se hacen DROP TABLE aqui:
    perderia el historial de conciliaciones y los alias guardados.
    """
    Base.metadata.create_all(bind=engine)