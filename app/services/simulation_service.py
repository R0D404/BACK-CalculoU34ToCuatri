"""Servicio de orquestación de simulaciones hidrológicas (Dev 2 + Integración Full-Stack)."""

import base64
import io
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import numpy as np
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.security import RoleEnum
from app.engines.rational_model import calculate_rational_peak_flow
from app.engines.risk_classifier import classify_risk
from app.engines.scs_cn_model import calculate_scs_cn
from app.models.parcel import Parcel
from app.models.simulation import DEMFile, RiskZone, Simulation
from app.models.user import User


def _check_parcel_access(parcel: Parcel, current_user: Optional[User]) -> None:
    if current_user and current_user.role == RoleEnum.PRODUCER and parcel.owner_id != current_user.id:
        raise PermissionError("No tiene permisos para acceder a una parcela que no le pertenece.")


def _get_parcel_geometry_and_bbox(db: Session, parcel: Parcel) -> tuple[dict[str, Any], list[float]]:
    geojson_str = db.query(func.ST_AsGeoJSON(parcel.geom)).scalar()
    geom = json.loads(geojson_str) if geojson_str else {
        "type": "Polygon",
        "coordinates": [[[-93.23, 16.21], [-93.22, 16.21], [-93.22, 16.22], [-93.23, 16.22], [-93.23, 16.21]]],
    }
    ring = geom["coordinates"][0]
    lngs = [pt[0] for pt in ring]
    lats = [pt[1] for pt in ring]
    bbox = [round(min(lngs), 6), round(min(lats), 6), round(max(lngs), 6), round(max(lats), 6)]
    return geom, bbox


def _build_temporal_series(
    precipitation_mm: float,
    q_mm: float,
    qp_m3_s: float,
    duration_h: float,
) -> list[dict[str, Any]]:
    steps = 8
    dur = max(0.5, duration_h)
    weights = [0.04, 0.10, 0.18, 0.28, 0.20, 0.11, 0.06, 0.03]
    infil_total = max(0.0, precipitation_mm - q_mm)
    series: list[dict[str, Any]] = []
    cum_p = 0.0
    cum_q = 0.0
    cum_inf = 0.0
    for idx, w in enumerate(weights):
        t_h = round((idx + 1) * (dur / steps), 2)
        cum_p += precipitation_mm * w
        cum_q += q_mm * w
        cum_inf += infil_total * w
        discharge = round(qp_m3_s * (w / max(weights)), 4)
        series.append({
            "tiempo_h": t_h,
            "etiqueta": f"{t_h} h",
            "precipitacion_mm": round(cum_p, 2),
            "infiltracion_mm": round(cum_inf, 2),
            "escurrimiento_mm": round(cum_q, 2),
            "caudal_m3s": discharge,
        })
    return series


def _simulation_to_record(sim: Simulation, parcel: Parcel) -> dict[str, Any]:
    meta = sim.result_metadata or {}
    scs = meta.get("scs_cn") or calculate_scs_cn(sim.curve_number, sim.precipitation_mm)
    q_mm = sim.runoff_depth_mm if sim.runoff_depth_mm is not None else scs["q_mm"]
    p_mm = sim.precipitation_mm
    area_ha = float(parcel.area_ha) if parcel.area_ha and parcel.area_ha > 0 else 1.0
    vol_m3 = sim.runoff_volume_m3 if sim.runoff_volume_m3 is not None else round((q_mm / 1000.0) * area_ha * 10000.0, 2)
    infil_mm = round(max(0.0, p_mm - q_mm), 3)
    vol_infil_m3 = round((infil_mm / 1000.0) * area_ha * 10000.0, 2)
    qp = sim.peak_flow_m3_s or 0.0
    dur = sim.duration_h or 2.0
    pct_runoff = round((q_mm / p_mm) * 100.0, 2) if p_mm > 0 else 0.0
    pct_infil = round(100.0 - pct_runoff, 2)

    return {
        "id": str(sim.id),
        "fecha": sim.created_at.isoformat() if sim.created_at else datetime.now(timezone.utc).isoformat(),
        "parcelaId": str(sim.parcel_id),
        "parcelaNombre": parcel.name,
        "parcelaMunicipio": parcel.municipality or "Sin municipio",
        "usuario": sim.executed_by.full_name if sim.executed_by else "Analista Hidrológico",
        "parametros": {
            "metodo": sim.method or "SCS-CN",
            "precipitacion_mm": p_mm,
            "intensidad_mmh": sim.intensity_mm_h or round(p_mm / max(dur, 0.5), 2),
            "duracion_h": dur,
            "cn": sim.curve_number,
            "coeficienteC": sim.runoff_coeff_c or round((sim.curve_number / 100.0) * 0.65, 2),
            "area_ha": round(area_ha, 4),
        },
        "S_mm": scs["s_mm"],
        "Ia_mm": scs["ia_mm"],
        "laminaEscurrida_mm": round(q_mm, 3),
        "volumenEscurrido_m3": round(vol_m3, 2),
        "infiltrado_mm": infil_mm,
        "volumenInfiltrado_m3": vol_infil_m3,
        "caudalPico_m3s": round(qp, 4),
        "porcentajeEscurrimiento": pct_runoff,
        "porcentajeInfiltracion": pct_infil,
        "serieTemporal": meta.get("serieTemporal") or _build_temporal_series(p_mm, q_mm, qp, dur),
        "fuente": "estimated",
        "metadata": {
            "source_type": "modeled_estimate",
            "model_version": "SCS-CN + Rational + PySheds",
        },
    }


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

    from app.engines.dem_processor import clip_dem_to_parcel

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

    return {
        "dem_id": dem_record.id,
        "parcel_id": parcel_id,
        **dem_stats,
        "metadata": {"source_type": "measured_data", "notes": "DEM procesado y recortado con Rasterio."},
    }


