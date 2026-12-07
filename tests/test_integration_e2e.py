import io
import os
import tempfile
import numpy as np
import pytest
import rasterio
from fastapi.testclient import TestClient
from rasterio.transform import from_origin

from app.core.config import settings
from app.core.database import init_db
from app.main import app


@pytest.fixture(scope="module")
def api_client():
    if settings.DATABASE_URL.startswith("sqlite:///"):
        db_file = settings.DATABASE_URL.replace("sqlite:///", "", 1)
        if db_file != ":memory:" and os.path.exists(db_file):
            os.remove(db_file)
    init_db()
    with TestClient(app) as client:
        yield client


def test_full_end_to_end_hydrology_flow(api_client: TestClient):
    # 1. Login como administrador semilla
    login_resp = api_client.post(
        "/api/v1/auth/login",
        json={"email": settings.FIRST_SUPERUSER_EMAIL, "password": settings.FIRST_SUPERUSER_PASSWORD},
    )
    assert login_resp.status_code == 200, login_resp.text
    token = login_resp.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    me_resp = api_client.get("/api/v1/auth/me", headers=headers)
    assert me_resp.status_code == 200
    assert me_resp.json()["role"] == "admin"

    # 2. Crear parcela agrícola con ST_Area
    parcel_payload = {
        "name": "Parcela Integración Lote A",
        "description": "Terreno agrícola de prueba E2E",
        "geojson_geometry": {
            "type": "Polygon",
            "coordinates": [[
                [-93.1250, 16.7550],
                [-93.1180, 16.7565],
                [-93.1165, 16.7505],
                [-93.1240, 16.7490],
                [-93.1250, 16.7550],
            ]],
        },
    }
    p_resp = api_client.post("/api/v1/parcels/", json=parcel_payload, headers=headers)
    assert p_resp.status_code == 201, p_resp.text
    parcel = p_resp.json()
    parcel_id = parcel["id"]
    assert parcel["area_ha"] > 40.0

    # 3. Registrar suelo/cultivo
    sc_resp = api_client.post(
        f"/api/v1/parcels/{parcel_id}/soil-crop",
        json={
            "soil_texture": "franco",
            "infiltration_rate_mm_h": 18.0,
            "crop_type": "maiz",
            "agricultural_practice": "curvas de nivel",
        },
        headers=headers,
    )
    assert sc_resp.status_code == 201, sc_resp.text
    assert 30 <= sc_resp.json()["curve_number"] <= 100

    # 4. Registrar estación y evento de lluvia
    st_resp = api_client.post(
        "/api/v1/rainfall/stations",
        json={"name": "Estación Prueba", "code": "EST-E2E-01", "longitude": -93.121, "latitude": 16.752},
        headers=headers,
    )
    assert st_resp.status_code == 201, st_resp.text
    station_id = st_resp.json()["id"]

    ev_resp = api_client.post(
        "/api/v1/rainfall/events",
        json={
            "station_id": station_id,
            "recorded_at": "2026-11-20T15:00:00Z",
            "precipitation_mm": 72.5,
            "intensity_mm_h": 36.25,
            "duration_min": 120.0,
            "scenario_tag": "media",
        },
        headers=headers,
    )
    assert ev_resp.status_code == 201, ev_resp.text
    event_id = ev_resp.json()["id"]

    # 5. Subir DEM GeoTIFF y recortar al polígono (Dev 2)
    arr = np.linspace(510, 590, 48 * 48, dtype=np.float32).reshape(48, 48)
    transform = from_origin(-93.128, 16.758, 0.00025, 0.00025)
    with tempfile.NamedTemporaryFile(suffix=".tif", delete=False) as tmp_tif:
        tif_path = tmp_tif.name
    try:
        with rasterio.open(
            tif_path,
            "w",
            driver="GTiff",
            height=48,
            width=48,
            count=1,
            dtype="float32",
            crs="EPSG:4326",
            transform=transform,
        ) as dst:
            dst.write(arr, 1)

        with open(tif_path, "rb") as fh:
            dem_resp = api_client.post(
                f"/api/v1/simulations/dem/upload/{parcel_id}",
                files={"file": ("dem_test.tif", fh, "image/tiff")},
                headers=headers,
            )
    finally:
        if os.path.exists(tif_path):
            os.remove(tif_path)

    assert dem_resp.status_code == 200, dem_resp.text
    assert dem_resp.json()["parcel_id"] == parcel_id
    assert dem_resp.json()["mean_slope_deg"] < 30.0

    # 6. Malla 3D (ambos endpoints: mesh-3d y DemGridData para Frontend)
    mesh_resp = api_client.get(f"/api/v1/simulations/dem/{parcel_id}/mesh-3d", headers=headers)
    assert mesh_resp.status_code == 200
    assert len(mesh_resp.json()["elevations"]) == 128

    grid_resp = api_client.get(f"/api/v1/simulations/dem/{parcel_id}", headers=headers)
    assert grid_resp.status_code == 200
    grid = grid_resp.json()
    assert grid["resolution"] == "128x128"
    assert len(grid["elevation_grid"]) == 128
    assert len(grid["slope_grid"]) == 128
    assert len(grid["depression_mask"]) == 128

    # 7. Simulación hidrológica completa (payload formato Frontend)
    sim_resp = api_client.post(
        "/api/v1/simulations/run",
        json={
            "parcel_id": parcel_id,
            "rainfall_event_id": event_id,
            "custom_rain": {"precipitation_mm": 72.5, "intensity_mm_h": 36.25, "duration_hours": 2.0},
            "method": "AMBOS",
            "curve_number_override": 74,
        },
        headers=headers,
    )
    assert sim_resp.status_code == 200, sim_resp.text
    sim = sim_resp.json()
    assert sim["runoff_depth_q_mm"] > 0
    assert sim["scs_cn"]["cn"] == 74
    assert sim["rational"]["peak_flow_qp_m3_s"] > 0
    assert "levels" in sim["risk_zones"]
    sim_id = sim["id"]

    # 8. Comparativa de escenarios (GET Frontend + POST Reportes)
    cmp_get = api_client.get(f"/api/v1/simulations/compare?parcel_id={parcel_id}", headers=headers)
    assert cmp_get.status_code == 200
    assert len(cmp_get.json()) == 3

    cmp_post = api_client.post(
        "/api/v1/reports/compare",
        json={"parcel_id": parcel_id, "simulation_ids": [sim_id]},
        headers=headers,
    )
    assert cmp_post.status_code == 200
    assert cmp_post.json()["scenarios_count"] == 1

    # 9. Exportación PDF y Excel
    pdf_resp = api_client.post(
        "/api/v1/reports/export",
        json={"parcel_id": parcel_id, "simulation_ids": [sim_id], "format": "pdf"},
        headers=headers,
    )
    assert pdf_resp.status_code == 200
    assert pdf_resp.content[:4] == b"%PDF"

    xlsx_resp = api_client.post(
        "/api/v1/reports/export",
        json={"parcel_id": parcel_id, "simulation_ids": [sim_id], "format": "xlsx"},
        headers=headers,
    )
    assert xlsx_resp.status_code == 200
    assert xlsx_resp.content[:2] == b"PK"
