import logging
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, declarative_base, sessionmaker

from app.core.config import settings

logger = logging.getLogger(__name__)

_db_url = settings.DATABASE_URL
if _db_url.startswith("postgres://"):
    _db_url = _db_url.replace("postgres://", "postgresql+psycopg2://", 1)
elif _db_url.startswith("postgresql://"):
    _db_url = _db_url.replace("postgresql://", "postgresql+psycopg2://", 1)

engine = create_engine(_db_url, pool_pre_ping=True)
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
    """Inicializa extensión PostGIS, tablas, columnas nuevas y usuario administrador semilla."""
    import app.models  # noqa: F401
    from app.core.security import RoleEnum, get_password_hash
    from app.models.user import User

    with engine.begin() as conn:
        if engine.dialect.name == "postgresql":
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))

    Base.metadata.create_all(bind=engine)

    # Asegurar columnas agregadas si las tablas ya existían
    if engine.dialect.name == "postgresql":
        alter_statements = [
            "ALTER TABLE parcels ADD COLUMN IF NOT EXISTS provenance VARCHAR(30) DEFAULT 'measured'",
            "ALTER TABLE simulations ADD COLUMN IF NOT EXISTS executed_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL",
            "ALTER TABLE simulations ADD COLUMN IF NOT EXISTS method VARCHAR(50) DEFAULT 'SCS-CN'",
            "ALTER TABLE simulations ADD COLUMN IF NOT EXISTS runoff_coeff_c DOUBLE PRECISION",
            "ALTER TABLE simulations ADD COLUMN IF NOT EXISTS intensity_mm_h DOUBLE PRECISION",
            "ALTER TABLE simulations ADD COLUMN IF NOT EXISTS duration_h DOUBLE PRECISION",
        ]
        with engine.begin() as conn:
            for stmt in alter_statements:
                conn.execute(text(stmt))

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
