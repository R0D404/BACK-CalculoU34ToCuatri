import logging
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, declarative_base, sessionmaker

from app.core.config import settings

logger = logging.getLogger(__name__)

engine = create_engine(settings.DATABASE_URL, pool_pre_ping=True)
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
    """Inicializa extensión PostGIS, tablas y usuario administrador semilla."""
    # Importar modelos para registrarlos en Base.metadata
    import app.models  # noqa: F401
    from app.core.security import RoleEnum, get_password_hash
    from app.models.user import User

    with engine.begin() as conn:
        if engine.dialect.name == "postgresql":
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))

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
