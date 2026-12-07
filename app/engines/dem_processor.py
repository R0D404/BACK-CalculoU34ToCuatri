"""Procesamiento de Modelos Digitales de Elevación (DEM) con Rasterio y NumPy (Dev 2)."""

import math
from pathlib import Path
from typing import Any, Optional

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.mask import mask


def _meters_per_degree(lat_deg: float) -> tuple[float, float]:
    """Convierte grados decimales a metros aproximados según la latitud media."""
    lat_rad = math.radians(max(-89.9, min(89.9, lat_deg)))
    m_per_deg_lat = 111132.92 - 559.82 * math.cos(2 * lat_rad)
    m_per_deg_lon = max(1.0, 111412.84 * math.cos(lat_rad))
    return m_per_deg_lon, m_per_deg_lat


def _resolve_metric_step(src_crs: Any, res_x: float, res_y: float, center_lat: float) -> tuple[float, float]:
    """Devuelve el tamaño de píxel en metros para el cálculo físico de pendientes."""
    is_geo = bool(src_crs and getattr(src_crs, "is_geographic", False))
    if not is_geo and res_x < 0.5 and abs(center_lat) <= 90.0:
        is_geo = True
    if is_geo:
        mx, my = _meters_per_degree(center_lat)
        return max(res_x * mx, 1e-3), max(res_y * my, 1e-3)
    return max(res_x, 1e-3), max(res_y, 1e-3)


def _compute_slope_deg(elevation: np.ndarray, res_x_m: float, res_y_m: float) -> np.ndarray:
    """Calcula la pendiente en grados a partir de un arreglo 2D de elevaciones y paso métrico."""
    if elevation.shape[0] < 2 or elevation.shape[1] < 2:
        return np.zeros_like(elevation, dtype=float)
    dy, dx = np.gradient(elevation.astype(float), res_y_m, res_x_m)
    slope_rad = np.arctan(np.hypot(dx, dy))
    return np.degrees(slope_rad)


def _extract_geometries(parcel_geojson: dict[str, Any]) -> list[dict[str, Any]]:
    """Extrae la lista de geometrías GeoJSON desde Feature, FeatureCollection o Geometry."""
    gtype = parcel_geojson.get("type")
    if gtype == "FeatureCollection":
        return [f["geometry"] for f in parcel_geojson.get("features", []) if f.get("geometry")]
    if gtype == "Feature":
        geom = parcel_geojson.get("geometry")
        return [geom] if geom else []
    return [parcel_geojson]


def clip_dem_to_parcel(
    dem_path: str,
    parcel_geojson: dict[str, Any],
    output_path: Optional[str] = None,
) -> dict[str, Any]:
    """Recorta el archivo DEM al polígono de la parcela y calcula pendientes."""
    geometries = _extract_geometries(parcel_geojson)
    if not geometries:
        raise ValueError("El GeoJSON de la parcela no contiene geometrías válidas.")

    with rasterio.open(dem_path) as src:
        out_masked, out_transform = mask(src, geometries, crop=True, filled=False)
        out_meta = src.meta.copy()
        nodata = src.nodata
        crs_obj = src.crs
        crs_str = str(crs_obj) if crs_obj else None
        raw_res_x, raw_res_y = abs(src.res[0]), abs(src.res[1])

    band_ma = out_masked[0].astype(float)
    valid_mask = ~np.ma.getmaskarray(band_ma)
    if nodata is not None:
        valid_mask = valid_mask & (band_ma.data != float(nodata))
    valid_mask = valid_mask & ~np.isnan(band_ma.data)

    if not np.any(valid_mask):
        raise ValueError("El recorte del DEM no contiene celdas válidas dentro del polígono.")

    valid_vals = band_ma.data[valid_mask]
    fill_val = float(np.mean(valid_vals))
    clean_band = np.where(valid_mask, band_ma.data, fill_val)

    height, width = clean_band.shape
    minx, maxy = out_transform.c, out_transform.f
    maxx = minx + width * out_transform.a
    miny = maxy + height * out_transform.e
    center_lat = (miny + maxy) / 2.0

    res_x_m, res_y_m = _resolve_metric_step(crs_obj, raw_res_x, raw_res_y, center_lat)
    slopes = _compute_slope_deg(clean_band, res_x_m, res_y_m)

    if output_path:
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        out_nodata = float(nodata) if nodata is not None else -9999.0
        write_band = np.where(valid_mask, band_ma.data, out_nodata).astype("float32")
        out_meta.update(
            {
                "driver": "GTiff",
                "height": height,
                "width": width,
                "transform": out_transform,
                "dtype": "float32",
                "nodata": out_nodata,
            }
        )
        with rasterio.open(output_path, "w", **out_meta) as dest:
            dest.write(write_band, 1)

    return {
        "clipped_path": output_path or dem_path,
        "crs": crs_str,
        "resolution_m": round(float((res_x_m + res_y_m) / 2.0), 4),
        "bbox": [round(minx, 6), round(miny, 6), round(maxx, 6), round(maxy, 6)],
        "width": int(width),
        "height": int(height),
        "min_elevation_m": round(float(np.min(valid_vals)), 3),
        "max_elevation_m": round(float(np.max(valid_vals)), 3),
        "mean_elevation_m": round(fill_val, 3),
        "mean_slope_deg": round(float(np.mean(slopes[valid_mask])), 3),
        "max_slope_deg": round(float(np.max(slopes[valid_mask])), 3),
    }


