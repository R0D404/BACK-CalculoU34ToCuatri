"""Procesamiento de Modelos Digitales de Elevación (DEM) con Rasterio y NumPy (Dev 2)."""


def clip_dem_to_parcel(dem_path: str, parcel_geojson: dict) -> dict:
    """Recorta el archivo DEM al polígono de la parcela y calcula pendientes."""
    raise NotImplementedError("Por implementar (Dev 2)")


def generate_mesh_3d(dem_path: str, grid_size: int = 128) -> dict:
    """Genera una malla 3D remuestreada (128x128 nodos en JSON ligero)."""
    raise NotImplementedError("Por implementar (Dev 2)")
