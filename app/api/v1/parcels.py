from fastapi import APIRouter, Depends, HTTPException, status

from app.core.security import RoleEnum, require_roles
from app.schemas.parcel import ParcelCreate, ParcelOut, SoilCropCreate, SoilCropOut

router = APIRouter()


@router.post(
    "/",
    response_model=ParcelOut,
    dependencies=[Depends(require_roles(RoleEnum.ADMIN, RoleEnum.TECHNICIAN))],
    summary="Registrar parcela agrícola (ST_Area)",
)
def create_parcel(parcel_in: ParcelCreate):
    """RF-01: Registro y delimitación de parcelas con cálculo espacial ST_Area."""
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Por implementar (Dev 1)")


@router.get("/{parcel_id}/adjacent-runoff", summary="Detectar escurrimiento colindante (ST_Intersects)")
def check_adjacent_runoff(parcel_id: int):
    """RF-08.9: Detección espacial de parcelas colindantes mediante ST_Intersects."""
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Por implementar (Dev 1)")


@router.post(
    "/{parcel_id}/soil-crop",
    response_model=SoilCropOut,
    dependencies=[Depends(require_roles(RoleEnum.ADMIN, RoleEnum.TECHNICIAN))],
    summary="Registrar suelos, texturas, cultivos y prácticas",
)
def add_soil_crop(parcel_id: int, soil_in: SoilCropCreate):
    """RF-03: Captura de suelos, texturas, infiltración, cultivos y CN."""
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Por implementar (Dev 1)")
