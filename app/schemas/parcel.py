from typing import Any, Optional
from pydantic import BaseModel, Field

from app.schemas.common import DataSourceType, ResponseMetadata


class ParcelCreate(BaseModel):
    name: str
    description: Optional[str] = None
    geojson_geometry: dict[str, Any]  # GeoJSON Polygon (EPSG:4326)


class ParcelOut(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    area_ha: Optional[float] = None
    metadata: ResponseMetadata = ResponseMetadata(source_type=DataSourceType.MEASURED)

    class Config:
        from_attributes = True


class SoilCropCreate(BaseModel):
    soil_texture: str
    infiltration_rate_mm_h: Optional[float] = None
    crop_type: str
    agricultural_practice: Optional[str] = None
    curve_number: int = Field(..., ge=30, le=100)
    runoff_coeff_c: Optional[float] = Field(None, ge=0.0, le=1.0)


class SoilCropOut(SoilCropCreate):
    id: int
    parcel_id: int

    class Config:
        from_attributes = True
