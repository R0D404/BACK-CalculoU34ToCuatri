"""Servicio de orquestación de simulaciones hidrológicas (Dev 2)."""

import json
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.engines.dem_processor import clip_dem_to_parcel, generate_mesh_3d
from app.engines.pysheds_engine import compute_flow_accumulation
from app.engines.rational_model import calculate_rational_peak_flow
from app.engines.risk_classifier import classify_risk
from app.engines.scs_cn_model import calculate_scs_cn
from app.models.parcel import Parcel
from app.models.simulation import DEMFile, RiskZone, Simulation


def save_and_clip_dem(
    db: Session,
    parcel_id: int,
    filename: str,
    content: bytes,
    upload_dir: str = "data/dem",
) -> dict[str, Any]:
    """Guarda el DEM subido, lo recorta al polígono de la parcela y registra en BD."""
    parcel = db.query(Parcel).filter(Parcel.id == parcel_id).first()
    if not parcel:
        raise ValueError(f"Parcela {parcel_id} no encontrada.")

    base_dir = Path(upload_dir)
    base_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(filename or "dem.tif").name
    raw_path = base_dir / f"parcel_{parcel_id}_raw_{safe_name}"
    clipped_path = base_dir / f"parcel_{parcel_id}_clipped.tif"
    raw_path.write_bytes(content)

    geojson_str = db.query(func.ST_AsGeoJSON(Parcel.geom)).filter(Parcel.id == parcel_id).scalar()
    if not geojson_str:
        raise ValueError(f"La parcela {parcel_id} no tiene geometría válida.")
    parcel_geojson = json.loads(geojson_str)

    dem_stats = clip_dem_to_parcel(str(raw_path), parcel_geojson, output_path=str(clipped_path))

    dem_record = DEMFile(
        parcel_id=parcel_id,
        file_path=str(clipped_path),
        crs=dem_stats.get("crs"),
        resolution_m=dem_stats.get("resolution_m"),
    )
    db.add(dem_record)
    db.commit()
    db.refresh(dem_record)

    return {"dem_id": dem_record.id, "parcel_id": parcel_id, **dem_stats}


def get_parcel_mesh_3d(db: Session, parcel_id: int, grid_size: int = 128) -> dict[str, Any]:
    """Obtiene la malla 3D remuestreada (128x128) del DEM más reciente de la parcela."""
    dem_file = (
        db.query(DEMFile)
        .filter(DEMFile.parcel_id == parcel_id)
        .order_by(DEMFile.created_at.desc(), DEMFile.id.desc())
        .first()
    )
    if not dem_file:
        raise FileNotFoundError(f"No hay archivo DEM registrado para la parcela {parcel_id}.")

    mesh = generate_mesh_3d(dem_file.file_path, grid_size=grid_size)
    return {"parcel_id": parcel_id, **mesh}


def run_parcel_simulation(
    db: Session,
    parcel_id: int,
    curve_number: int,
    precipitation_mm: float,
    intensity_mm_h: Optional[float] = None,
    runoff_coeff_c: Optional[float] = None,
) -> dict[str, Any]:
    """Orquesta PySheds, SCS-CN, Método Racional y clasificación de riesgos."""
    parcel = db.query(Parcel).filter(Parcel.id == parcel_id).first()
    if not parcel:
        raise ValueError(f"Parcela {parcel_id} no encontrada.")

    scs = calculate_scs_cn(curve_number=curve_number, precipitation_mm=precipitation_mm)
    area_ha = float(parcel.area_ha) if parcel.area_ha and parcel.area_ha > 0 else 1.0
    runoff_volume_m3 = round((scs["q_mm"] / 1000.0) * (area_ha * 10000.0), 4)

    qp_m3_s: Optional[float] = None
    if intensity_mm_h is not None and runoff_coeff_c is not None:
        qp_m3_s = calculate_rational_peak_flow(
            runoff_coeff_c=runoff_coeff_c,
            intensity_mm_h=intensity_mm_h,
            area_ha=area_ha,
        )

    flow_geojson: Optional[dict[str, Any]] = None
    slope_deg = 5.0
    dem_file = (
        db.query(DEMFile)
        .filter(DEMFile.parcel_id == parcel_id)
        .order_by(DEMFile.created_at.desc(), DEMFile.id.desc())
        .first()
    )
    if dem_file and Path(dem_file.file_path).exists():
        try:
            flow_res = compute_flow_accumulation(dem_file.file_path)
            flow_geojson = flow_res.get("flow_geojson")
            mesh_info = generate_mesh_3d(dem_file.file_path, grid_size=32)
            slopes_arr = [v for row in mesh_info["slopes"] for v in row]
            if slopes_arr:
                slope_deg = sum(slopes_arr) / len(slopes_arr)
        except Exception:
            flow_geojson = {"type": "FeatureCollection", "features": []}

    risk = classify_risk(runoff_depth_mm=scs["q_mm"], slope_deg=slope_deg)

    sim = Simulation(
        parcel_id=parcel_id,
        curve_number=curve_number,
        precipitation_mm=precipitation_mm,
        runoff_depth_mm=scs["q_mm"],
        runoff_volume_m3=runoff_volume_m3,
        peak_flow_m3_s=qp_m3_s,
        result_metadata={
            "scs_cn": scs,
            "risk": risk,
            "flow_geojson": flow_geojson,
        },
    )
    db.add(sim)
    db.flush()

    for risk_type, level_key in (("flood", "flood_risk"), ("erosion", "erosion_risk")):
        db.add(
            RiskZone(
                simulation_id=sim.id,
                risk_type=risk_type,
                level=risk[level_key],
                affected_area_ha=area_ha,
                geojson_layer=flow_geojson,
            )
        )

    db.commit()
    db.refresh(sim)

    return {
        "id": sim.id,
        "parcel_id": parcel_id,
        "potential_retention_s_mm": scs["s_mm"],
        "initial_abstraction_ia_mm": scs["ia_mm"],
        "runoff_depth_q_mm": scs["q_mm"],
        "runoff_volume_m3": runoff_volume_m3,
        "peak_flow_qp_m3_s": qp_m3_s,
        "flow_geojson": flow_geojson,
    }
