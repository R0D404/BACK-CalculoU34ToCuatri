from typing import Any, Literal, Optional, Union
from pydantic import BaseModel, Field

from app.schemas.common import DataSourceType, ResponseMetadata


class TerrainMesh3D(BaseModel):
    parcel_id: int
    grid_size: int = 128
    elevations: list[list[float]]
    slopes: Optional[list[list[float]]] = None
    bbox: list[float]
    metadata: ResponseMetadata = ResponseMetadata(source_type=DataSourceType.MODELED, model_version="DEM-128x128")


class DemBounds(BaseModel):
    min_x: float
    max_x: float
    min_y: float
    max_y: float


class DemGridData(BaseModel):
    parcel_id: str
    resolution: str = "128x128"
    bounds: DemBounds
    elevation_grid: list[list[float]]
    slope_grid: list[list[float]]
    depression_mask: list[list[bool]]
    min_elevation: float
    max_elevation: float
    metadata: dict[str, Any]


class CustomRainInput(BaseModel):
    precipitation_mm: float = Field(..., gt=0.0)
    intensity_mm_h: float = Field(..., gt=0.0)
    duration_hours: float = Field(2.0, gt=0.0)


class SimulationRequest(BaseModel):
    parcel_id: Union[int, str]
    precipitation_mm: Optional[float] = Field(None, gt=0.0)
    intensity_mm_h: Optional[float] = Field(None, gt=0.0)
    curve_number: Optional[int] = Field(None, ge=30, le=100)
    runoff_coeff_c: Optional[float] = Field(None, ge=0.0, le=1.0)
    rainfall_event_id: Optional[Union[int, str]] = None
    custom_rain: Optional[CustomRainInput] = None
    method: Literal["SCS-CN", "RACIONAL", "AMBOS"] = "AMBOS"
    curve_number_override: Optional[int] = Field(None, ge=30, le=100)


class SimulationOut(BaseModel):
    id: int
    simulation_id: str
    parcel_id: Union[int, str]
    parcel_name: str
    method: str = "AMBOS"
    date: str
    rainfall_p_mm: float
    rainfall_intensity_mm_h: float
    duration_hours: float
    potential_retention_s_mm: float
    initial_abstraction_ia_mm: float
    runoff_depth_q_mm: float
    runoff_volume_m3: float
    peak_flow_qp_m3_s: Optional[float] = None
    flow_geojson: Optional[dict[str, Any]] = None
    scs_cn: Optional[dict[str, Any]] = None
    rational: Optional[dict[str, Any]] = None
    risk_zones: Optional[dict[str, Any]] = None
    metadata: dict[str, Any]
