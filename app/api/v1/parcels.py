import io
import json
from typing import Any, Optional

import pandas as pd
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from geoalchemy2 import Geography
from sqlalchemy import cast, func
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import ALL_ROLES, RoleEnum, require_roles
from app.models.parcel import Parcel, ParcelHistory, SoilCrop
from app.models.user import User
from app.schemas.common import DataSourceType, ResponseMetadata
from app.schemas.parcel import (
    AdjacentParcelOut,
    AdjacentRunoffResponse,
    ParcelCreate,
    ParcelHistoryOut,
    ParcelImportResult,
    ParcelOut,
    ParcelUpdate,
    SoilCropCreate,
    SoilCropOut,
    SoilCropUpdate,
)

router = APIRouter()

# Tabla de referencia SCS-CN (textura de suelo -> CN base) y ajuste por práctica agrícola
SOIL_TEXTURE_BASE_CN: dict[str, int] = {
    "arenoso": 62,
    "franco arenoso": 68,
    "franco": 75,
    "limoso": 78,
    "franco limoso": 78,
    "franco arcilloso": 82,
    "arcillo arenoso": 84,
    "arcillo limoso": 87,
    "arcilloso": 89,
}

PRACTICE_CN_ADJUSTMENT: dict[str, int] = {
    "labranza de conservacion": -5,
    "curvas de nivel": -4,
    "terrazas": -6,
    "cobertura vegetal": -5,
    "labranza convencional": 2,
    "suelo desnudo": 5,
}

CROP_RUNOFF_COEFF_C: dict[str, float] = {
    "maiz": 0.35,
    "trigo": 0.30,
    "sorgo": 0.32,
    "frijol": 0.34,
    "alfalfa": 0.25,
    "pastizal": 0.22,
    "frutales": 0.28,
    "hortalizas": 0.40,
}


def _estimate_cn_and_c(
    soil_texture: str,
    crop_type: str,
    agricultural_practice: Optional[str],
    curve_number: Optional[int],
    runoff_coeff_c: Optional[float],
) -> tuple[int, float]:
    tex_key = soil_texture.strip().lower()
    base_cn = SOIL_TEXTURE_BASE_CN.get(tex_key, 78)

    if agricultural_practice:
        prac_key = agricultural_practice.strip().lower()
        base_cn += PRACTICE_CN_ADJUSTMENT.get(prac_key, 0)

    estimated_cn = max(30, min(100, base_cn)) if curve_number is None else curve_number
    crop_key = crop_type.strip().lower()
    estimated_c = CROP_RUNOFF_COEFF_C.get(crop_key, round(estimated_cn / 100.0 * 0.65, 2))
    final_c = estimated_c if runoff_coeff_c is None else runoff_coeff_c
    return estimated_cn, final_c


def _get_parcel_or_404(db: Session, parcel_id: int, current_user: User) -> Parcel:
    parcel = db.query(Parcel).filter(Parcel.id == parcel_id).first()
    if not parcel:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Parcela no encontrada")
    if current_user.role == RoleEnum.PRODUCER and parcel.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No tiene permisos para acceder a una parcela que no está asignada a su cuenta",
        )
    return parcel


def _parcel_to_out(db: Session, parcel: Parcel) -> ParcelOut:
    spatial = db.query(
        func.ST_AsGeoJSON(parcel.geom).label("geojson"),
        func.ST_X(func.ST_Centroid(parcel.geom)).label("cx"),
        func.ST_Y(func.ST_Centroid(parcel.geom)).label("cy"),
    ).first()
    geometry = json.loads(spatial.geojson) if spatial and spatial.geojson else None
    center = (
        [round(float(spatial.cx), 6), round(float(spatial.cy), 6)]
        if spatial and spatial.cx is not None and spatial.cy is not None
        else None
    )
    latest_sc = (
        db.query(SoilCrop)
        .filter(SoilCrop.parcel_id == parcel.id)
        .order_by(SoilCrop.id.desc())
        .first()
    )
    owner_name = parcel.owner.full_name if parcel.owner else None
    prov_val = (parcel.provenance or "measured").lower()
    meta_source = (
        DataSourceType.MODELED if prov_val in {"estimated", "modeled_estimate"} else DataSourceType.MEASURED
    )

    return ParcelOut(
        id=parcel.id,
        name=parcel.name,
        reference_code=parcel.reference_code or f"PARC-{parcel.id:03d}",
        municipality=parcel.municipality,
        region=parcel.region,
        elevation_msl=parcel.elevation_msl,
        description=parcel.description,
        owner_id=parcel.owner_id,
        owner_name=owner_name,
        area_ha=round(parcel.area_ha, 4) if parcel.area_ha is not None else None,
        center=center,
        geometry=geometry,
        latest_soil_crop=SoilCropOut.model_validate(latest_sc) if latest_sc else None,
        created_at=parcel.created_at,
        updated_at=parcel.updated_at,
        metadata=ResponseMetadata(
            source_type=meta_source,
            notes="Superficie calculada espacialmente en PostGIS (ST_Area).",
        ),
    )


