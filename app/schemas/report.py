from enum import Enum
from pydantic import BaseModel


class ReportFormat(str, Enum):
    PDF = "pdf"
    EXCEL = "xlsx"


class ReportRequest(BaseModel):
    parcel_id: int
    simulation_ids: list[int]
    format: ReportFormat = ReportFormat.PDF


class ScenarioComparisonRequest(BaseModel):
    parcel_id: int
    simulation_ids: list[int]
