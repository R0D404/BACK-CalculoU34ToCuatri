from datetime import datetime, timezone
from sqlalchemy import Column, DateTime, Float, ForeignKey, Integer, JSON, String

from app.core.database import Base


class DEMFile(Base):
    __tablename__ = "dem_files"

    id = Column(Integer, primary_key=True, index=True)
    parcel_id = Column(Integer, ForeignKey("parcels.id", ondelete="CASCADE"), nullable=False)
    file_path = Column(String(512), nullable=False)
    crs = Column(String(64), nullable=True)
    resolution_m = Column(Float, nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class Simulation(Base):
    __tablename__ = "simulations"

    id = Column(Integer, primary_key=True, index=True)
    parcel_id = Column(Integer, ForeignKey("parcels.id", ondelete="CASCADE"), nullable=False)
    rainfall_event_id = Column(Integer, ForeignKey("rainfall_events.id"), nullable=True)
    curve_number = Column(Integer, nullable=False)
    precipitation_mm = Column(Float, nullable=False)
    runoff_depth_mm = Column(Float, nullable=True)   # Q (mm)
    runoff_volume_m3 = Column(Float, nullable=True)
    peak_flow_m3_s = Column(Float, nullable=True)    # Qp (m3/s)
    result_metadata = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class RiskZone(Base):
    __tablename__ = "risk_zones"

    id = Column(Integer, primary_key=True, index=True)
    simulation_id = Column(Integer, ForeignKey("simulations.id", ondelete="CASCADE"), nullable=False)
    risk_type = Column(String(50), nullable=False)   # flood, erosion
    level = Column(String(20), nullable=False)       # low, medium, high
    affected_area_ha = Column(Float, nullable=False)
    geojson_layer = Column(JSON, nullable=True)
