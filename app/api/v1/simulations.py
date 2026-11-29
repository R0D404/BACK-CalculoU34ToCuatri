from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import RoleEnum, require_roles
from app.schemas.simulation import SimulationOut, SimulationRequest, TerrainMesh3D
from app.services.simulation_service import (
    get_parcel_mesh_3d,
    run_parcel_simulation,
    save_and_clip_dem,
)

router = APIRouter()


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


@router.post(
    "/run",
    response_model=SimulationOut,
    dependencies=[Depends(require_roles(RoleEnum.ADMIN, RoleEnum.ANALYST))],
    summary="Ejecutar simulación hidrológica (PySheds + SCS-CN + Racional)",
)
def run_simulation(sim_in: SimulationRequest, db: Session = Depends(get_db)):
    """RF-05, RF-06, RF-07, RF-08: Pipeline hidrológico completo y mapa de riesgos."""
    try:
        return run_parcel_simulation(
            db=db,
            parcel_id=sim_in.parcel_id,
            curve_number=sim_in.curve_number,
            precipitation_mm=sim_in.precipitation_mm,
            intensity_mm_h=sim_in.intensity_mm_h,
            runoff_coeff_c=sim_in.runoff_coeff_c,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
