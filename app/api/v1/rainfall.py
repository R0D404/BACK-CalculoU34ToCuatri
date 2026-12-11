import io
from datetime import datetime
from typing import Optional

import pandas as pd
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import ALL_ROLES, RoleEnum, require_roles
from app.models.parcel import Parcel
from app.models.rainfall import RainfallEvent, WeatherStation
from app.schemas.rainfall import (
    BulkImportError,
    BulkImportResult,
    RainfallEventCreate,
    RainfallEventOut,
    RainfallEventUpdate,
    StationCreate,
    StationOut,
    StationUpdate,
)

router = APIRouter()


def _station_to_out(db: Session, station: WeatherStation) -> StationOut:
    lon = None
    lat = None
    if station.location is not None:
        coords = db.query(
            func.ST_X(station.location).label("lon"),
            func.ST_Y(station.location).label("lat"),
        ).first()
        if coords:
            lon = coords.lon
            lat = coords.lat
    return StationOut(
        id=station.id,
        name=station.name,
        code=station.code,
        municipality=station.municipality,
        state=station.state,
        altitude_m=station.altitude_m,
        is_active=station.is_active,
        operator=station.operator,
        description=station.description,
        longitude=lon,
        latitude=lat,
        created_at=station.created_at,
    )


def _event_to_out(event: RainfallEvent) -> RainfallEventOut:
    return RainfallEventOut(
        id=event.id,
        station_id=event.station_id,
        station_name=event.station.name if event.station else None,
        parcel_id=event.parcel_id,
        parcel_name=event.parcel.name if event.parcel else None,
        recorded_at=event.recorded_at,
        ended_at=event.ended_at,
        precipitation_mm=event.precipitation_mm,
        intensity_mm_h=event.intensity_mm_h,
        duration_min=event.duration_min,
        scenario_tag=event.scenario_tag,
        notes=event.notes,
        created_at=event.created_at,
    )


@router.post(
    "/stations",
    response_model=StationOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_roles(RoleEnum.ADMIN, RoleEnum.TECHNICIAN))],
    summary="Registrar estación meteorológica",
)
def create_station(station_in: StationCreate, db: Session = Depends(get_db)):
    """RF-04: Gestión de estaciones meteorológicas con coordenada espacial PostGIS."""
    existing = db.query(WeatherStation).filter(WeatherStation.code == station_in.code).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Ya existe una estación con el código '{station_in.code}'",
        )

    geom = None
    if station_in.longitude is not None and station_in.latitude is not None:
        geom = func.ST_SetSRID(func.ST_MakePoint(station_in.longitude, station_in.latitude), 4326)

    station = WeatherStation(
        name=station_in.name,
        code=station_in.code,
        municipality=station_in.municipality,
        state=station_in.state,
        altitude_m=station_in.altitude_m,
        operator=station_in.operator,
        description=station_in.description,
        is_active=True,
        location=geom,
    )
    db.add(station)
    db.commit()
    db.refresh(station)
    return _station_to_out(db, station)


