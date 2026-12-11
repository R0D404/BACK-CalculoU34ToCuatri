import json
import logging
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import settings

logger = logging.getLogger(__name__)


def _ensure_backup_dir() -> Path:
    backup_path = Path(settings.BACKUP_DIR)
    try:
        backup_path.mkdir(parents=True, exist_ok=True)
        return backup_path
    except OSError:
        fallback = Path("/tmp/backups")
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


def run_database_backup(db: Session) -> dict:
    """
    Ejecuta un respaldo de la base de datos (RF-11).
    Intenta usar pg_dump si PostgreSQL está configurado y disponible en el sistema;
    de lo contrario genera un respaldo lógico en JSON con las tablas principales.
    """
    backup_dir = _ensure_backup_dir()
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

    parsed = urlparse(settings.DATABASE_URL)
    if parsed.scheme.startswith("postgresql") and shutil.which("pg_dump"):
        filename = f"backup_postgis_{timestamp}.sql"
        filepath = backup_dir / filename
        pg_url = settings.DATABASE_URL.replace("postgresql+psycopg2://", "postgresql://")
        try:
            subprocess.run(
                ["pg_dump", pg_url, "-f", str(filepath)],
                check=True,
                capture_output=True,
                text=True,
                timeout=120,
            )
            return {
                "filename": filename,
                "method": "pg_dump",
                "size_bytes": filepath.stat().st_size,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
        except (subprocess.SubprocessError, OSError) as exc:
            logger.warning("pg_dump falló (%s); usando respaldo lógico JSON.", exc)

    # Respaldo lógico portable en JSON
    from app.models.parcel import Parcel, ParcelHistory, SoilCrop
    from app.models.rainfall import RainfallEvent, WeatherStation
    from app.models.user import User

    filename = f"backup_logical_{timestamp}.json"
    filepath = backup_dir / filename

    users = [
        {
            "id": u.id,
            "email": u.email,
            "full_name": u.full_name,
            "role": u.role.value if hasattr(u.role, "value") else str(u.role),
            "is_active": u.is_active,
            "created_at": u.created_at.isoformat() if u.created_at else None,
        }
        for u in db.query(User).all()
    ]

    parcels_rows = db.query(
        Parcel.id,
        Parcel.name,
        Parcel.description,
        Parcel.owner_id,
        Parcel.area_ha,
        func.ST_AsGeoJSON(Parcel.geom).label("geojson"),
        Parcel.created_at,
    ).all()

    parcels = [
        {
            "id": p.id,
            "name": p.name,
            "description": p.description,
            "owner_id": p.owner_id,
            "area_ha": p.area_ha,
            "geometry": json.loads(p.geojson) if p.geojson else None,
            "created_at": p.created_at.isoformat() if p.created_at else None,
        }
        for p in parcels_rows
    ]

    soil_crops = [
        {
            "id": s.id,
            "parcel_id": s.parcel_id,
            "soil_texture": s.soil_texture,
            "infiltration_rate_mm_h": s.infiltration_rate_mm_h,
            "crop_type": s.crop_type,
            "agricultural_practice": s.agricultural_practice,
            "curve_number": s.curve_number,
            "runoff_coeff_c": s.runoff_coeff_c,
        }
        for s in db.query(SoilCrop).all()
    ]

    history = [
        {
            "id": h.id,
            "parcel_id": h.parcel_id,
            "changed_by_id": h.changed_by_id,
            "change_summary": h.change_summary,
            "created_at": h.created_at.isoformat() if h.created_at else None,
        }
        for h in db.query(ParcelHistory).all()
    ]

    stations = [
        {
            "id": st.id,
            "name": st.name,
            "code": st.code,
        }
        for st in db.query(WeatherStation).all()
    ]

    events = [
        {
            "id": ev.id,
            "station_id": ev.station_id,
            "recorded_at": ev.recorded_at.isoformat() if ev.recorded_at else None,
            "precipitation_mm": ev.precipitation_mm,
            "intensity_mm_h": ev.intensity_mm_h,
            "duration_min": ev.duration_min,
            "scenario_tag": ev.scenario_tag,
        }
        for ev in db.query(RainfallEvent).all()
    ]

    payload = {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "users": users,
        "parcels": parcels,
        "soil_crops": soil_crops,
        "parcel_history": history,
        "weather_stations": stations,
        "rainfall_events": events,
    }

    filepath.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "filename": filename,
        "method": "logical_json",
        "size_bytes": filepath.stat().st_size,
        "created_at": payload["exported_at"],
    }


def list_backups() -> list[dict]:
    """Lista los archivos de respaldo ordenados del más reciente al más antiguo."""
    backup_dir = _ensure_backup_dir()
    files = []
    for path in sorted(backup_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if path.is_file() and path.suffix in {".sql", ".json"}:
            stat = path.stat()
            files.append(
                {
                    "filename": path.name,
                    "size_bytes": stat.st_size,
                    "created_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                }
            )
    return files


def get_backup_file_path(filename: str) -> Path:
    """Devuelve la ruta segura de un archivo de respaldo existente."""
    if "/" in filename or "\\" in filename or ".." in filename:
        raise ValueError("Nombre de archivo inválido.")
    backup_dir = _ensure_backup_dir().resolve()
    target = (backup_dir / filename).resolve()
    if not str(target).startswith(str(backup_dir)) or not target.is_file():
        raise FileNotFoundError("Respaldo no encontrado.")
    return target
