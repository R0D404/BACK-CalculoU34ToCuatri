from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.api.v1.comparison import (
    build_scenarios_for_type,
    evaluate_scenario_for_parcel,
    parcel_to_comparison,
)
from app.core.database import get_db
from app.core.security import ALL_ROLES, RoleEnum, require_roles
from app.models.parcel import Parcel, SoilCrop
from app.models.rainfall import RainfallEvent
from app.models.simulation import Report
from app.models.user import User
from app.schemas.report import ReportFormat, ReportRequest, ScenarioComparisonRequest
from app.services.report_service import (
    compare_parcel_scenarios,
    generate_excel_report,
    generate_pdf_report,
)

router = APIRouter()


@router.get("/", summary="Listar historial de reportes técnicos (RF-10)")
def list_reports(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*ALL_ROLES)),
):
    query = db.query(Report).join(Parcel, Report.parcel_id == Parcel.id)
    if current_user.role == RoleEnum.PRODUCER:
        query = query.filter(Parcel.owner_id == current_user.id)
    rows = query.order_by(Report.created_at.desc(), Report.id.desc()).all()
    return [
        {
            "id": str(r.id),
            "titulo": r.title,
            "tipo": r.report_type,
            "parcelaId": str(r.parcel_id),
            "parcelaNombre": r.parcel.name if r.parcel else f"Parcela #{r.parcel_id}",
            "fechaGeneracion": r.created_at.isoformat() if r.created_at else "",
            "periodo": r.period_label or "",
            "formato": r.report_format,
            "estado": "listo",
            "tamano_kb": r.size_kb or 420,
            "configSnapshot": r.config_snapshot or {},
        }
        for r in rows
    ]


@router.post("/", status_code=status.HTTP_201_CREATED, summary="Registrar reporte generado (RF-10)")
def create_report_record(
    config: dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*ALL_ROLES)),
):
    try:
        parcela_id = int(config["parcelaId"])
    except (KeyError, ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="parcelaId inválido") from exc

    parcel = db.query(Parcel).filter(Parcel.id == parcela_id).first()
    if not parcel:
        raise HTTPException(status_code=404, detail="Parcela no encontrada")
    if current_user.role == RoleEnum.PRODUCER and parcel.owner_id != current_user.id:
        raise HTTPException(status_code=403, detail="Sin permisos sobre esta parcela")

    period_label = f"{config.get('fechaInicio', '')} – {config.get('fechaFin', '')}"
    fmt = str(config.get("formato", "pdf"))
    rep = Report(
        parcel_id=parcela_id,
        created_by_id=current_user.id,
        title=str(config.get("titulo") or f"Reporte técnico - {parcel.name}"),
        report_type=str(config.get("tipo", "completo")),
        period_label=period_label,
        report_format=fmt,
        size_kb=980 if fmt == "pdf" else 320,
        config_snapshot=config,
    )
    db.add(rep)
    db.commit()
    db.refresh(rep)
    return {
        "id": str(rep.id),
        "titulo": rep.title,
        "tipo": rep.report_type,
        "parcelaId": str(rep.parcel_id),
        "parcelaNombre": parcel.name,
        "fechaGeneracion": rep.created_at.isoformat() if rep.created_at else "",
        "periodo": rep.period_label,
        "formato": rep.report_format,
        "estado": "listo",
        "tamano_kb": rep.size_kb,
        "configSnapshot": rep.config_snapshot or config,
    }


