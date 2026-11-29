from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.schemas.report import ReportFormat, ReportRequest, ScenarioComparisonRequest
from app.services.report_service import (
    compare_parcel_scenarios,
    generate_excel_report,
    generate_pdf_report,
)

router = APIRouter()


@router.post("/compare", summary="Comparativa multi-escenario de lluvia")
def compare_scenarios(req: ScenarioComparisonRequest, db: Session = Depends(get_db)):
    """RF-09: Análisis y comparación de escenarios (baja, media, alta intensidad)."""
    try:
        return compare_parcel_scenarios(
            db=db,
            parcel_id=req.parcel_id,
            simulation_ids=req.simulation_ids,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/export", summary="Exportar reporte técnico en PDF o Excel")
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
