import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.backup import run_database_backup
from app.core.config import settings
from app.core.database import SessionLocal, init_db

logger = logging.getLogger(__name__)


async def _scheduled_backup_loop():
    interval_seconds = max(1, settings.BACKUP_INTERVAL_HOURS) * 3600
    while True:
        await asyncio.sleep(interval_seconds)
        db = SessionLocal()
        try:
            result = run_database_backup(db)
            logger.info("Respaldo programado ejecutado: %s", result["filename"])
        except Exception as exc:
            logger.error("Error en respaldo programado: %s", exc)
        finally:
            db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        from sqlalchemy import text

        db = SessionLocal()
        try:
            has_users = db.execute(text("SELECT 1 FROM users LIMIT 1")).first()
        finally:
            db.close()
        if not has_users:
            init_db()
    except Exception:
        try:
            init_db()
        except Exception as exc:
            logger.warning("No se pudo inicializar la BD en startup (¿PostgreSQL apagado?): %s", exc)

    backup_task = None
    if settings.ENABLE_SCHEDULED_BACKUPS:
        backup_task = asyncio.create_task(_scheduled_backup_loop())

    yield

    if backup_task:
        backup_task.cancel()


app = FastAPI(
    title=settings.PROJECT_NAME,
    version="0.1.0",
    description="API REST y motores hidrológicos para el análisis del escurrimiento superficial en terrenos agrícolas.",
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.BACKEND_CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix=settings.API_V1_STR)


@app.get("/health", tags=["Health"])
def health_check():
    return {"status": "ok", "service": settings.PROJECT_NAME}