@router.get(
    "/stations",
    response_model=list[StationOut],
    dependencies=[Depends(require_roles(*ALL_ROLES))],
    summary="Listar estaciones meteorológicas",
)
def list_stations(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    stations = db.query(WeatherStation).order_by(WeatherStation.id.asc()).offset(skip).limit(limit).all()
    return [_station_to_out(db, st) for st in stations]


@router.get(
    "/stations/{station_id}",
    response_model=StationOut,
    dependencies=[Depends(require_roles(*ALL_ROLES))],
    summary="Obtener estación meteorológica",
)
def get_station(station_id: int, db: Session = Depends(get_db)):
    station = db.query(WeatherStation).filter(WeatherStation.id == station_id).first()
    if not station:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Estación no encontrada")
    return _station_to_out(db, station)


@router.put(
    "/stations/{station_id}",
    response_model=StationOut,
    dependencies=[Depends(require_roles(RoleEnum.ADMIN, RoleEnum.TECHNICIAN))],
    summary="Actualizar estación meteorológica",
)
def update_station(station_id: int, station_in: StationUpdate, db: Session = Depends(get_db)):
    station = db.query(WeatherStation).filter(WeatherStation.id == station_id).first()
    if not station:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Estación no encontrada")

    if station_in.name is not None:
        station.name = station_in.name
    if station_in.code is not None:
        station.code = station_in.code
    if station_in.municipality is not None:
        station.municipality = station_in.municipality
    if station_in.state is not None:
        station.state = station_in.state
    if station_in.altitude_m is not None:
        station.altitude_m = station_in.altitude_m
    if station_in.operator is not None:
        station.operator = station_in.operator
    if station_in.description is not None:
        station.description = station_in.description
    if station_in.is_active is not None:
        station.is_active = station_in.is_active
    if station_in.longitude is not None and station_in.latitude is not None:
        station.location = func.ST_SetSRID(func.ST_MakePoint(station_in.longitude, station_in.latitude), 4326)

    db.commit()
    db.refresh(station)
    return _station_to_out(db, station)


@router.patch(
    "/stations/{station_id}/deactivate",
    response_model=StationOut,
    dependencies=[Depends(require_roles(RoleEnum.ADMIN, RoleEnum.TECHNICIAN))],
    summary="Desactivar estación meteorológica",
)
def deactivate_station(station_id: int, db: Session = Depends(get_db)):
    station = db.query(WeatherStation).filter(WeatherStation.id == station_id).first()
    if not station:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Estación no encontrada")
    station.is_active = False
    db.commit()
    db.refresh(station)
    return _station_to_out(db, station)


@router.delete(
    "/stations/{station_id}",
    dependencies=[Depends(require_roles(RoleEnum.ADMIN, RoleEnum.TECHNICIAN))],
    summary="Eliminar estación meteorológica",
)
def delete_station(station_id: int, db: Session = Depends(get_db)):
    station = db.query(WeatherStation).filter(WeatherStation.id == station_id).first()
    if not station:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Estación no encontrada")
    db.delete(station)
    db.commit()
    return {"message": f"Estación {station_id} eliminada correctamente"}


@router.post(
    "/events",
    response_model=RainfallEventOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_roles(RoleEnum.ADMIN, RoleEnum.TECHNICIAN))],
    summary="Registrar evento de lluvia manual",
)
def create_rainfall_event(event_in: RainfallEventCreate, db: Session = Depends(get_db)):
    """RF-04: Captura manual de eventos de lluvia (mm, mm/h, duración)."""
    station = db.query(WeatherStation).filter(WeatherStation.id == event_in.station_id).first()
    if not station:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Estación meteorológica no encontrada")

    if event_in.parcel_id is not None:
        parcel = db.query(Parcel).filter(Parcel.id == event_in.parcel_id).first()
        if not parcel:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Parcela no encontrada")

    duration_min = event_in.duration_min
    if duration_min is None and event_in.ended_at is not None:
        duration_min = max(0.0, (event_in.ended_at - event_in.recorded_at).total_seconds() / 60.0)

    event = RainfallEvent(
        station_id=event_in.station_id,
        parcel_id=event_in.parcel_id,
        recorded_at=event_in.recorded_at,
        ended_at=event_in.ended_at,
        precipitation_mm=event_in.precipitation_mm,
        intensity_mm_h=event_in.intensity_mm_h,
        duration_min=duration_min,
        scenario_tag=event_in.scenario_tag,
        notes=event_in.notes,
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    return _event_to_out(event)


@router.get(
    "/events",
    response_model=list[RainfallEventOut],
    dependencies=[Depends(require_roles(*ALL_ROLES))],
    summary="Listar y filtrar eventos de lluvia",
)
def list_rainfall_events(
    station_id: Optional[int] = Query(None),
    parcel_id: Optional[int] = Query(None),
    scenario_tag: Optional[str] = Query(None),
    start_date: Optional[datetime] = Query(None),
    end_date: Optional[datetime] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=1000),
    db: Session = Depends(get_db),
):
    query = db.query(RainfallEvent)
    if station_id is not None:
        query = query.filter(RainfallEvent.station_id == station_id)
    if parcel_id is not None:
        query = query.filter(RainfallEvent.parcel_id == parcel_id)
    if scenario_tag is not None:
        query = query.filter(RainfallEvent.scenario_tag == scenario_tag)
    if start_date is not None:
        query = query.filter(RainfallEvent.recorded_at >= start_date)
    if end_date is not None:
        query = query.filter(RainfallEvent.recorded_at <= end_date)

    events = (
        query.order_by(RainfallEvent.recorded_at.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    return [_event_to_out(ev) for ev in events]


@router.get(
    "/events/template",
    dependencies=[Depends(require_roles(*ALL_ROLES))],
    summary="Descargar plantilla CSV para carga masiva de lluvias",
)
def download_rainfall_template():
    sample = (
        "station_code,recorded_at,precipitation_mm,intensity_mm_h,duration_min,scenario_tag\n"
        "EST-001,2026-06-15T14:30:00Z,45.2,22.6,120,media\n"
        "EST-001,2026-06-20T18:00:00Z,82.0,41.0,120,alta\n"
    )
    return StreamingResponse(
        io.BytesIO(sample.encode("utf-8")),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=plantilla_lluvias.csv"},
    )


@router.post(
    "/events/bulk-import",
    response_model=BulkImportResult,
    dependencies=[Depends(require_roles(RoleEnum.ADMIN, RoleEnum.TECHNICIAN))],
    summary="Carga masiva de precipitaciones (CSV/Excel)",
)
async def bulk_import_rainfall(file: UploadFile = File(...), db: Session = Depends(get_db)):
    """RF-04: Ingesta masiva con Pandas y OpenPyXL desde CSV o Excel (.xlsx/.xls)."""
    filename = (file.filename or "").lower()
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="El archivo está vacío")

    try:
        if filename.endswith(".csv"):
            df = pd.read_csv(io.BytesIO(raw))
        elif filename.endswith((".xlsx", ".xls")):
            df = pd.read_excel(io.BytesIO(raw))
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Formato no soportado. Use archivos .csv, .xlsx o .xls",
            )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Error al leer el archivo: {exc}")

    df.columns = [str(c).strip().lower() for c in df.columns]
    if "recorded_at" not in df.columns or "precipitation_mm" not in df.columns:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El archivo debe incluir las columnas 'recorded_at', 'precipitation_mm' y ('station_id' o 'station_code').",
        )
    if "station_id" not in df.columns and "station_code" not in df.columns:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El archivo debe incluir 'station_id' o 'station_code'.",
        )

    stations_by_id = {st.id: st for st in db.query(WeatherStation).all()}
    stations_by_code = {st.code: st for st in stations_by_id.values()}

    errors: list[BulkImportError] = []
    inserted_count = 0

    for idx, row in df.iterrows():
        row_num = int(idx) + 2
        try:
            station_id = None
            if "station_id" in df.columns and not pd.isna(row.get("station_id")):
                sid = int(row["station_id"])
                if sid in stations_by_id:
                    station_id = sid
            if station_id is None and "station_code" in df.columns and not pd.isna(row.get("station_code")):
                scode = str(row["station_code"]).strip()
                if scode in stations_by_code:
                    station_id = stations_by_code[scode].id
            if station_id is None:
                raise ValueError("Estación meteorológica no encontrada (station_id / station_code inválido).")

            recorded_at = pd.to_datetime(row["recorded_at"], utc=True).to_pydatetime()
            ended_at = None
            if "ended_at" in df.columns and not pd.isna(row.get("ended_at")):
                ended_at = pd.to_datetime(row["ended_at"], utc=True).to_pydatetime()

            precip = float(row["precipitation_mm"])
            if precip < 0:
                raise ValueError("precipitation_mm debe ser >= 0.")

            intensity = None
            if "intensity_mm_h" in df.columns and not pd.isna(row.get("intensity_mm_h")):
                intensity = float(row["intensity_mm_h"])
                if intensity < 0:
                    raise ValueError("intensity_mm_h debe ser >= 0.")

            duration = None
            if "duration_min" in df.columns and not pd.isna(row.get("duration_min")):
                duration = float(row["duration_min"])
                if duration < 0:
                    raise ValueError("duration_min debe ser >= 0.")
            elif ended_at is not None:
                duration = max(0.0, (ended_at - recorded_at).total_seconds() / 60.0)

            scenario_tag = None
            if "scenario_tag" in df.columns and not pd.isna(row.get("scenario_tag")):
                scenario_tag = str(row["scenario_tag"]).strip()[:50]

            db.add(
                RainfallEvent(
                    station_id=station_id,
                    recorded_at=recorded_at,
                    ended_at=ended_at,
                    precipitation_mm=precip,
                    intensity_mm_h=intensity,
                    duration_min=duration,
                    scenario_tag=scenario_tag,
                )
            )
            inserted_count += 1
        except Exception as exc:
            errors.append(BulkImportError(row=row_num, detail=str(exc)))

    if inserted_count > 0:
        db.commit()

    return BulkImportResult(
        total_rows=len(df),
        inserted_count=inserted_count,
        error_count=len(errors),
        errors=errors,
    )