@router.post("/preview", summary="Obtener vista previa integral de reporte técnico (RF-10)")
def get_report_preview(
    payload: dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*ALL_ROLES)),
):
    try:
        parcela_id = int(payload["parcelaId"])
    except (KeyError, ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="parcelaId inválido") from exc

    parcel = db.query(Parcel).filter(Parcel.id == parcela_id).first()
    if not parcel:
        raise HTTPException(status_code=404, detail="Parcela no encontrada")
    if current_user.role == RoleEnum.PRODUCER and parcel.owner_id != current_user.id:
        raise HTTPException(status_code=403, detail="Sin permisos sobre esta parcela")

    sc = (
        db.query(SoilCrop)
        .filter(SoilCrop.parcel_id == parcel.id)
        .order_by(SoilCrop.id.desc())
        .first()
    )
    coeff_c = sc.runoff_coeff_c if sc and sc.runoff_coeff_c is not None else 0.45
    parcela_comp = parcel_to_comparison(db, parcel)
    disponibles = build_scenarios_for_type(db, "intensidad")
    selected_ids = set(payload.get("escenariosIds") or [])
    activos = [e for e in disponibles if e["id"] in selected_ids] or disponibles[:3]
    evaluados = [evaluate_scenario_for_parcel(e, parcela_comp, coeff_c) for e in activos]

    # Eventos de lluvia reales de la BD en el periodo
    events_q = db.query(RainfallEvent)
    if payload.get("fechaInicio"):
        try:
            events_q = events_q.filter(RainfallEvent.recorded_at >= datetime.fromisoformat(f"{payload['fechaInicio']}T00:00:00+00:00"))
        except ValueError:
            pass
    if payload.get("fechaFin"):
        try:
            events_q = events_q.filter(RainfallEvent.recorded_at <= datetime.fromisoformat(f"{payload['fechaFin']}T23:59:59+00:00"))
        except ValueError:
            pass

    events = events_q.order_by(RainfallEvent.recorded_at.desc()).limit(100).all()
    eventos_out = [
        {
            "id": str(ev.id),
            "estacionId": str(ev.station_id),
            "estacionNombre": ev.station.name if ev.station else f"Estación #{ev.station_id}",
            "parcelaId": str(ev.parcel_id) if ev.parcel_id else None,
            "parcelaNombre": ev.parcel.name if ev.parcel else None,
            "fechaInicio": ev.recorded_at.isoformat(),
            "fechaFin": (ev.ended_at or ev.recorded_at).isoformat(),
            "duracion_h": round((ev.duration_min or 60.0) / 60.0, 2),
            "precipitacion_mm": ev.precipitation_mm,
            "intensidadMax_mmh": ev.intensity_mm_h or 0.0,
            "fuente": "measured",
        }
        for ev in events
    ]
    total_mm = round(sum(e["precipitacion_mm"] for e in eventos_out), 1)
    max_int = round(max((e["intensidadMax_mmh"] for e in eventos_out), default=0.0), 1)
    avg_dur = round(sum(e["duracion_h"] for e in eventos_out) / len(eventos_out), 2) if eventos_out else 0.0

    area_ha = float(parcela_comp["area_ha"])
    base_elev = float(parcel.elevation_msl or 520.0)
    return {
        "parcela": parcela_comp,
        "escenariosDisponibles": disponibles,
        "escenariosEvaluados": evaluados,
        "lluviaKpis": {
            "precipitacionTotal_mm": total_mm,
            "totalEventos": len(eventos_out),
            "intensidadMax_mmh": max_int,
            "duracionPromedio_h": avg_dur,
        },
        "lluviaSeries": [],
        "lluviaEventos": eventos_out,
        "topografia": {
            "cotaMin_m": round(base_elev - 12.0, 1),
            "cotaMax_m": round(base_elev + 18.0, 1),
            "cotaMedia_m": round(base_elev, 1),
            "desnivel_m": 30.0,
            "pendienteMedia_pct": 6.5,
            "pendienteMax_pct": 16.0,
            "resolucionDem_m": 12.5,
            "clasesPendiente": [
                {"clase": "Plano a casi plano", "rango_pct": "0–3%", "area_ha": round(area_ha * 0.35, 2), "porcentaje_pct": 35.0, "clasificacion": "Infiltración favorable"},
                {"clase": "Moderadamente inclinado", "rango_pct": "3–8%", "area_ha": round(area_ha * 0.45, 2), "porcentaje_pct": 45.0, "clasificacion": "Escurrimiento laminar"},
                {"clase": "Fuerte", "rango_pct": ">8%", "area_ha": round(area_ha * 0.20, 2), "porcentaje_pct": 20.0, "clasificacion": "Alta velocidad de flujo"},
            ],
        },
        "susceptibilidad": [
            {"zona": "Zona baja / drenaje", "riesgoInundacion": "Alto", "riesgoErosion": "Medio", "area_ha": round(area_ha * 0.25, 2), "porcentaje_pct": 25.0, "recomendacion": "Habilitar drenes colectores y bordos de desvío."},
            {"zona": "Ladera media", "riesgoInundacion": "Medio", "riesgoErosion": "Alto", "area_ha": round(area_ha * 0.45, 2), "porcentaje_pct": 45.0, "recomendacion": "Mantener surcos en contorno y cobertura vegetal."},
            {"zona": "Parte alta", "riesgoInundacion": "Bajo", "riesgoErosion": "Bajo", "area_ha": round(area_ha * 0.30, 2), "porcentaje_pct": 30.0, "recomendacion": "Fomentar infiltración con labranza de conservación."},
        ],
    }


@router.post(
    "/compare",
    dependencies=[Depends(require_roles(*ALL_ROLES))],
    summary="Comparativa multi-escenario de lluvia",
)
def compare_scenarios(req: ScenarioComparisonRequest, db: Session = Depends(get_db)):
    """RF-09: Análisis y comparación de escenarios (baja, media, alta intensidad)."""
    try:
        res = compare_parcel_scenarios(
            db=db,
            parcel_id=req.parcel_id,
            simulation_ids=req.simulation_ids,
        )
        res["metadata"] = {"source_type": "modeled_estimate", "model_version": "SCS-CN + Rational"}
        return res
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post(
    "/export",
    dependencies=[Depends(require_roles(*ALL_ROLES))],
    summary="Exportar reporte técnico en PDF o Excel",
)
def export_report(req: ReportRequest, db: Session = Depends(get_db)):
    """RF-10: Generación y descarga de reportes técnicos con mapas y estadísticas."""
    try:
        if req.format == ReportFormat.PDF:
            content = generate_pdf_report(db=db, parcel_id=req.parcel_id, simulation_ids=req.simulation_ids)
            return Response(
                content=content,
                media_type="application/pdf",
                headers={"Content-Disposition": f'attachment; filename="reporte_parcela_{req.parcel_id}.pdf"'},
            )
        content = generate_excel_report(db=db, parcel_id=req.parcel_id, simulation_ids=req.simulation_ids)
        return Response(
            content=content,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="reporte_parcela_{req.parcel_id}.xlsx"'},
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
