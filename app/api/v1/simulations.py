from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status

from app.core.security import RoleEnum, require_roles
from app.schemas.simulation import SimulationOut, SimulationRequest, TerrainMesh3D

router = APIRouter()


@router.post(
    "/dem/upload/{parcel_id}",
    dependencies=[Depends(require_roles(RoleEnum.ADMIN, RoleEnum.ANALYST))],
    summary="Importar archivo DEM y recortar al polígono de la parcela",
)
def upload_dem(parcel_id: int, file: UploadFile = File(...)):
    """RF-02: Importación de modelos DEM y recorte espacial."""
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Por implementar (Dev 2)")


@router.get("/dem/{parcel_id}/mesh-3d", response_model=TerrainMesh3D, summary="Obtener malla 3D (128x128)")
def get_terrain_mesh_3d(parcel_id: int):
    """RF-02: Generación de malla 3D remuestreada (128x128 nodos en JSON ligero)."""
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Por implementar (Dev 2)")


@router.post(
    "/run",
    response_model=SimulationOut,
    dependencies=[Depends(require_roles(RoleEnum.ADMIN, RoleEnum.ANALYST))],
    summary="Ejecutar simulación hidrológica (PySheds + SCS-CN + Racional)",
)
def run_simulation(sim_in: SimulationRequest):
    """RF-05, RF-06, RF-07, RF-08: Pipeline hidrológico completo y mapa de riesgos."""
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Por implementar (Dev 2)")