@router.get(
    "/events/{event_id}",
    response_model=RainfallEventOut,
    dependencies=[Depends(require_roles(*ALL_ROLES))],
    summary="Obtener detalle de evento de lluvia",
)
def get_rainfall_event(event_id: int, db: Session = Depends(get_db)):
    event = db.query(RainfallEvent).filter(RainfallEvent.id == event_id).first()
    if not event:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evento de lluvia no encontrado")
    return _event_to_out(event)


@router.put(
    "/events/{event_id}",
    response_model=RainfallEventOut,
    dependencies=[Depends(require_roles(RoleEnum.ADMIN, RoleEnum.TECHNICIAN))],
    summary="Actualizar evento de lluvia",
)
def update_rainfall_event(
    event_id: int,
    event_in: RainfallEventUpdate,
    db: Session = Depends(get_db),
):
    event = db.query(RainfallEvent).filter(RainfallEvent.id == event_id).first()
    if not event:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evento de lluvia no encontrado")

    if event_in.station_id is not None:
        station = db.query(WeatherStation).filter(WeatherStation.id == event_in.station_id).first()
        if not station:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Estación no encontrada")
        event.station_id = event_in.station_id
    if event_in.parcel_id is not None:
        parcel = db.query(Parcel).filter(Parcel.id == event_in.parcel_id).first()
        if not parcel:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Parcela no encontrada")
        event.parcel_id = event_in.parcel_id
    if event_in.recorded_at is not None:
        event.recorded_at = event_in.recorded_at
    if event_in.ended_at is not None:
        event.ended_at = event_in.ended_at
    if event_in.precipitation_mm is not None:
        event.precipitation_mm = event_in.precipitation_mm
    if event_in.intensity_mm_h is not None:
        event.intensity_mm_h = event_in.intensity_mm_h
    if event_in.duration_min is not None:
        event.duration_min = event_in.duration_min
    elif event.ended_at is not None and event.recorded_at is not None:
        event.duration_min = max(0.0, (event.ended_at - event.recorded_at).total_seconds() / 60.0)
    if event_in.scenario_tag is not None:
        event.scenario_tag = event_in.scenario_tag
    if event_in.notes is not None:
        event.notes = event_in.notes

    db.commit()
    db.refresh(event)
    return _event_to_out(event)


@router.delete(
    "/events/{event_id}",
    dependencies=[Depends(require_roles(RoleEnum.ADMIN, RoleEnum.TECHNICIAN))],
    summary="Eliminar evento de lluvia",
)
def delete_rainfall_event(event_id: int, db: Session = Depends(get_db)):
    event = db.query(RainfallEvent).filter(RainfallEvent.id == event_id).first()
    if not event:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evento de lluvia no encontrado")
    db.delete(event)
    db.commit()
    return {"message": f"Evento de lluvia {event_id} eliminado correctamente"}
