from datetime import datetime, timezone
from geoalchemy2 import Geometry
from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from app.core.database import Base


class WeatherStation(Base):
    __tablename__ = "weather_stations"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False)
    code = Column(String(64), unique=True, nullable=False)
    municipality = Column(String(150), nullable=True)
    state = Column(String(150), nullable=True)
    altitude_m = Column(Float, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    operator = Column(String(100), nullable=True)
    description = Column(Text, nullable=True)
    location = Column(Geometry(geometry_type="POINT", srid=4326), nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    events = relationship("RainfallEvent", back_populates="station", cascade="all, delete-orphan")


class RainfallEvent(Base):
    __tablename__ = "rainfall_events"

    id = Column(Integer, primary_key=True, index=True)
    station_id = Column(Integer, ForeignKey("weather_stations.id", ondelete="CASCADE"), nullable=False)
    parcel_id = Column(Integer, ForeignKey("parcels.id", ondelete="SET NULL"), nullable=True)
    recorded_at = Column(DateTime(timezone=True), nullable=False)
    ended_at = Column(DateTime(timezone=True), nullable=True)
    precipitation_mm = Column(Float, nullable=False)   # P (mm)
    intensity_mm_h = Column(Float, nullable=True)      # I (mm/h)
    duration_min = Column(Float, nullable=True)
    scenario_tag = Column(String(50), nullable=True)   # baja, media, alta
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    station = relationship("WeatherStation", back_populates="events")
    parcel = relationship("Parcel")