def _compute_postgis_area_ha(db: Session, geojson_str: str) -> float:
    geom_expr = func.ST_SetSRID(func.ST_GeomFromGeoJSON(geojson_str), 4326)
    is_valid = db.query(func.ST_IsValid(geom_expr)).scalar()
    if not is_valid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El polígono GeoJSON no es topológicamente válido (auto-intersección o anillo inválido).",
        )
    area_m2 = db.query(func.ST_Area(cast(geom_expr, Geography))).scalar()
    return float(area_m2 or 0.0) / 10000.0


def _record_history(db: Session, parcel_id: int, user_id: int, summary: str) -> None:
    db.add(
        ParcelHistory(
            parcel_id=parcel_id,
            changed_by_id=user_id,
            change_summary=summary,
        )
    )


@router.get(
    "/catalog/cn-reference",
    dependencies=[Depends(require_roles(*ALL_ROLES))],
    summary="Catálogo de referencia de texturas, cultivos, prácticas y CN",
)
def get_cn_reference_catalog():
    """RF-03: Valores sugeridos para formularios de suelos y cultivos."""
    return {
        "soil_textures": SOIL_TEXTURE_BASE_CN,
        "agricultural_practices_adjustment": PRACTICE_CN_ADJUSTMENT,
        "crop_runoff_coeff_c": CROP_RUNOFF_COEFF_C,
    }


@router.post(
    "/",
    response_model=ParcelOut,
    status_code=status.HTTP_201_CREATED,
    summary="Registrar parcela agrícola (ST_Area)",
)
def create_parcel(
    parcel_in: ParcelCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(RoleEnum.ADMIN, RoleEnum.TECHNICIAN)),
):
    """RF-01: Registro y delimitación de parcelas con cálculo espacial ST_Area en hectáreas."""
    if parcel_in.owner_id is not None:
        owner = db.query(User).filter(User.id == parcel_in.owner_id).first()
        if not owner:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Propietario (owner_id) no encontrado")

    geojson_str = json.dumps(parcel_in.geojson_geometry)
    area_ha = _compute_postgis_area_ha(db, geojson_str)

    parcel = Parcel(
        name=parcel_in.name,
        reference_code=parcel_in.reference_code,
        municipality=parcel_in.municipality,
        region=parcel_in.region,
        elevation_msl=parcel_in.elevation_msl,
        provenance=parcel_in.provenance or "measured",
        description=parcel_in.description,
        owner_id=parcel_in.owner_id,
        area_ha=area_ha,
        geom=func.ST_SetSRID(func.ST_GeomFromGeoJSON(geojson_str), 4326),
    )
    db.add(parcel)
    db.flush()

    _record_history(
        db,
        parcel.id,
        current_user.id,
        f"Parcela '{parcel.name}' creada (área: {area_ha:.4f} ha).",
    )
    db.commit()
    db.refresh(parcel)
    return _parcel_to_out(db, parcel)


@router.get(
    "/",
    response_model=list[ParcelOut],
    summary="Listar parcelas agrícolas",
)
def list_parcels(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*ALL_ROLES)),
):
    """RF-01: Lista todas las parcelas (o solo las asignadas si el rol es Productor Agrícola)."""
    query = db.query(Parcel)
    if current_user.role == RoleEnum.PRODUCER:
        query = query.filter(Parcel.owner_id == current_user.id)
    parcels = query.order_by(Parcel.id.asc()).offset(skip).limit(limit).all()
    return [_parcel_to_out(db, p) for p in parcels]


@router.get(
    "/{parcel_id}",
    response_model=ParcelOut,
    summary="Obtener detalle de parcela",
)
def get_parcel(
    parcel_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*ALL_ROLES)),
):
    parcel = _get_parcel_or_404(db, parcel_id, current_user)
    return _parcel_to_out(db, parcel)


