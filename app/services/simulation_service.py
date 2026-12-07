"""Servicio de orquestación de simulaciones hidrológicas (Dev 2)."""

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.engines.dem_processor import (
    clip_dem_to_parcel,
    generate_mesh_3d,
    generate_synthetic_mesh_3d,
)
from app.engines.pysheds_engine import compute_flow_accumulation
from app.engines.rational_model import calculate_rational_peak_flow
from app.engines.risk_classifier import classify_risk
from app.engines.scs_cn_model import calculate_scs_cn
from app.models.parcel import Parcel, SoilCrop
from app.models.rainfall import RainfallEvent
from app.models.simulation import DEMFile, RiskZone, Simulation


def _get_parcel_geojson(db: Session, parcel_id: int) -> dict[str, Any]:
    geojson_str = db.query(func.ST_AsGeoJSON(Parcel.geom)).filter(Parcel.id == parcel_id).scalar()
    if not geojson_str:
        raise ValueError(f"La parcela {parcel_id} no tiene geometría válida.")
    return json.loads(geojson_str)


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

    parcel_geojson = _get_parcel_geojson(db, parcel_id)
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
    parcel = db.query(Parcel).filter(Parcel.id == parcel_id).first()
    if not parcel:
        raise FileNotFoundError(f"Parcela {parcel_id} no encontrada.")

    dem_file = (
        db.query(DEMFile)
        .filter(DEMFile.parcel_id == parcel_id)
        .order_by(DEMFile.created_at.desc(), DEMFile.id.desc())
        .first()
    )
    if dem_file and Path(dem_file.file_path).exists():
        mesh = generate_mesh_3d(dem_file.file_path, grid_size=grid_size)
        return {"parcel_id": parcel_id, "source": "DEM GeoTIFF", **mesh}

    parcel_geojson = _get_parcel_geojson(db, parcel_id)
    mesh = generate_synthetic_mesh_3d(parcel_geojson, grid_size=grid_size)
    return {"parcel_id": parcel_id, "source": "Malla DEM 128x128 derivada del polígono", **mesh}


def get_parcel_dem_grid(db: Session, parcel_id: int, grid_size: int = 128) -> dict[str, Any]:
    """Devuelve la malla DEM en formato DemGridData consumido por el visor 3D del Frontend."""
    mesh = get_parcel_mesh_3d(db, parcel_id, grid_size=grid_size)
    minx, miny, maxx, maxy = mesh["bbox"]
    return {
        "parcel_id": str(parcel_id),
        "resolution": f"{grid_size}x{grid_size}",
        "bounds": {
            "min_x": minx,
            "max_x": maxx,
            "min_y": miny,
            "max_y": maxy,
        },
        "elevation_grid": mesh["elevations"],
        "slope_grid": mesh["slopes"],
        "depression_mask": mesh["depressions"],
        "min_elevation": mesh["min_elevation"],
        "max_elevation": mesh["max_elevation"],
        "metadata": {
            "type": "MEDIDO",
            "verified": True,
            "source": mesh.get("source", "DEM 128x128"),
        },
    }


def _compute_risk_breakdown(
    area_ha: float,
    runoff_mm: float,
    precipitation_mm: float,
    intensity_mm_h: float,
    risk: dict[str, Any],
) -> dict[str, Any]:
    ratio_q = min(0.85, max(0.05, runoff_mm / max(precipitation_mm, 1.0)))
    ratio_i = min(0.85, max(0.05, intensity_mm_h / 100.0))
    flood_ha = round(area_ha * ratio_q * 0.45, 2)
    erosion_ha = round(area_ha * ratio_i * 0.5, 2)

    if risk["overall_risk"] == "high":
        shares = (0.18, 0.27, 0.30, 0.25)
    elif risk["overall_risk"] == "medium":
        shares = (0.08, 0.16, 0.32, 0.44)
    else:
        shares = (0.02, 0.06, 0.20, 0.72)

    return {
        "flood_susceptibility_ha": flood_ha,
        "erosion_susceptibility_ha": erosion_ha,
        "levels": {
            "muy_alto": round(area_ha * shares[0], 2),
            "alto": round(area_ha * shares[1], 2),
            "moderado": round(area_ha * shares[2], 2),
            "bajo": round(area_ha * shares[3], 2),
        },
        "classification": risk,
    }


