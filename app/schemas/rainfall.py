from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field

from app.schemas.common import DataSourceType, ResponseMetadata


class StationCreate(BaseModel):
    name: str
    code: str
    longitude: Optional[float] = None
    latitude: Optional[float] = None


class StationOut(BaseModel):
    id: int
    name: str
    code: str

    class Config:
        from_attributes = True


class RainfallEventCreate(BaseModel):
    station_id: int
    recorded_at: datetime
    precipitation_mm: float = Field(..., ge=0.0)
    intensity_mm_h: Optional[float] = Field(None, ge=0.0)
    duration_min: Optional[float] = Field(None, ge=0.0)
    scenario_tag: Optional[str] = None


class RainfallEventOut(RainfallEventCreate):
    id: int
    metadata: ResponseMetadata = ResponseMetadata(source_type=DataSourceType.MEASURED)

    class Config:
        from_attributes = True
