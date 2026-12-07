import logging
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, declarative_base, sessionmaker

from app.core.config import settings

logger = logging.getLogger(__name__)

_is_sqlite = settings.DATABASE_URL.startswith("sqlite")
_connect_args = {"check_same_thread": False} if _is_sqlite else {}
engine = create_engine(settings.DATABASE_URL, pool_pre_ping=True, connect_args=_connect_args)

if _is_sqlite:
    @event.listens_for(engine, "connect")
    def _load_spatialite(dbapi_conn, _connection_record):
        dbapi_conn.enable_load_extension(True)
        dbapi_conn.load_extension("mod_spatialite")

    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def _rewrite_postgis_for_spatialite(_conn, _cursor, statement, parameters, _context, _executemany):
        for pg_fn, sp_fn in (
            ("ST_GeomFromGeoJSON(", "GeomFromGeoJSON("),
            ("ST_SetSRID(", "SetSRID("),
            ("ST_MakePoint(", "MakePoint("),
        ):
            if pg_fn in statement:
                statement = statement.replace(pg_fn, sp_fn)
        return statement, parameters

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def get_db():
    """Dependencia de sesión SQLAlchemy + PostGIS."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Inicializa extensión PostGIS (o SpatiaLite en SQLite), tablas y usuario administrador semilla."""
    import app.models  # noqa: F401
    from app.core.security import RoleEnum, get_password_hash
    from app.models.user import User

    with engine.begin() as conn:
        if engine.dialect.name == "postgresql":
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
        elif engine.dialect.name == "sqlite":
            has_meta = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name='spatial_ref_sys'")
            ).fetchone()
            if not has_meta:
                conn.execute(text("SELECT InitSpatialMetaData(1)"))

    Base.metadata.create_all(bind=engine)

    db: Session = SessionLocal()
    try:
        admin = db.query(User).filter(User.email == settings.FIRST_SUPERUSER_EMAIL).first()
        if not admin:
            admin = User(
                email=settings.FIRST_SUPERUSER_EMAIL,
                full_name=settings.FIRST_SUPERUSER_NAME,
                hashed_password=get_password_hash(settings.FIRST_SUPERUSER_PASSWORD),
                role=RoleEnum.ADMIN,
                is_active=True,
            )
            db.add(admin)
            db.commit()
            logger.info("Usuario administrador semilla creado: %s", settings.FIRST_SUPERUSER_EMAIL)
    finally:
        db.close()