@router.put(
    "/{parcel_id}",
    response_model=ParcelOut,
    summary="Actualizar parcela agrícola",
)
def update_parcel(
    parcel_id: int,
    parcel_in: ParcelUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(RoleEnum.ADMIN, RoleEnum.TECHNICIAN)),
):
    """RF-01: Actualiza datos o geometría de la parcela recalculando ST_Area."""
    parcel = _get_parcel_or_404(db, parcel_id, current_user)
    changes: list[str] = []

    if parcel_in.name is not None and parcel_in.name != parcel.name:
        changes.append(f"nombre '{parcel.name}' -> '{parcel_in.name}'")
        parcel.name = parcel_in.name
    if parcel_in.reference_code is not None:
        parcel.reference_code = parcel_in.reference_code
    if parcel_in.municipality is not None:
        parcel.municipality = parcel_in.municipality
    if parcel_in.region is not None:
        parcel.region = parcel_in.region
    if parcel_in.elevation_msl is not None:
        parcel.elevation_msl = parcel_in.elevation_msl
        changes.append(f"elevación -> {parcel_in.elevation_msl} m")
    if parcel_in.description is not None:
        parcel.description = parcel_in.description
        changes.append("descripción actualizada")
    if parcel_in.owner_id is not None:
        owner = db.query(User).filter(User.id == parcel_in.owner_id).first()
        if not owner:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Propietario no encontrado")
        parcel.owner_id = parcel_in.owner_id
        changes.append(f"productor asignado -> {owner.full_name}")
    if parcel_in.geojson_geometry is not None:
        geojson_str = json.dumps(parcel_in.geojson_geometry)
        area_ha = _compute_postgis_area_ha(db, geojson_str)
        parcel.area_ha = area_ha
        parcel.geom = func.ST_SetSRID(func.ST_GeomFromGeoJSON(geojson_str), 4326)
        changes.append(f"geometría actualizada (nueva área: {area_ha:.4f} ha)")

    if parcel_in.reason:
        _record_history(db, parcel.id, current_user.id, parcel_in.reason)
    elif changes:
        _record_history(db, parcel.id, current_user.id, "Actualización: " + ", ".join(changes))

    db.commit()
    db.refresh(parcel)
    return _parcel_to_out(db, parcel)


@router.delete(
    "/{parcel_id}",
    summary="Eliminar parcela agrícola",
)
def delete_parcel(
    parcel_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(RoleEnum.ADMIN, RoleEnum.TECHNICIAN)),
):
    parcel = _get_parcel_or_404(db, parcel_id, current_user)
    db.delete(parcel)
    db.commit()
    return {"message": f"Parcela {parcel_id} eliminada correctamente"}


@router.post(
    "/import",
    response_model=ParcelImportResult,
    summary="Importar parcelas desde GeoJSON, CSV o Excel",
)
async def import_parcels(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(RoleEnum.ADMIN, RoleEnum.TECHNICIAN)),
):
    """RF-01: Importación de polígonos agrícolas desde archivos GeoJSON, CSV o Excel (.xlsx)."""
    filename = (file.filename or "").lower()
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="El archivo está vacío")

    candidates: list[tuple[str, Optional[str], dict[str, Any]]] = []
    errors: list[str] = []

    if filename.endswith((".geojson", ".json")):
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"JSON inválido: {exc}")

        features = data.get("features", [data]) if data.get("type") == "FeatureCollection" else [data]
        for idx, feat in enumerate(features, start=1):
            geom = feat.get("geometry") if feat.get("type") == "Feature" else feat
            props = feat.get("properties") or {}
            name = str(props.get("name") or props.get("nombre") or f"Parcela importada {idx}")
            desc = props.get("description") or props.get("descripcion")
            if not geom or geom.get("type") != "Polygon":
                errors.append(f"Elemento {idx}: no contiene una geometría Polygon válida.")
                continue
            candidates.append((name, desc, geom))

    elif filename.endswith((".csv", ".xlsx", ".xls")):
        try:
            df = (
                pd.read_csv(io.BytesIO(raw))
                if filename.endswith(".csv")
                else pd.read_excel(io.BytesIO(raw))
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"No se pudo leer el archivo tabular: {exc}")

        df.columns = [str(c).strip().lower() for c in df.columns]
        if "geojson" not in df.columns:
            raise HTTPException(
                status_code=400,
                detail="El archivo CSV/Excel debe contener la columna 'geojson' con el polígono GeoJSON y opcionalmente 'name'.",
            )
        for idx, row in df.iterrows():
            row_num = int(idx) + 2
            try:
                geom = json.loads(str(row["geojson"]))
                name = str(row.get("name") or row.get("nombre") or f"Parcela fila {row_num}")
                desc = None if pd.isna(row.get("description")) else str(row.get("description"))
                candidates.append((name, desc, geom))
            except Exception as exc:
                errors.append(f"Fila {row_num}: {exc}")
    else:
        raise HTTPException(
            status_code=400,
            detail="Formato no soportado. Use .geojson, .json, .csv o .xlsx",
        )

    imported_ids: list[int] = []
    for idx, (name, desc, geom) in enumerate(candidates, start=1):
        try:
            validated = ParcelCreate(name=name, description=desc, geojson_geometry=geom)
            geojson_str = json.dumps(validated.geojson_geometry)
            area_ha = _compute_postgis_area_ha(db, geojson_str)
            parcel = Parcel(
                name=validated.name,
                description=validated.description,
                area_ha=area_ha,
                geom=func.ST_SetSRID(func.ST_GeomFromGeoJSON(geojson_str), 4326),
            )
            db.add(parcel)
            db.flush()
            _record_history(db, parcel.id, current_user.id, f"Parcela '{parcel.name}' importada ({area_ha:.4f} ha).")
            imported_ids.append(parcel.id)
        except Exception as exc:
            errors.append(f"Registro {idx} ('{name}'): {exc}")

    db.commit()
    return ParcelImportResult(
        total_processed=len(candidates) + len(errors),
        imported_count=len(imported_ids),
        errors=errors,
        imported_ids=imported_ids,
    )


