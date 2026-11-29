from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status

from app.core.security import RoleEnum, require_roles
from app.schemas.rainfall import RainfallEventCreate, RainfallEventOut, StationCreate, StationOut

router = APIRouter()


@router.post(
    "/stations",
    response_model=StationOut,
    dependencies=[Depends(require_roles(RoleEnum.ADMIN, RoleEnum.TECHNICIAN))],
    summary="Registrar estación meteorológica",
)
def create_station(station_in: StationCreate):
    """RF-04: Gestión de estaciones meteorológicas."""
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Por implementar (Dev 1)")


@router.post(
    "/events",
    response_model=RainfallEventOut,
    dependencies=[Depends(require_roles(RoleEnum.ADMIN, RoleEnum.TECHNICIAN))],
    summary="Registrar evento de lluvia manual",
)
def create_rainfall_event(event_in: RainfallEventCreate):
    """RF-04: Captura manual de eventos de lluvia (mm, mm/h, duración)."""
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Por implementar (Dev 1)")


@router.post(
    "/events/bulk-import",
    dependencies=[Depends(require_roles(RoleEnum.ADMIN, RoleEnum.TECHNICIAN))],
    summary="Carga masiva de precipitaciones (CSV/Excel)",
)
def bulk_import_rainfall(file: UploadFile = File(...)):
    """RF-04: Ingesta masiva con Pandas/OpenPyXL."""
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Por implementar (Dev 1)")
