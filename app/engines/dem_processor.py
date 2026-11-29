"""Procesamiento de Modelos Digitales de Elevación (DEM) con Rasterio y NumPy (Dev 2)."""

from pathlib import Path
from typing import Any, Optional

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.mask import mask


def _compute_slope_deg(elevation: np.ndarray, res_x: float, res_y: float) -> np.ndarray:
    """Calcula la pendiente en grados a partir de un arreglo 2D de elevaciones."""
    if elevation.shape[0] < 2 or elevation.shape[1] < 2:
        return np.zeros_like(elevation, dtype=float)
    dy, dx = np.gradient(elevation.astype(float), res_y, res_x)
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
        out_image, out_transform = mask(src, geometries, crop=True, filled=True)
        out_meta = src.meta.copy()
        nodata = src.nodata
        crs_str = str(src.crs) if src.crs else None
        res_x, res_y = abs(src.res[0]), abs(src.res[1])

    band = out_image[0].astype(float)
    if nodata is not None:
        valid_mask = band != float(nodata)
    else:
        valid_mask = ~np.isnan(band)

    if not np.any(valid_mask):
        raise ValueError("El recorte del DEM no contiene celdas válidas dentro del polígono.")

    fill_val = float(np.mean(band[valid_mask]))
    clean_band = np.where(valid_mask, band, fill_val)
    slopes = _compute_slope_deg(clean_band, res_x, res_y)

    if output_path:
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        out_meta.update(
            {
                "driver": "GTiff",
                "height": out_image.shape[1],
                "width": out_image.shape[2],
                "transform": out_transform,
            }
        )
        with rasterio.open(output_path, "w", **out_meta) as dest:
            dest.write(out_image)

    height, width = out_image.shape[1], out_image.shape[2]
    minx, maxy = out_transform.c, out_transform.f
    maxx = minx + width * out_transform.a
    miny = maxy + height * out_transform.e

    return {
        "clipped_path": output_path or dem_path,
        "crs": crs_str,
        "resolution_m": round(float((res_x + res_y) / 2.0), 4),
        "bbox": [round(minx, 6), round(miny, 6), round(maxx, 6), round(maxy, 6)],
        "width": int(width),
        "height": int(height),
        "min_elevation_m": round(float(np.min(band[valid_mask])), 3),
        "max_elevation_m": round(float(np.max(band[valid_mask])), 3),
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
        res_x = (bounds.right - bounds.left) / grid_size
        res_y = (bounds.top - bounds.bottom) / grid_size

    if nodata is not None:
        valid_mask = data != float(nodata)
    else:
        valid_mask = ~np.isnan(data)

    fill_val = float(np.mean(data[valid_mask])) if np.any(valid_mask) else 0.0
    clean_data = np.where(valid_mask, data, fill_val)
    slopes = _compute_slope_deg(clean_data, max(res_x, 1e-6), max(res_y, 1e-6))

    return {
        "grid_size": grid_size,
        "elevations": np.round(clean_data, 3).tolist(),
        "slopes": np.round(slopes, 3).tolist(),
        "bbox": [
            round(float(bounds.left), 6),
            round(float(bounds.bottom), 6),
            round(float(bounds.right), 6),
            round(float(bounds.top), 6),
        ],
    }
