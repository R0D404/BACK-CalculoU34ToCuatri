from typing import Any, Optional
from pydantic import BaseModel, Field

from app.schemas.common import DataSourceType, ResponseMetadata


class TerrainMesh3D(BaseModel):
    parcel_id: int
    grid_size: int = 128
    elevations: list[list[float]]
    slopes: Optional[list[list[float]]] = None
    bbox: list[float]
    metadata: ResponseMetadata = ResponseMetadata(source_type=DataSourceType.MODELED, model_version="DEM-128x128")


class SimulationRequest(BaseModel):
    parcel_id: int
    precipitation_mm: float = Field(..., gt=0.0)
    intensity_mm_h: Optional[float] = Field(None, gt=0.0)
    curve_number: int = Field(..., ge=30, le=100)
    runoff_coeff_c: Optional[float] = Field(None, ge=0.0, le=1.0)


class SimulationOut(BaseModel):
    id: int
    parcel_id: int
    potential_retention_s_mm: float
    initial_abstraction_ia_mm: float
    runoff_depth_q_mm: float
    runoff_volume_m3: float
    peak_flow_qp_m3_s: Optional[float] = None
    flow_geojson: Optional[dict[str, Any]] = None
    metadata: ResponseMetadata = ResponseMetadata(
        source_type=DataSourceType.MODELED,
        model_version="SCS-CN + Rational + PySheds",
    )