@router.get(
    "/{parcel_id}/adjacent-runoff",
    response_model=AdjacentRunoffResponse,
    summary="Detectar escurrimiento colindante (ST_Intersects)",
)
def check_adjacent_runoff(
    parcel_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*ALL_ROLES)),
):
    """RF-08.9: Detección espacial de parcelas colindantes mediante PostGIS ST_Intersects."""
    target = _get_parcel_or_404(db, parcel_id, current_user)

    rows = (
        db.query(
            Parcel.id,
            Parcel.name,
            Parcel.area_ha,
            func.ST_Touches(target.geom, Parcel.geom).label("touches"),
            func.ST_Overlaps(target.geom, Parcel.geom).label("overlaps"),
            func.ST_AsGeoJSON(Parcel.geom).label("geojson"),
        )
        .filter(Parcel.id != target.id)
        .filter(func.ST_Intersects(target.geom, Parcel.geom))
        .all()
    )

    adjacent = []
    for row in rows:
        if row.overlaps:
            itype = "overlaps"
        elif row.touches:
            itype = "touches"
        else:
            itype = "intersects"
        adjacent.append(
            AdjacentParcelOut(
                parcel_id=row.id,
                name=row.name,
                area_ha=round(row.area_ha, 4) if row.area_ha is not None else None,
                intersection_type=itype,
                geometry=json.loads(row.geojson) if row.geojson else None,
            )
        )

    return AdjacentRunoffResponse(
        parcel_id=target.id,
        parcel_name=target.name,
        adjacent_count=len(adjacent),
        has_adjacent_runoff_risk=len(adjacent) > 0,
        adjacent_parcels=adjacent,
    )


@router.get(
    "/{parcel_id}/history",
    response_model=list[ParcelHistoryOut],
    summary="Historial de modificaciones de la parcela",
)
def get_parcel_history(
    parcel_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*ALL_ROLES)),
):
    """RF-01 / RF-03: Historial de cambios sobre la parcela, suelos y cultivos."""
    _get_parcel_or_404(db, parcel_id, current_user)
    entries = (
        db.query(ParcelHistory)
        .filter(ParcelHistory.parcel_id == parcel_id)
        .order_by(ParcelHistory.created_at.desc())
        .all()
    )
    return [
        ParcelHistoryOut(
            id=entry.id,
            parcel_id=entry.parcel_id,
            changed_by_id=entry.changed_by_id,
            changed_by_name=entry.changed_by.full_name if entry.changed_by else None,
            changed_by_role=(
                entry.changed_by.role.value
                if entry.changed_by and hasattr(entry.changed_by.role, "value")
                else None
            ),
            change_summary=entry.change_summary,
            created_at=entry.created_at,
        )
        for entry in entries
    ]


