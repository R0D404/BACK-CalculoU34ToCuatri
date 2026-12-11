from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import DataSourceType, ResponseMetadata


class StationCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    code: str = Field(..., min_length=1, max_length=64)
    municipality: Optional[str] = Field(None, max_length=150)
    state: Optional[str] = Field(None, max_length=150)
    altitude_m: Optional[float] = None
    operator: Optional[str] = Field(None, max_length=100)
    description: Optional[str] = None
    longitude: Optional[float] = Field(None, ge=-180.0, le=180.0)
    latitude: Optional[float] = Field(None, ge=-90.0, le=90.0)


class StationUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    code: Optional[str] = Field(None, min_length=1, max_length=64)
    municipality: Optional[str] = Field(None, max_length=150)
    state: Optional[str] = Field(None, max_length=150)
    altitude_m: Optional[float] = None
    operator: Optional[str] = Field(None, max_length=100)
    description: Optional[str] = None
    is_active: Optional[bool] = None
    longitude: Optional[float] = Field(None, ge=-180.0, le=180.0)
    latitude: Optional[float] = Field(None, ge=-90.0, le=90.0)


class StationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    code: str
    municipality: Optional[str] = None
    state: Optional[str] = None
    altitude_m: Optional[float] = None
    is_active: bool = True
    operator: Optional[str] = None
    description: Optional[str] = None
    longitude: Optional[float] = None
    latitude: Optional[float] = None
    created_at: Optional[datetime] = None
    metadata: ResponseMetadata = ResponseMetadata(source_type=DataSourceType.MEASURED)


class RainfallEventCreate(BaseModel):
    station_id: int
    parcel_id: Optional[int] = None
    recorded_at: datetime
    ended_at: Optional[datetime] = None
    precipitation_mm: float = Field(..., ge=0.0)
    intensity_mm_h: Optional[float] = Field(None, ge=0.0)
    duration_min: Optional[float] = Field(None, ge=0.0)
    scenario_tag: Optional[str] = Field(None, max_length=50)
    notes: Optional[str] = None


class RainfallEventUpdate(BaseModel):
    station_id: Optional[int] = None
    parcel_id: Optional[int] = None
    recorded_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None
    precipitation_mm: Optional[float] = Field(None, ge=0.0)
    intensity_mm_h: Optional[float] = Field(None, ge=0.0)
    duration_min: Optional[float] = Field(None, ge=0.0)
    scenario_tag: Optional[str] = Field(None, max_length=50)
    notes: Optional[str] = None


class RainfallEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    station_id: int
    station_name: Optional[str] = None
    parcel_id: Optional[int] = None
    parcel_name: Optional[str] = None
    recorded_at: datetime
    ended_at: Optional[datetime] = None
    precipitation_mm: float
    intensity_mm_h: Optional[float] = None
    duration_min: Optional[float] = None
    scenario_tag: Optional[str] = None
    notes: Optional[str] = None
    created_at: Optional[datetime] = None
    metadata: ResponseMetadata = ResponseMetadata(
        source_type=DataSourceType.MEASURED,
        notes="Dato hidrometeorológico medido/registrado.",
    )


class BulkImportError(BaseModel):
    row: int
    detail: str


class BulkImportResult(BaseModel):
    total_rows: int
    inserted_count: int
    error_count: int
    errors: list[BulkImportError]
    metadata: ResponseMetadata = ResponseMetadata(
        source_type=DataSourceType.MEASURED,
        notes="Ingesta masiva de precipitaciones (CSV/Excel).",
    )
