from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import ALL_ROLES, RoleEnum, require_roles
from app.schemas.simulation import DemGridData, SimulationOut, SimulationRequest, TerrainMesh3D
from app.services.simulation_service import (
    get_parcel_dem_grid,
    get_parcel_mesh_3d,
    get_parcel_scenario_comparison,
    run_parcel_simulation,
    save_and_clip_dem,
)

router = APIRouter()


def _parse_int_id(raw_id: int | str) -> int:
    if isinstance(raw_id, int):
        return raw_id
    digits = "".join(ch for ch in str(raw_id) if ch.isdigit())
    if not digits:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"ID inválido: {raw_id}")
    return int(digits)


@router.post(
    "/dem/upload/{parcel_id}",
    dependencies=[Depends(require_roles(RoleEnum.ADMIN, RoleEnum.ANALYST))],
    summary="Importar archivo DEM y recortar al polígono de la parcela",
)
async def upload_dem(
    parcel_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    """RF-02: Importación de modelos DEM y recorte espacial."""
    content = await file.read()
    if not content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Archivo DEM vacío.")
    try:
        return save_and_clip_dem(
            db=db,
            parcel_id=parcel_id,
            filename=file.filename or "dem.tif",
            content=content,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/dem/{parcel_id}/mesh-3d", response_model=TerrainMesh3D, summary="Obtener malla 3D (128x128)")
def get_terrain_mesh_3d(parcel_id: int, db: Session = Depends(get_db)):
    """RF-02: Generación de malla 3D remuestreada (128x128 nodos en JSON ligero)."""
    try:
        return get_parcel_mesh_3d(db=db, parcel_id=parcel_id, grid_size=128)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get(
    "/dem/{parcel_id}",
    response_model=DemGridData,
    dependencies=[Depends(require_roles(*ALL_ROLES))],
    summary="Obtener malla DEM 128x128 compatible con Visor 3D",
)
def get_dem_grid(parcel_id: str, db: Session = Depends(get_db)):
    """RF-02: Malla topográfica 128x128 con elevaciones, pendientes y depresiones."""
    try:
        return get_parcel_dem_grid(db=db, parcel_id=_parse_int_id(parcel_id), grid_size=128)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post(
    "/run",
    response_model=SimulationOut,
    dependencies=[Depends(require_roles(RoleEnum.ADMIN, RoleEnum.ANALYST, RoleEnum.PRODUCER))],
    summary="Ejecutar simulación hidrológica (PySheds + SCS-CN + Racional)",
)
def run_simulation(sim_in: SimulationRequest, db: Session = Depends(get_db)):
    """RF-05, RF-06, RF-07, RF-08: Pipeline hidrológico completo y mapa de riesgos."""
    pid = _parse_int_id(sim_in.parcel_id)
    precip = sim_in.precipitation_mm or (sim_in.custom_rain.precipitation_mm if sim_in.custom_rain else None)
    intensity = sim_in.intensity_mm_h or (sim_in.custom_rain.intensity_mm_h if sim_in.custom_rain else None)
    duration_h = sim_in.custom_rain.duration_hours if sim_in.custom_rain else 2.0
    cn = sim_in.curve_number_override or sim_in.curve_number
    ev_id = _parse_int_id(sim_in.rainfall_event_id) if sim_in.rainfall_event_id is not None else None

    try:
        return run_parcel_simulation(
            db=db,
            parcel_id=pid,
            curve_number=cn,
            precipitation_mm=precip,
            intensity_mm_h=intensity,
            runoff_coeff_c=sim_in.runoff_coeff_c,
            rainfall_event_id=ev_id,
            duration_hours=duration_h,
            method=sim_in.method,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get(
    "/compare",
    dependencies=[Depends(require_roles(*ALL_ROLES))],
    summary="Comparativa de escenarios hidrológicos (Baja, Media, Alta)",
)
def compare_parcel_scenarios_get(
    parcel_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
):
    """RF-09: Comparativa multi-escenario en formato directo para gráficas Recharts."""
    return get_parcel_scenario_comparison(db=db, parcel_id=parcel_id)
