"""Motor de hidrología espacial con PySheds (Dev 2)."""

from typing import Any

import numpy as np
from pysheds.grid import Grid


def compute_flow_accumulation(dem_path: str) -> dict[str, Any]:
    """Relleno de depresiones, dirección de flujo y acumulación de flujo con PySheds."""
    grid = Grid.from_raster(dem_path)
    dem = grid.read_raster(dem_path)

    pit_filled = grid.fill_pits(dem)
    flooded = grid.fill_depressions(pit_filled)
    inflated = grid.resolve_flats(flooded)

    fdir = grid.flowdir(inflated)
    acc = grid.accumulation(fdir)

    acc_arr = np.asarray(acc, dtype=float)
    valid_acc = acc_arr[~np.isnan(acc_arr)]
    max_acc = float(np.max(valid_acc)) if valid_acc.size else 0.0
    mean_acc = float(np.mean(valid_acc)) if valid_acc.size else 0.0

    threshold = max(10.0, max_acc * 0.1)
    try:
        branches = grid.extract_river_network(fdir, acc > threshold)
        flow_geojson = (
            branches
            if isinstance(branches, dict)
            else {"type": "FeatureCollection", "features": []}
        )
    except Exception:
        flow_geojson = {"type": "FeatureCollection", "features": []}

    return {
        "max_accumulation": round(max_acc, 2),
        "mean_accumulation": round(mean_acc, 2),
        "stream_threshold": round(threshold, 2),
        "stream_segments_count": len(flow_geojson.get("features", [])),
        "flow_geojson": flow_geojson,
    }
