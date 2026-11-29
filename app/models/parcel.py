from datetime import datetime, timezone
from geoalchemy2 import Geometry
from sqlalchemy import Column, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from app.core.database import Base


class Parcel(Base):
    __tablename__ = "parcels"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False, index=True)
    description = Column(Text, nullable=True)
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    area_ha = Column(Float, nullable=True)  # Calculada vía PostGIS ST_Area
    geom = Column(Geometry(geometry_type="POLYGON", srid=4326), nullable=False)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    soil_crops = relationship("SoilCrop", back_populates="parcel", cascade="all, delete-orphan")
    history = relationship("ParcelHistory", back_populates="parcel", cascade="all, delete-orphan")


class SoilCrop(Base):
    __tablename__ = "soil_crops"

    id = Column(Integer, primary_key=True, index=True)
    parcel_id = Column(Integer, ForeignKey("parcels.id", ondelete="CASCADE"), nullable=False)
    soil_texture = Column(String(100), nullable=False)
    infiltration_rate_mm_h = Column(Float, nullable=True)
    crop_type = Column(String(100), nullable=False)
    agricultural_practice = Column(String(150), nullable=True)
    curve_number = Column(Integer, nullable=False)  # CN in [30, 100]
    runoff_coeff_c = Column(Float, nullable=True)   # C para Método Racional
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    parcel = relationship("Parcel", back_populates="soil_crops")


class ParcelHistory(Base):
    __tablename__ = "parcel_history"

    id = Column(Integer, primary_key=True, index=True)
    parcel_id = Column(Integer, ForeignKey("parcels.id", ondelete="CASCADE"), nullable=False)
    changed_by_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    change_summary = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    parcel = relationship("Parcel", back_populates="history")