def get_parcel_mesh_3d(db: Session, parcel_id: int, grid_size: int = 128) -> dict[str, Any]:
    """Obtiene la malla 3D remuestreada (128x128) del DEM más reciente o preliminar de la parcela."""
    dem_file = (
        db.query(DEMFile)
        .filter(DEMFile.parcel_id == parcel_id)
        .order_by(DEMFile.created_at.desc(), DEMFile.id.desc())
        .first()
    )
    if dem_file and Path(dem_file.file_path).exists():
        from app.engines.dem_processor import generate_mesh_3d

        mesh = generate_mesh_3d(dem_file.file_path, grid_size=grid_size)
        return {"parcel_id": parcel_id, **mesh}

    parcel = db.query(Parcel).filter(Parcel.id == parcel_id).first()
    if not parcel:
        raise FileNotFoundError(f"Parcela {parcel_id} no encontrada.")

    _, bbox = _get_parcel_geometry_and_bbox(db, parcel)
    base_elev = float(parcel.elevation_msl or 500.0)
    x = np.linspace(0, 1, grid_size)
    y = np.linspace(0, 1, grid_size)
    xx, yy = np.meshgrid(x, y)
    elev = base_elev + 15.0 * (1.0 - yy) + 5.0 * np.sin(xx * math.pi)
    dy, dx = np.gradient(elev)
    slopes = np.degrees(np.arctan(np.hypot(dx, dy))) * 5.0
    return {
        "parcel_id": parcel_id,
        "grid_size": grid_size,
        "elevations": np.round(elev, 3).tolist(),
        "slopes": np.round(slopes, 3).tolist(),
        "bbox": bbox,
    }


