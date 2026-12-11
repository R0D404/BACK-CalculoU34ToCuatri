from datetime import datetime
from typing import Any, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import DataSourceType, ResponseMetadata


def _validate_geojson_polygon(geom: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(geom, dict):
        raise ValueError("La geometría debe ser un objeto GeoJSON.")
    if geom.get("type") != "Polygon":
        raise ValueError("La geometría debe ser de tipo GeoJSON 'Polygon'.")
    coords = geom.get("coordinates")
    if not isinstance(coords, list) or not coords or not isinstance(coords[0], list):
        raise ValueError("El polígono GeoJSON debe incluir coordenadas válidas.")
    exterior_ring = coords[0]
    if len(exterior_ring) < 4:
        raise ValueError("Un anillo poligonal válido requiere al menos 4 vértices.")
    if exterior_ring[0] != exterior_ring[-1]:
        raise ValueError("El polígono GeoJSON debe estar cerrado (primer y último vértice iguales).")
    for pt in exterior_ring:
        if not isinstance(pt, (list, tuple)) or len(pt) < 2:
            raise ValueError("Cada coordenada debe contener [longitud, latitud].")
        lon, lat = pt[0], pt[1]
        if not (-180.0 <= float(lon) <= 180.0 and -90.0 <= float(lat) <= 90.0):
            raise ValueError(f"Coordenada fuera de rango WGS84: [{lon}, {lat}].")
    return geom


class SoilCropCreate(BaseModel):
    soil_type: Optional[str] = Field(None, max_length=150)
    soil_texture: str = Field(..., min_length=2, max_length=100)
    infiltration_rate_mm_h: Optional[float] = Field(None, ge=0.0)
    permeability: Optional[str] = Field(None, max_length=100)
    crop_type: str = Field(..., min_length=1, max_length=100)
    vegetative_cover_percent: Optional[float] = Field(None, ge=0.0, le=100.0)
    surface_conditions: Optional[list[str]] = None
    agricultural_practice: Optional[str] = Field(None, max_length=150)
    notes: Optional[str] = None
    curve_number: Optional[int] = Field(None, ge=30, le=100)
    runoff_coeff_c: Optional[float] = Field(None, ge=0.0, le=1.0)


class SoilCropUpdate(BaseModel):
    soil_type: Optional[str] = Field(None, max_length=150)
    soil_texture: Optional[str] = Field(None, min_length=2, max_length=100)
    infiltration_rate_mm_h: Optional[float] = Field(None, ge=0.0)
    permeability: Optional[str] = Field(None, max_length=100)
    crop_type: Optional[str] = Field(None, min_length=1, max_length=100)
    vegetative_cover_percent: Optional[float] = Field(None, ge=0.0, le=100.0)
    surface_conditions: Optional[list[str]] = None
    agricultural_practice: Optional[str] = Field(None, max_length=150)
    notes: Optional[str] = None
    curve_number: Optional[int] = Field(None, ge=30, le=100)
    runoff_coeff_c: Optional[float] = Field(None, ge=0.0, le=1.0)


class SoilCropOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    parcel_id: int
    soil_type: Optional[str] = None
    soil_texture: str
    infiltration_rate_mm_h: Optional[float] = None
    permeability: Optional[str] = None
    crop_type: str
    vegetative_cover_percent: Optional[float] = None
    surface_conditions: Optional[list[str]] = None
    agricultural_practice: Optional[str] = None
    notes: Optional[str] = None
    curve_number: int
    runoff_coeff_c: Optional[float] = None
    created_at: Optional[datetime] = None


class ParcelCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    reference_code: Optional[str] = Field(None, max_length=64)
    municipality: Optional[str] = Field(None, max_length=150)
    region: Optional[str] = Field(None, max_length=150)
    elevation_msl: Optional[float] = None
    provenance: Optional[str] = Field("measured", max_length=30)
    description: Optional[str] = None
    owner_id: Optional[int] = None
    geojson_geometry: dict[str, Any]

    @field_validator("geojson_geometry")
    @classmethod
    def check_polygon(cls, v: dict[str, Any]) -> dict[str, Any]:
        return _validate_geojson_polygon(v)


class ParcelUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    reference_code: Optional[str] = Field(None, max_length=64)
    municipality: Optional[str] = Field(None, max_length=150)
    region: Optional[str] = Field(None, max_length=150)
    elevation_msl: Optional[float] = None
    provenance: Optional[str] = Field(None, max_length=30)
    description: Optional[str] = None
    owner_id: Optional[int] = None
    geojson_geometry: Optional[dict[str, Any]] = None
    reason: Optional[str] = None

    @field_validator("geojson_geometry")
    @classmethod
    def check_polygon(cls, v: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
        if v is not None:
            return _validate_geojson_polygon(v)
        return v


class ParcelOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    reference_code: Optional[str] = None
    municipality: Optional[str] = None
    region: Optional[str] = None
    elevation_msl: Optional[float] = None
    provenance: Optional[str] = Field("measured", max_length=30)
    description: Optional[str] = None
    owner_id: Optional[int] = None
    owner_name: Optional[str] = None
    area_ha: Optional[float] = None
    center: Optional[list[float]] = None
    geometry: Optional[dict[str, Any]] = None
    latest_soil_crop: Optional[SoilCropOut] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    metadata: ResponseMetadata = ResponseMetadata(
        source_type=DataSourceType.MEASURED,
        notes="Superficie calculada espacialmente en PostGIS (ST_Area).",
    )


class AdjacentParcelOut(BaseModel):
    parcel_id: int
    name: str
    area_ha: Optional[float] = None
    intersection_type: str
    geometry: Optional[dict[str, Any]] = None


class AdjacentRunoffResponse(BaseModel):
    parcel_id: int
    parcel_name: str
    adjacent_count: int
    has_adjacent_runoff_risk: bool
    adjacent_parcels: list[AdjacentParcelOut]
    metadata: ResponseMetadata = ResponseMetadata(
        source_type=DataSourceType.MEASURED,
        notes="Detección espacial de colindancia mediante PostGIS ST_Intersects.",
    )


class ParcelHistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    parcel_id: int
    changed_by_id: Optional[int] = None
    changed_by_name: Optional[str] = None
    changed_by_role: Optional[str] = None
    change_summary: str
    created_at: datetime


class ParcelImportResult(BaseModel):
    total_processed: int
    imported_count: int
    errors: list[str]
    imported_ids: list[int]
