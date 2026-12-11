from typing import Any, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import ALL_ROLES, RoleEnum, require_roles
from app.models.parcel import Parcel
from app.models.user import User
from app.schemas.simulation import SimulationOut, SimulationRequest, TerrainMesh3D
from app.services.simulation_service import (
    build_risk_map_response,
    build_thematic_layer_response,
    get_parcel_mesh_3d,
    list_simulations_records,
    run_parcel_simulation,
    save_and_clip_dem,
)

router = APIRouter()


@router.post(
    "/dem/upload/{parcel_id}",
    dependencies=[Depends(require_roles(RoleEnum.ADMIN, RoleEnum.ANALYST))],
    summary="Importar archivo DEM y recortar al polígono de la parcela",
)
async def upload_dem(
    parcel_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    """RF-02: Importación de modelos DEM y recorte espacial."""
    content = await file.read()
    if not content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Archivo DEM vacío.")
    try:
        return save_and_clip_dem(
            db=db,
            parcel_id=parcel_id,
            filename=file.filename or "dem.tif",
            content=content,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get(
    "/dem/{parcel_id}/mesh-3d",
    response_model=TerrainMesh3D,
    summary="Obtener malla 3D (128x128)",
)
def get_terrain_mesh_3d(
    parcel_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*ALL_ROLES)),
):
    """RF-02: Generación de malla 3D remuestreada (128x128 nodos en JSON ligero)."""
    parcel = db.query(Parcel).filter(Parcel.id == parcel_id).first()
    if not parcel:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Parcela no encontrada")
    if current_user.role == RoleEnum.PRODUCER and parcel.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Sin acceso a esta parcela")
    try:
        return get_parcel_mesh_3d(db=db, parcel_id=parcel_id, grid_size=128)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post(
    "/run",
    response_model=SimulationOut,
    dependencies=[Depends(require_roles(RoleEnum.ADMIN, RoleEnum.ANALYST))],
    summary="Ejecutar simulación hidrológica (PySheds + SCS-CN + Racional)",
)
def run_simulation(
    sim_in: SimulationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(RoleEnum.ADMIN, RoleEnum.ANALYST)),
):
    """RF-05, RF-06, RF-07, RF-08: Pipeline hidrológico completo y mapa de riesgos."""
    try:
        return run_parcel_simulation(
            db=db,
            parcel_id=sim_in.parcel_id,
            curve_number=sim_in.curve_number,
            precipitation_mm=sim_in.precipitation_mm,
            intensity_mm_h=sim_in.intensity_mm_h,
            runoff_coeff_c=sim_in.runoff_coeff_c,
            executed_by_id=current_user.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get(
    "",
    summary="Listar historial de simulaciones hidrológicas",
)
def list_simulations(
    parcelaId: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*ALL_ROLES)),
):
    return list_simulations_records(db=db, current_user=current_user, parcel_id=parcelaId)


@router.get(
    "/history",
    summary="Historial resumido de simulaciones (Comparativas)",
)
def list_simulations_history(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*ALL_ROLES)),
):
    records = list_simulations_records(db=db, current_user=current_user)
    return [
        {
            "id": r["id"],
            "fecha": r["fecha"],
            "parcelaId": r["parcelaId"],
            "parcelaNombre": r["parcelaNombre"],
            "escenarioId": f"sim-{r['id']}",
            "escenarioNombre": f"Lluvia {r['parametros']['precipitacion_mm']} mm",
            "precipitacion_mm": r["parametros"]["precipitacion_mm"],
            "duracion_h": r["parametros"]["duracion_h"],
            "intensidad_mmh": r["parametros"]["intensidad_mmh"],
            "metodo": r["parametros"]["metodo"],
            "usuario": r["usuario"],
            "laminaEscurrida_mm": r["laminaEscurrida_mm"],
            "volumenEscurrido_m3": r["volumenEscurrido_m3"],
            "fuente": "estimado",
        }
        for r in records
    ]


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="Ejecutar simulación hidrológica desde Frontend",
)
def create_simulation_from_frontend(
    payload: dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(RoleEnum.ADMIN, RoleEnum.ANALYST)),
):
    try:
        parcel_id = int(payload["parcelaId"])
        res = run_parcel_simulation(
            db=db,
            parcel_id=parcel_id,
            curve_number=int(payload.get("cn", 78)),
            precipitation_mm=float(payload["precipitacion_mm"]),
            intensity_mm_h=float(payload["intensidad_mmh"]) if payload.get("intensidad_mmh") is not None else None,
            runoff_coeff_c=float(payload["coeficienteC"]) if payload.get("coeficienteC") is not None else None,
            method=str(payload.get("metodo", "SCS-CN")),
            duration_h=float(payload.get("duracion_h", 2.0)),
            executed_by_id=current_user.id,
        )
        return res["record"]
    except KeyError as exc:
        raise HTTPException(status_code=400, detail=f"Falta parámetro requerido: {exc}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get(
    "/{sim_id}/layers",
    summary="Obtener capas temáticas (PNG + BBox + GeoJSON rutas)",
)
def get_thematic_layers(
    sim_id: str,
    parcelaId: int = Query(...),
    variable: str = Query("runoff_level"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*ALL_ROLES)),
):
    try:
        return build_thematic_layer_response(
            db=db,
            parcel_id=parcelaId,
            variable=variable,
            sim_id=sim_id,
            current_user=current_user,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get(
    "/{sim_id}/risk",
    summary="Obtener mapa de riesgo de inundación o erosión (RF-08)",
)
def get_risk_map(
    sim_id: str,
    parcelaId: int = Query(...),
    tipo: str = Query("flood"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*ALL_ROLES)),
):
    try:
        return build_risk_map_response(
            db=db,
            parcel_id=parcelaId,
            risk_type=tipo,
            sim_id=sim_id,
            current_user=current_user,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
