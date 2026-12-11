from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import ALL_ROLES, RoleEnum, require_roles
from app.engines.rational_model import calculate_rational_peak_flow
from app.engines.scs_cn_model import calculate_scs_cn
from app.models.parcel import Parcel, SoilCrop
from app.models.rainfall import RainfallEvent
from app.models.user import User

router = APIRouter()


def parcel_to_comparison(db: Session, parcel: Parcel) -> dict[str, Any]:
    sc = (
        db.query(SoilCrop)
        .filter(SoilCrop.parcel_id == parcel.id)
        .order_by(SoilCrop.id.desc())
        .first()
    )
    return {
        "id": str(parcel.id),
        "nombre": parcel.name,
        "municipio": parcel.municipality or "Sin municipio",
        "area_ha": round(float(parcel.area_ha or 1.0), 4),
        "cn": sc.curve_number if sc else 78,
        "pendiente_pct": 6.5,
        "suelo": sc.soil_texture if sc else "Franco",
        "cobertura": sc.crop_type if sc else "Cultivo general",
    }


def build_scenarios_for_type(db: Session, tipo: str) -> list[dict[str, Any]]:
    if tipo == "fechas":
        events = (
            db.query(RainfallEvent)
            .order_by(RainfallEvent.recorded_at.desc())
            .limit(4)
            .all()
        )
        if events:
            return [
                {
                    "id": f"evt-{ev.id}",
                    "nombre": f"Evento {ev.recorded_at.strftime('%d/%m/%Y')}",
                    "descripcion": f"Lluvia registrada ({ev.station.name if ev.station else 'Estación'})",
                    "tipo": "fechas",
                    "etiqueta": ev.recorded_at.strftime("%Y-%m-%d"),
                    "precipitacion_mm": round(ev.precipitation_mm, 2),
                    "duracion_h": round((ev.duration_min or 120.0) / 60.0, 2),
                    "intensidad_mmh": round(ev.intensity_mm_h or (ev.precipitation_mm / 2.0), 2),
                    "metodo": "SCS-CN",
                    "fuente": "estimado",
                }
                for ev in events
            ]
        return [
            {
                "id": "fecha-jun",
                "nombre": "Temporada Junio (Inicio lluvias)",
                "descripcion": "Escenario representativo de inicio de temporada",
                "tipo": "fechas",
                "etiqueta": "2026-06-15",
                "precipitacion_mm": 38.0,
                "duracion_h": 2.0,
                "intensidad_mmh": 19.0,
                "metodo": "SCS-CN",
                "fuente": "estimado",
            },
            {
                "id": "fecha-sep",
                "nombre": "Pico Septiembre (Tormenta)",
                "descripcion": "Escenario representativo de lluvias intensas",
                "tipo": "fechas",
                "etiqueta": "2026-09-15",
                "precipitacion_mm": 84.0,
                "duracion_h": 3.0,
                "intensidad_mmh": 28.0,
                "metodo": "SCS-CN",
                "fuente": "estimado",
            },
        ]

    if tipo == "periodos":
        return [
            {
                "id": "per-siembra",
                "nombre": "Ciclo Primavera-Verano (Siembra)",
                "descripcion": "Suelo con menor cobertura vegetal",
                "tipo": "periodos",
                "etiqueta": "May–Jul",
                "precipitacion_mm": 45.0,
                "duracion_h": 2.5,
                "intensidad_mmh": 18.0,
                "metodo": "SCS-CN",
                "fuente": "estimado",
            },
            {
                "id": "per-desarrollo",
                "nombre": "Ciclo Desarrollo Vegetativo",
                "descripcion": "Cobertura intermedia y lluvias frecuentes",
                "tipo": "periodos",
                "etiqueta": "Ago–Oct",
                "precipitacion_mm": 75.0,
                "duracion_h": 3.0,
                "intensidad_mmh": 25.0,
                "metodo": "SCS-CN",
                "fuente": "estimado",
            },
            {
                "id": "per-estiaje",
                "nombre": "Periodo Otoño-Invierno (Estiaje)",
                "descripcion": "Lluvias aisladas de baja lámina",
                "tipo": "periodos",
                "etiqueta": "Nov–Abr",
                "precipitacion_mm": 18.0,
                "duracion_h": 1.5,
                "intensidad_mmh": 12.0,
                "metodo": "SCS-CN",
                "fuente": "estimado",
            },
        ]

    # Default: intensidad (baja / media / alta / extrema)
    return [
        {
            "id": "int-baja",
            "nombre": "Lluvia de baja intensidad",
            "descripcion": "Evento ligero con alta proporción de infiltración",
            "tipo": "intensidad",
            "etiqueta": "20 mm · 2 h",
            "precipitacion_mm": 20.0,
            "duracion_h": 2.0,
            "intensidad_mmh": 10.0,
            "metodo": "SCS-CN",
            "fuente": "estimado",
        },
        {
            "id": "int-media",
            "nombre": "Lluvia de intensidad media",
            "descripcion": "Tormenta agrícola moderada de referencia",
            "tipo": "intensidad",
            "etiqueta": "50 mm · 2 h",
            "precipitacion_mm": 50.0,
            "duracion_h": 2.0,
            "intensidad_mmh": 25.0,
            "metodo": "SCS-CN",
            "fuente": "estimado",
        },
        {
            "id": "int-alta",
            "nombre": "Lluvia de alta intensidad",
            "descripcion": "Tormenta severa con riesgo de desbordamiento",
            "tipo": "intensidad",
            "etiqueta": "95 mm · 2.5 h",
            "precipitacion_mm": 95.0,
            "duracion_h": 2.5,
            "intensidad_mmh": 38.0,
            "metodo": "SCS-CN",
            "fuente": "estimado",
        },
        {
            "id": "int-extrema",
            "nombre": "Evento extremo (Retorno 25 años)",
            "descripcion": "Lluvia máxima probable para diseño de drenaje",
            "tipo": "intensidad",
            "etiqueta": "140 mm · 3 h",
            "precipitacion_mm": 140.0,
            "duracion_h": 3.0,
            "intensidad_mmh": 46.7,
            "metodo": "Racional",
            "fuente": "estimado",
        },
    ]