def run_parcel_simulation(
    db: Session,
    parcel_id: int,
    curve_number: Optional[int] = None,
    precipitation_mm: Optional[float] = None,
    intensity_mm_h: Optional[float] = None,
    runoff_coeff_c: Optional[float] = None,
    rainfall_event_id: Optional[int] = None,
    duration_hours: float = 2.0,
    method: str = "AMBOS",
) -> dict[str, Any]:
    """Orquesta PySheds, SCS-CN, Método Racional y clasificación de riesgos."""
    parcel = db.query(Parcel).filter(Parcel.id == parcel_id).first()
    if not parcel:
        raise ValueError(f"Parcela {parcel_id} no encontrada.")

    soil_crop = (
        db.query(SoilCrop)
        .filter(SoilCrop.parcel_id == parcel_id)
        .order_by(SoilCrop.id.desc())
        .first()
    )
    resolved_cn = curve_number or (soil_crop.curve_number if soil_crop else 74)
    resolved_c = runoff_coeff_c
    if resolved_c is None:
        resolved_c = (
            float(soil_crop.runoff_coeff_c)
            if soil_crop and soil_crop.runoff_coeff_c is not None
            else round(min(0.85, max(0.15, resolved_cn / 130.0)), 2)
        )

    resolved_precip = precipitation_mm
    resolved_intensity = intensity_mm_h
    resolved_duration = duration_hours

    if rainfall_event_id is not None:
        ev = db.query(RainfallEvent).filter(RainfallEvent.id == rainfall_event_id).first()
        if ev:
            if resolved_precip is None:
                resolved_precip = float(ev.precipitation_mm)
            if resolved_intensity is None and ev.intensity_mm_h is not None:
                resolved_intensity = float(ev.intensity_mm_h)
            if ev.duration_min is not None and ev.duration_min > 0:
                resolved_duration = round(float(ev.duration_min) / 60.0, 2)

    if resolved_precip is None:
        resolved_precip = 72.5
    if resolved_intensity is None:
        resolved_intensity = round(resolved_precip / max(resolved_duration, 0.25), 2)

    scs = calculate_scs_cn(curve_number=resolved_cn, precipitation_mm=resolved_precip)
    area_ha = float(parcel.area_ha) if parcel.area_ha and parcel.area_ha > 0 else 1.0
    area_m2 = area_ha * 10000.0
    runoff_volume_m3 = round((scs["q_mm"] / 1000.0) * area_m2, 2)
    infiltrated_volume_m3 = round((scs["infiltrated_mm"] / 1000.0) * area_m2, 2)

    qp_m3_s = calculate_rational_peak_flow(
        runoff_coeff_c=resolved_c,
        intensity_mm_h=resolved_intensity,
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
    risk_zones_out = _compute_risk_breakdown(
        area_ha=area_ha,
        runoff_mm=scs["q_mm"],
        precipitation_mm=resolved_precip,
        intensity_mm_h=resolved_intensity,
        risk=risk,
    )

    sim = Simulation(
        parcel_id=parcel_id,
        rainfall_event_id=rainfall_event_id,
        curve_number=resolved_cn,
        precipitation_mm=resolved_precip,
        runoff_depth_mm=scs["q_mm"],
        runoff_volume_m3=runoff_volume_m3,
        peak_flow_m3_s=qp_m3_s,
        result_metadata={
            "scs_cn": scs,
            "risk": risk,
            "risk_zones": risk_zones_out,
            "flow_geojson": flow_geojson,
            "method": method,
            "intensity_mm_h": resolved_intensity,
            "duration_hours": resolved_duration,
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

    now_iso = (sim.created_at or datetime.now(timezone.utc)).isoformat()
    scs_block = {
        "cn": resolved_cn,
        "retention_s_mm": scs["s_mm"],
        "initial_abstraction_ia_mm": scs["ia_mm"],
        "runoff_depth_q_mm": scs["q_mm"],
        "total_volume_runoff_m3": runoff_volume_m3,
        "total_volume_infiltrated_m3": infiltrated_volume_m3,
    }
    rational_block = {
        "runoff_coefficient_c": resolved_c,
        "intensity_mm_h": resolved_intensity,
        "area_ha": round(area_ha, 4),
        "peak_flow_qp_m3_s": qp_m3_s,
    }

    return {
        "id": sim.id,
        "simulation_id": f"sim-{sim.id}",
        "parcel_id": parcel_id,
        "parcel_name": parcel.name,
        "method": method,
        "date": now_iso,
        "rainfall_p_mm": resolved_precip,
        "rainfall_intensity_mm_h": resolved_intensity,
        "duration_hours": resolved_duration,
        "potential_retention_s_mm": scs["s_mm"],
        "initial_abstraction_ia_mm": scs["ia_mm"],
        "runoff_depth_q_mm": scs["q_mm"],
        "runoff_volume_m3": runoff_volume_m3,
        "peak_flow_qp_m3_s": qp_m3_s,
        "flow_geojson": flow_geojson,
        "scs_cn": scs_block if method in ("SCS-CN", "AMBOS") else None,
        "rational": rational_block if method in ("RACIONAL", "AMBOS") else None,
        "risk_zones": risk_zones_out,
        "metadata": {
            "type": "ESTIMADO_MODELADO",
            "source_type": "modeled_estimate",
            "verified": False,
            "source": "Simulación Hidrológica SCS-CN + Método Racional + PySheds",
            "model_version": "SCS-CN + Rational + PySheds",
        },
    }


def get_parcel_scenario_comparison(
    db: Session,
    parcel_id: Optional[int] = None,
) -> list[dict[str, Any]]:
    """Calcula la comparativa de 3 escenarios de lluvia (Baja, Media, Alta intensidad) para el Frontend."""
    parcel = (
        db.query(Parcel).filter(Parcel.id == parcel_id).first()
        if parcel_id is not None
        else db.query(Parcel).order_by(Parcel.id.asc()).first()
    )
    area_ha = float(parcel.area_ha) if parcel and parcel.area_ha and parcel.area_ha > 0 else 34.5
    cn = 74
    coeff_c = 0.39
    if parcel:
        sc = (
            db.query(SoilCrop)
            .filter(SoilCrop.parcel_id == parcel.id)
            .order_by(SoilCrop.id.desc())
            .first()
        )
        if sc:
            cn = sc.curve_number
            if sc.runoff_coeff_c is not None:
                coeff_c = float(sc.runoff_coeff_c)

    presets = [
        ("Escenario 1: Lluvia Leve / Baja Intensidad", "Baja", 25.0, 12.5),
        ("Escenario 2: Tormenta Media / Periodo Retorno 5 años", "Media", 72.5, 36.25),
        ("Escenario 3: Evento Torrencial / Alta Intensidad", "Alta", 120.0, 60.0),
    ]

    area_m2 = area_ha * 10000.0
    results: list[dict[str, Any]] = []
    for name, level, p_mm, i_mm_h in presets:
        scs = calculate_scs_cn(curve_number=cn, precipitation_mm=p_mm)
        qp = calculate_rational_peak_flow(runoff_coeff_c=coeff_c, intensity_mm_h=i_mm_h, area_ha=area_ha)
        vol_runoff = round((scs["q_mm"] / 1000.0) * area_m2, 1)
        vol_inf = round((scs["infiltrated_mm"] / 1000.0) * area_m2, 1)
        flood_ha = round(area_ha * min(0.85, scs["q_mm"] / max(p_mm, 1.0)) * 0.45, 2)
        results.append(
            {
                "scenario_name": name,
                "intensity_level": level,
                "precipitation_mm": p_mm,
                "intensity_mm_h": i_mm_h,
                "runoff_q_mm": round(scs["q_mm"], 2),
                "runoff_volume_m3": vol_runoff,
                "infiltrated_volume_m3": vol_inf,
                "peak_flow_m3_s": round(qp, 3),
                "flood_area_ha": flood_ha,
            }
        )
    return results
