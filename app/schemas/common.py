from enum import Enum
from pydantic import BaseModel


class DataSourceType(str, Enum):
    MEASURED = "measured_data"
    MODELED = "modeled_estimate"


class ResponseMetadata(BaseModel):
    source_type: DataSourceType
    model_version: str | None = None
    notes: str | None = None
