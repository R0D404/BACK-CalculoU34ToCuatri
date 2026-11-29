from fastapi import APIRouter, HTTPException, status

from app.schemas.report import ReportRequest, ScenarioComparisonRequest

router = APIRouter()


@router.post("/compare", summary="Comparativa multi-escenario de lluvia")
def compare_scenarios(req: ScenarioComparisonRequest):
    """RF-09: Análisis y comparación de escenarios (baja, media, alta intensidad)."""
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Por implementar (Dev 2)")


@router.post("/export", summary="Exportar reporte técnico en PDF o Excel")
def export_report(req: ReportRequest):
    """RF-10: Generación y descarga de reportes técnicos con mapas y estadísticas."""
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Por implementar (Dev 2)")