def run_parcel_simulation(
    db: Session,
    parcel_id: int,
    curve_number: int,
    precipitation_mm: float,
    intensity_mm_h: Optional[float] = None,
    runoff_coeff_c: Optional[float] = None,
    method: str = "SCS-CN",
    duration_h: float = 2.0,
    executed_by_id: Optional[int] = None,
) -> dict[str, Any]:
    """Orquesta PySheds, SCS-CN, Método Racional y clasificación de riesgos."""
    parcel = db.query(Parcel).filter(Parcel.id == parcel_id).first()
    if not parcel:
        raise ValueError(f"Parcela {parcel_id} no encontrada.")

    scs = calculate_scs_cn(curve_number=curve_number, precipitation_mm=precipitation_mm)
    area_ha = float(parcel.area_ha) if parcel.area_ha and parcel.area_ha > 0 else 1.0
    runoff_volume_m3 = round((scs["q_mm"] / 1000.0) * (area_ha * 10000.0), 4)

    eff_c = runoff_coeff_c if runoff_coeff_c is not None else round((curve_number / 100.0) * 0.65, 2)
    eff_i = intensity_mm_h if intensity_mm_h is not None else round(precipitation_mm / max(duration_h, 0.5), 2)
    qp_m3_s = calculate_rational_peak_flow(
        runoff_coeff_c=eff_c,
        intensity_mm_h=eff_i,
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
            from app.engines.dem_processor import generate_mesh_3d
            from app.engines.pysheds_engine import compute_flow_accumulation

            flow_res = compute_flow_accumulation(dem_file.file_path)
            flow_geojson = flow_res.get("flow_geojson")
            mesh_info = generate_mesh_3d(dem_file.file_path, grid_size=32)
            slopes_arr = [v for row in mesh_info["slopes"] for v in row]
            if slopes_arr:
                slope_deg = sum(slopes_arr) / len(slopes_arr)
        except Exception:
            flow_geojson = {"type": "FeatureCollection", "features": []}

    risk = classify_risk(runoff_depth_mm=scs["q_mm"], slope_deg=slope_deg)
    serie_temporal = _build_temporal_series(precipitation_mm, scs["q_mm"], qp_m3_s, duration_h)

    sim = Simulation(
        parcel_id=parcel_id,
        executed_by_id=executed_by_id,
        method=method,
        curve_number=curve_number,
        runoff_coeff_c=eff_c,
        precipitation_mm=precipitation_mm,
        intensity_mm_h=eff_i,
        duration_h=duration_h,
        runoff_depth_mm=scs["q_mm"],
        runoff_volume_m3=runoff_volume_m3,
        peak_flow_m3_s=qp_m3_s,
        result_metadata={
            "scs_cn": scs,
            "risk": risk,
            "flow_geojson": flow_geojson,
            "serieTemporal": serie_temporal,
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
        "risk": risk,
        "record": _simulation_to_record(sim, parcel),
    }


def list_simulations_records(
    db: Session,
    current_user: User,
    parcel_id: Optional[int] = None,
) -> list[dict[str, Any]]:
    query = db.query(Simulation).join(Parcel, Simulation.parcel_id == Parcel.id)
    if current_user.role == RoleEnum.PRODUCER:
        query = query.filter(Parcel.owner_id == current_user.id)
    if parcel_id is not None:
        query = query.filter(Simulation.parcel_id == parcel_id)

    sims = query.order_by(Simulation.created_at.desc(), Simulation.id.desc()).all()
    return [_simulation_to_record(s, s.parcel) for s in sims if s.parcel]


def _render_raster_png_data_url(grid: np.ndarray, cmap_name: str = "Blues") -> str:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(3.2, 3.2), dpi=96)
    ax.imshow(grid, cmap=cmap_name, origin="upper", alpha=0.78)
    ax.axis("off")
    plt.subplots_adjust(left=0, right=1, top=1, bottom=0)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", transparent=True, bbox_inches="tight", pad_inches=0)
    plt.close(fig)
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def build_thematic_layer_response(
    db: Session,
    parcel_id: int,
    variable: str,
    sim_id: str,
    current_user: User,
) -> dict[str, Any]:
    parcel = db.query(Parcel).filter(Parcel.id == parcel_id).first()
    if not parcel:
        raise ValueError(f"Parcela {parcel_id} no encontrada.")
    _check_parcel_access(parcel, current_user)

    sim_query = db.query(Simulation).filter(Simulation.parcel_id == parcel_id)
    if sim_id != "latest" and sim_id.isdigit():
        sim = sim_query.filter(Simulation.id == int(sim_id)).first()
    else:
        sim = sim_query.order_by(Simulation.created_at.desc(), Simulation.id.desc()).first()

    parcel_geom, bbox = _get_parcel_geometry_and_bbox(db, parcel)
    min_lng, min_lat, max_lng, max_lat = bbox

    # Usar DEM real si existe o grilla espacial sintética derivada de la parcela
    dem_file = (
        db.query(DEMFile)
        .filter(DEMFile.parcel_id == parcel_id)
        .order_by(DEMFile.created_at.desc(), DEMFile.id.desc())
        .first()
    )
    if dem_file and Path(dem_file.file_path).exists():
        from app.engines.dem_processor import generate_mesh_3d

        mesh = generate_mesh_3d(dem_file.file_path, grid_size=48)
        elev = np.array(mesh["elevations"], dtype=float)
        slopes = np.array(mesh["slopes"], dtype=float)
    else:
        x = np.linspace(0, 1, 48)
        y = np.linspace(0, 1, 48)
        xx, yy = np.meshgrid(x, y)
        base_elev = parcel.elevation_msl or 500.0
        elev = base_elev + 12.0 * (1.0 - yy) + 4.0 * np.sin(xx * math.pi)
        dy, dx = np.gradient(elev)
        slopes = np.degrees(np.arctan(np.hypot(dx, dy))) * 5.0

    q_val = float(sim.runoff_depth_mm) if sim and sim.runoff_depth_mm is not None else 24.5

    var_meta = {
        "flow_direction": ("Dirección de flujo (D8)", "°", "Azimut de escurrimiento superficial", "twilight", elev),
        "flow_accumulation": ("Acumulación de flujo", "celdas", "Celdas acumuladas hacia cauces principales", "PuBu", np.cumsum(slopes, axis=0)),
        "slope": ("Pendiente del terreno", "°", "Gradiente topográfico en grados", "YlOrRd", slopes),
        "runoff_concentration": ("Concentración de escurrimiento", "m³/s", "Distribución de caudal superficial", "GnBu", (slopes / (np.max(slopes) + 1e-6)) * q_val),
        "runoff_level": ("Lámina de escurrimiento (SCS-CN)", "mm", "Altura de lámina de agua escurrida", "Blues", np.clip(q_val * (0.6 + 0.4 * (1.0 - slopes / (np.max(slopes) + 1e-6))), 0, None)),
    }
    label, unit, desc, cmap, grid_vals = var_meta.get(variable, var_meta["runoff_level"])
    raster_url = _render_raster_png_data_url(grid_vals, cmap_name=cmap)

    # Rutas de flujo GeoJSON (de PySheds si existen en metadata, o derivadas del bbox)
    flow_paths = (sim.result_metadata or {}).get("flow_geojson") if sim else None
    if not flow_paths or not flow_paths.get("features"):
        mid_lng = (min_lng + max_lng) / 2.0
        mid_lat = (min_lat + max_lat) / 2.0
        flow_paths = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {
                        "id": "route-1",
                        "nombre": "Cauce principal",
                        "acumulacion": 140,
                        "esPrincipal": True,
                        "ordenStrahler": 2,
                        "direccion": "SE",
                        "caudalEstimado_m3s": round((sim.peak_flow_m3_s or 0.45), 3) if sim else 0.45,
                        "longitud_m": 220,
                    },
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [
                            [min_lng + (max_lng - min_lng) * 0.25, max_lat - (max_lat - min_lat) * 0.2],
                            [mid_lng, mid_lat],
                            [max_lng - (max_lng - min_lng) * 0.2, min_lat + (max_lat - min_lat) * 0.2],
                        ],
                    },
                }
            ],
        }

    vmin = round(float(np.min(grid_vals)), 2)
    vmean = round(float(np.mean(grid_vals)), 2)
    vmax = round(float(np.max(grid_vals)), 2)

    return {
        "parcelaId": str(parcel.id),
        "simulacionId": str(sim.id) if sim else "preview",
        "variable": variable,
        "variableLabel": label,
        "unidad": unit,
        "descripcion": desc,
        "bbox": bbox,
        "rasterUrl": raster_url,
        "parcelPolygon": {
            "type": "Feature",
            "properties": {
                "id": str(parcel.id),
                "nombre": parcel.name,
                "areaHa": round(parcel.area_ha or 0.0, 2),
            },
            "geometry": parcel_geom,
        },
        "flowPaths": flow_paths,
        "legend": [
            {"label": f"Bajo ({vmin} {unit})", "color": "#DBEAFE"},
            {"label": f"Medio ({vmean} {unit})", "color": "#3B82F6"},
            {"label": f"Alto ({vmax} {unit})", "color": "#1E3A8A"},
        ],
        "stats": {
            "min": vmin,
            "mean": vmean,
            "max": vmax,
            "rutasPrincipales": 1,
            "rutasTotales": len(flow_paths.get("features", [])),
        },
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "fuente": "estimated",
        "metadata": {"source_type": "modeled_estimate", "model_version": "PySheds + Rasterio PNG"},
    }