@router.post(
    "/{parcel_id}/soil-crop",
    response_model=SoilCropOut,
    status_code=status.HTTP_201_CREATED,
    summary="Registrar suelos, texturas, cultivos y prácticas",
)
def add_soil_crop(
    parcel_id: int,
    soil_in: SoilCropCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(RoleEnum.ADMIN, RoleEnum.TECHNICIAN)),
):
    """RF-03: Captura de suelos, texturas, infiltración, cultivos y Número de Curva (CN)."""
    _get_parcel_or_404(db, parcel_id, current_user)

    cn, coeff_c = _estimate_cn_and_c(
        soil_in.soil_texture,
        soil_in.crop_type,
        soil_in.agricultural_practice,
        soil_in.curve_number,
        soil_in.runoff_coeff_c,
    )

    soil_crop = SoilCrop(
        parcel_id=parcel_id,
        soil_type=soil_in.soil_type,
        soil_texture=soil_in.soil_texture,
        infiltration_rate_mm_h=soil_in.infiltration_rate_mm_h,
        permeability=soil_in.permeability,
        crop_type=soil_in.crop_type,
        vegetative_cover_percent=soil_in.vegetative_cover_percent,
        surface_conditions=soil_in.surface_conditions,
        agricultural_practice=soil_in.agricultural_practice,
        notes=soil_in.notes,
        curve_number=cn,
        runoff_coeff_c=coeff_c,
    )
    db.add(soil_crop)
    _record_history(
        db,
        parcel_id,
        current_user.id,
        f"Suelo/cultivo actualizado: textura '{soil_in.soil_texture}', cultivo '{soil_in.crop_type}', CN={cn}, C={coeff_c}.",
    )
    db.commit()
    db.refresh(soil_crop)
    return soil_crop


@router.get(
    "/{parcel_id}/soil-crop",
    response_model=list[SoilCropOut],
    summary="Listar registros de suelos y cultivos de una parcela",
)
def list_soil_crops(
    parcel_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*ALL_ROLES)),
):
    _get_parcel_or_404(db, parcel_id, current_user)
    return (
        db.query(SoilCrop)
        .filter(SoilCrop.parcel_id == parcel_id)
        .order_by(SoilCrop.id.desc())
        .all()
    )


@router.put(
    "/{parcel_id}/soil-crop/{soil_crop_id}",
    response_model=SoilCropOut,
    summary="Actualizar registro de suelo y cultivo",
)
def update_soil_crop(
    parcel_id: int,
    soil_crop_id: int,
    soil_in: SoilCropUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(RoleEnum.ADMIN, RoleEnum.TECHNICIAN)),
):
    _get_parcel_or_404(db, parcel_id, current_user)
    record = (
        db.query(SoilCrop)
        .filter(SoilCrop.id == soil_crop_id, SoilCrop.parcel_id == parcel_id)
        .first()
    )
    if not record:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Registro suelo/cultivo no encontrado")

    if soil_in.soil_type is not None:
        record.soil_type = soil_in.soil_type
    if soil_in.soil_texture is not None:
        record.soil_texture = soil_in.soil_texture
    if soil_in.infiltration_rate_mm_h is not None:
        record.infiltration_rate_mm_h = soil_in.infiltration_rate_mm_h
    if soil_in.permeability is not None:
        record.permeability = soil_in.permeability
    if soil_in.crop_type is not None:
        record.crop_type = soil_in.crop_type
    if soil_in.vegetative_cover_percent is not None:
        record.vegetative_cover_percent = soil_in.vegetative_cover_percent
    if soil_in.surface_conditions is not None:
        record.surface_conditions = soil_in.surface_conditions
    if soil_in.agricultural_practice is not None:
        record.agricultural_practice = soil_in.agricultural_practice
    if soil_in.notes is not None:
        record.notes = soil_in.notes
    if soil_in.curve_number is not None:
        record.curve_number = soil_in.curve_number
    if soil_in.runoff_coeff_c is not None:
        record.runoff_coeff_c = soil_in.runoff_coeff_c

    _record_history(
        db,
        parcel_id,
        current_user.id,
        f"Suelo/cultivo #{soil_crop_id} actualizado (CN={record.curve_number}).",
    )
    db.commit()
    db.refresh(record)
    return record


@router.delete(
    "/{parcel_id}/soil-crop/{soil_crop_id}",
    summary="Eliminar registro de suelo y cultivo",
)
def delete_soil_crop(
    parcel_id: int,
    soil_crop_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(RoleEnum.ADMIN, RoleEnum.TECHNICIAN)),
):
    _get_parcel_or_404(db, parcel_id, current_user)
    record = (
        db.query(SoilCrop)
        .filter(SoilCrop.id == soil_crop_id, SoilCrop.parcel_id == parcel_id)
        .first()
    )
    if not record:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Registro suelo/cultivo no encontrado")

    db.delete(record)
    _record_history(db, parcel_id, current_user.id, f"Suelo/cultivo #{soil_crop_id} eliminado.")
    db.commit()
    return {"message": f"Registro suelo/cultivo {soil_crop_id} eliminado correctamente"}