def generate_mesh_3d(dem_path: str, grid_size: int = 128) -> dict[str, Any]:
    """Genera una malla 3D remuestreada (128x128 nodos en JSON ligero)."""
    if grid_size <= 1:
        raise ValueError("grid_size debe ser mayor que 1.")

    with rasterio.open(dem_path) as src:
        data = src.read(
            1,
            out_shape=(grid_size, grid_size),
            resampling=Resampling.bilinear,
        ).astype(float)
        nodata = src.nodata
        bounds = src.bounds
        crs_obj = src.crs
        raw_res_x = (bounds.right - bounds.left) / grid_size
        raw_res_y = (bounds.top - bounds.bottom) / grid_size

    if nodata is not None:
        valid_mask = data != float(nodata)
    else:
        valid_mask = ~np.isnan(data)

    valid_vals = data[valid_mask]
    fill_val = float(np.mean(valid_vals)) if valid_vals.size else 0.0
    clean_data = np.where(valid_mask, data, fill_val)
    center_lat = (float(bounds.bottom) + float(bounds.top)) / 2.0
    res_x_m, res_y_m = _resolve_metric_step(crs_obj, raw_res_x, raw_res_y, center_lat)
    slopes = _compute_slope_deg(clean_data, res_x_m, res_y_m)

    min_elev = float(np.min(clean_data))
    max_elev = float(np.max(clean_data))
    depressions = (clean_data < (fill_val - (max_elev - min_elev) * 0.15)) & (slopes < 3.0)

    return {
        "grid_size": grid_size,
        "elevations": np.round(clean_data, 3).tolist(),
        "slopes": np.round(slopes, 3).tolist(),
        "depressions": depressions.tolist(),
        "min_elevation": round(min_elev, 3),
        "max_elevation": round(max_elev, 3),
        "bbox": [
            round(float(bounds.left), 6),
            round(float(bounds.bottom), 6),
            round(float(bounds.right), 6),
            round(float(bounds.top), 6),
        ],
    }


def generate_synthetic_mesh_3d(
    parcel_geojson: dict[str, Any],
    grid_size: int = 128,
    base_elevation: float = 530.0,
) -> dict[str, Any]:
    """Genera una malla 3D preliminar (128x128) sobre el bounding box del polígono cuando aún no hay DEM GeoTIFF."""
    geometries = _extract_geometries(parcel_geojson)
    if not geometries or not geometries[0].get("coordinates"):
        minx, miny, maxx, maxy = -93.125, 16.749, -93.1165, 16.7565
    else:
        ring = geometries[0]["coordinates"][0]
        xs = [float(pt[0]) for pt in ring]
        ys = [float(pt[1]) for pt in ring]
        minx, maxx = min(xs), max(xs)
        miny, maxy = min(ys), max(ys)

    y_idx, x_idx = np.mgrid[0:grid_size, 0:grid_size]
    nx = x_idx / float(grid_size) - 0.5
    ny = y_idx / float(grid_size) - 0.5

    hill = np.exp(-(nx**2 * 8.0 + ny**2 * 8.0)) * 28.0
    valley = -np.cos(nx * math.pi * 2.0) * 14.0
    main_slope = ny * 55.0
    elevations = base_elevation + main_slope + hill + valley

    center_lat = (miny + maxy) / 2.0
    raw_res_x = max((maxx - minx) / grid_size, 1e-5)
    raw_res_y = max((maxy - miny) / grid_size, 1e-5)
    res_x_m, res_y_m = _resolve_metric_step(None, raw_res_x, raw_res_y, center_lat)
    slopes = _compute_slope_deg(elevations, res_x_m, res_y_m)

    mean_elev = float(np.mean(elevations))
    depressions = (elevations < (mean_elev - 10.0)) & (slopes < 4.0)

    return {
        "grid_size": grid_size,
        "elevations": np.round(elevations, 2).tolist(),
        "slopes": np.round(slopes, 2).tolist(),
        "depressions": depressions.tolist(),
        "min_elevation": round(float(np.min(elevations)), 2),
        "max_elevation": round(float(np.max(elevations)), 2),
        "bbox": [round(minx, 6), round(miny, 6), round(maxx, 6), round(maxy, 6)],
    }