def evaluate_scenario_for_parcel(scenario: dict[str, Any], parcela_comp: dict[str, Any], coeff_c: float) -> dict[str, Any]:
    cn = max(30, min(100, int(parcela_comp["cn"])))
    p_mm = float(scenario["precipitacion_mm"])
    dur_h = max(0.5, float(scenario["duracion_h"]))
    i_mmh = float(scenario["intensidad_mmh"])
    area_ha = float(parcela_comp["area_ha"])

    scs = calculate_scs_cn(curve_number=cn, precipitation_mm=p_mm)
    q_mm = scs["q_mm"]
    infil_mm = scs["infiltrated_mm"]
    vol_q_m3 = round((q_mm / 1000.0) * area_ha * 10000.0, 2)
    vol_inf_m3 = round((infil_mm / 1000.0) * area_ha * 10000.0, 2)
    qp = calculate_rational_peak_flow(runoff_coeff_c=coeff_c, intensity_mm_h=i_mmh, area_ha=area_ha)

    weights = [0.05, 0.12, 0.22, 0.28, 0.18, 0.10, 0.05]
    serie = []
    cum_p = 0.0
    cum_q = 0.0
    for idx, w in enumerate(weights):
        t_h = round((idx + 1) * (dur_h / len(weights)), 2)
        cum_p += p_mm * w
        cum_q += q_mm * w
        serie.append({
            "tiempo_h": t_h,
            "etiqueta": f"{t_h} h",
            "precipitacion_mm": round(cum_p, 2),
            "escurrimiento_mm": round(cum_q, 2),
            "caudal_m3s": round(qp * (w / max(weights)), 4),
        })

    return {
        "escenario": scenario,
        "S_mm": scs["s_mm"],
        "Ia_mm": scs["ia_mm"],
        "laminaEscurrida_mm": q_mm,
        "volumenEscurrido_m3": vol_q_m3,
        "infiltrado_mm": infil_mm,
        "volumenInfiltrado_m3": vol_inf_m3,
        "caudalPico_m3s": qp,
        "areaAcumulacion_ha": round(area_ha * min(0.85, (q_mm / max(p_mm, 1.0)) * 0.9), 2),
        "rutasFlujo": 3 if q_mm > 30 else 2 if q_mm > 5 else 1,
        "coeficienteEscurrimiento": round(coeff_c, 2),
        "serieTemporal": serie,
        "zonasAcumulacion": [
            {"zona": "Parte alta (infiltración)", "area_ha": round(area_ha * 0.4, 2)},
            {"zona": "Ladera media (tránsito)", "area_ha": round(area_ha * 0.35, 2)},
            {"zona": "Parte baja (acumulación)", "area_ha": round(area_ha * 0.25, 2)},
        ],
    }


@router.get("/scenarios", summary="Listar escenarios de lluvia para comparativa (RF-09)")
def get_comparison_scenarios(
    tipo: str = Query("intensidad"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(*ALL_ROLES)),
):
    return build_scenarios_for_type(db, tipo)


@router.post("/evaluate", summary="Evaluar comparativa multi-escenario en una parcela (RF-09)")
def evaluate_comparison(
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
    escenarios = payload.get("escenarios") or []
    resultados = [evaluate_scenario_for_parcel(esc, parcela_comp, coeff_c) for esc in escenarios]

    cambios = []
    if len(resultados) >= 2:
        base = resultados[0]
        comp = resultados[-1]
        cambios.append({
            "id": "chg-1",
            "nombre": "Cauce principal de drenaje",
            "sector": "Zona baja",
            "longitud_m": 220,
            "estado": "intensifica" if comp["caudalPico_m3s"] > base["caudalPico_m3s"] else "aparece",
            "escenarioBase": base["escenario"]["nombre"],
            "escenarioComparado": comp["escenario"]["nombre"],
            "detalle": (
                f"Caudal pico pasa de {base['caudalPico_m3s']} m³/s a {comp['caudalPico_m3s']} m³/s."
            ),
        })

    return {
        "parcela": parcela_comp,
        "resultados": resultados,
        "cambiosRutas": cambios,
        "metadata": {
            "source_type": "modeled_estimate",
            "model_version": "SCS-CN + Rational",
            "evaluated_at": datetime.now(timezone.utc).isoformat(),
        },
    }
