from datetime import datetime
from typing import Any, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import DataSourceType, ResponseMetadata


class StationCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    code: str = Field(..., min_length=1, max_length=64)
    longitude: Optional[float] = Field(None, ge=-180.0, le=180.0)
    latitude: Optional[float] = Field(None, ge=-90.0, le=90.0)


class StationUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    longitude: Optional[float] = Field(None, ge=-180.0, le=180.0)
    latitude: Optional[float] = Field(None, ge=-90.0, le=90.0)


class StationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    code: str
    longitude: Optional[float] = None
    latitude: Optional[float] = None
    created_at: Optional[datetime] = None
    metadata: ResponseMetadata = ResponseMetadata(source_type=DataSourceType.MEASURED)


class RainfallEventCreate(BaseModel):
    station_id: int
    recorded_at: datetime
    precipitation_mm: float = Field(..., ge=0.0)
    intensity_mm_h: Optional[float] = Field(None, ge=0.0)
    duration_min: Optional[float] = Field(None, ge=0.0)
    scenario_tag: Optional[str] = Field(None, max_length=50)


class RainfallEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    station_id: int
    recorded_at: datetime
    precipitation_mm: float
    intensity_mm_h: Optional[float] = None
    duration_min: Optional[float] = None
    scenario_tag: Optional[str] = None
    created_at: Optional[datetime] = None
    metadata: ResponseMetadata = ResponseMetadata(
        source_type=DataSourceType.MEASURED,
        notes="Dato hidrometeorológico medido/registrado.",
    )

    @field_validator("metadata", mode="before")
    @classmethod
    def ignore_sqlalchemy_metadata(cls, v: Any) -> ResponseMetadata:
        if isinstance(v, (dict, ResponseMetadata)):
            return v  # type: ignore[return-value]
        return ResponseMetadata(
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