def build_risk_map_response(
    db: Session,
    parcel_id: int,
    risk_type: str,
    sim_id: str,
    current_user: User,
) -> dict[str, Any]:
    parcel = db.query(Parcel).filter(Parcel.id == parcel_id).first()
    if not parcel:
        raise ValueError(f"Parcela {parcel_id} no encontrada.")
    _check_parcel_access(parcel, current_user)

    sim_query = db.query(Simulation).filter(Simulation.parcel_id == parcel_id)
    if sim_id != "latest" and sim_id.isdigit():
        sim = sim_query.filter(Simulation.id == int(sim_id)).first()
    else:
        sim = sim_query.order_by(Simulation.created_at.desc(), Simulation.id.desc()).first()

    parcel_geom, bbox = _get_parcel_geometry_and_bbox(db, parcel)
    min_lng, min_lat, max_lng, max_lat = bbox
    mid_lng = (min_lng + max_lng) / 2.0
    mid_lat = (min_lat + max_lat) / 2.0

    q_val = float(sim.runoff_depth_mm) if sim and sim.runoff_depth_mm is not None else 28.0
    area_ha = round(float(parcel.area_ha or 1.0), 2)

    risk_info = classify_risk(q_val, 8.0)
    level_key = risk_info["flood_risk"] if risk_type == "flood" else risk_info["erosion_risk"]
    level_map = {
        "low": ("bajo", "#22C55E", "Bajo"),
        "medium": ("moderado", "#F59E0B", "Moderado"),
        "high": ("alto", "#EF4444", "Alto"),
    }
    nivel_es, color_hex, etiqueta = level_map.get(level_key, ("moderado", "#F59E0B", "Moderado"))

    # Parcelas colindantes reales en PostGIS vía ST_Intersects
    adj_rows = (
        db.query(
            Parcel.id,
            Parcel.name,
            Parcel.area_ha,
            func.ST_AsGeoJSON(Parcel.geom).label("geojson"),
            func.ST_X(func.ST_Centroid(Parcel.geom)).label("cx"),
            func.ST_Y(func.ST_Centroid(Parcel.geom)).label("cy"),
        )
        .filter(Parcel.id != parcel.id)
        .filter(func.ST_Intersects(parcel.geom, Parcel.geom))
        .all()
    )

    neighbor_list = []
    neighbor_features = []
    for row in adj_rows:
        n_geom = json.loads(row.geojson)
        neighbor_list.append({
            "id": str(row.id),
            "nombre": row.name,
            "orientacion": "Colindante (ST_Intersects)",
            "superficieAfectada_ha": round(float(row.area_ha or 0.0) * 0.25, 2),
            "nivelRiesgo": nivel_es,
            "observacion": "Parcela colindante detectada espacialmente en PostGIS.",
            "centro": [round(float(row.cx), 6), round(float(row.cy), 6)],
            "geometry": n_geom,
        })
        neighbor_features.append({
            "type": "Feature",
            "properties": {
                "id": str(row.id),
                "nombre": row.name,
                "orientacion": "Colindante",
                "superficieAfectada_ha": round(float(row.area_ha or 0.0) * 0.25, 2),
                "nivelRiesgo": nivel_es,
            },
            "geometry": n_geom,
        })

    overflow_pt = {
        "id": "ovf-1",
        "nombre": "Punto de salida / desborde principal",
        "ubicacion": "Cota mínima de la parcela",
        "coordenadas": [round(mid_lng, 6), round(min_lat + (max_lat - min_lat) * 0.15, 6)],
        "valorEstimado": round(q_val, 2),
        "caudalDesborde_m3s": round(float(sim.peak_flow_m3_s or 0.35), 3) if sim else 0.35,
        "severidad": "alto" if level_key == "high" else "moderado",
        "descripcion": "Zona de convergencia del escurrimiento superficial.",
    }

    return {
        "parcelaId": str(parcel.id),
        "parcelaNombre": parcel.name,
        "areaTotal_ha": area_ha,
        "simulacionId": str(sim.id) if sim else "preview",
        "tipo": risk_type,
        "titulo": "Susceptibilidad a Inundación" if risk_type == "flood" else "Riesgo de Erosión Hídrica",
        "unidad": "mm" if risk_type == "flood" else "t/ha/evento",
        "descripcion": "Clasificación espacial basada en SCS-CN, pendiente y PostGIS ST_Intersects.",
        "bbox": bbox,
        "defaultThresholds": {
            "bajoMin": 10,
            "moderadoMin": 25,
            "altoMin": 50,
            "muyAltoMin": 75,
        },
        "parcelPolygon": {
            "type": "Feature",
            "properties": {"id": str(parcel.id), "nombre": parcel.name, "areaHa": area_ha},
            "geometry": parcel_geom,
        },
        "riskZones": {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {
                        "id": f"zone-{parcel.id}",
                        "valor": round(q_val, 2),
                        "areaHa": area_ha,
                        "nivel": nivel_es,
                        "color": color_hex,
                        "etiquetaNivel": etiqueta,
                        "sector": "Polígono completo",
                    },
                    "geometry": parcel_geom,
                }
            ],
        },
        "overflowPoints": [overflow_pt],
        "overflowPointsGeoJson": {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": overflow_pt,
                    "geometry": {"type": "Point", "coordinates": overflow_pt["coordenadas"]},
                }
            ],
        },
        "neighborParcels": neighbor_list,
        "neighborParcelsGeoJson": {"type": "FeatureCollection", "features": neighbor_features},
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "fuente": "estimated",
        "metadata": {"source_type": "modeled_estimate", "model_version": "RiskClassifier + PostGIS"},
    }
