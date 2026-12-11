"""Servicio de generación de reportes técnicos PDF y Excel (Dev 2)."""

import base64
import io
from typing import Any

from sqlalchemy.orm import Session

from app.models.parcel import Parcel
from app.models.simulation import Simulation


def compare_parcel_scenarios(
    db: Session,
    parcel_id: int,
    simulation_ids: list[int],
) -> dict[str, Any]:
    """Compara múltiples escenarios de simulación para una parcela."""
    parcel = db.query(Parcel).filter(Parcel.id == parcel_id).first()
    if not parcel:
        raise ValueError(f"Parcela {parcel_id} no encontrada.")

    sims = (
        db.query(Simulation)
        .filter(Simulation.parcel_id == parcel_id, Simulation.id.in_(simulation_ids))
        .order_by(Simulation.precipitation_mm.asc())
        .all()
    )
    if not sims:
        raise ValueError("No se encontraron simulaciones válidas para comparar.")

    scenarios = [
        {
            "simulation_id": s.id,
            "curve_number": s.curve_number,
            "precipitation_mm": s.precipitation_mm,
            "runoff_depth_mm": s.runoff_depth_mm or 0.0,
            "runoff_volume_m3": s.runoff_volume_m3 or 0.0,
            "peak_flow_m3_s": s.peak_flow_m3_s,
            "risk": (s.result_metadata or {}).get("risk", {}),
        }
        for s in sims
    ]

    runoffs = [item["runoff_depth_mm"] for item in scenarios]
    peaks = [item["peak_flow_m3_s"] for item in scenarios if item["peak_flow_m3_s"] is not None]

    return {
        "parcel_id": parcel_id,
        "parcel_name": parcel.name,
        "area_ha": parcel.area_ha,
        "scenarios_count": len(scenarios),
        "min_runoff_mm": min(runoffs),
        "max_runoff_mm": max(runoffs),
        "max_peak_flow_m3_s": max(peaks) if peaks else None,
        "scenarios": scenarios,
    }


def _render_comparison_chart_b64(scenarios: list[dict[str, Any]]) -> str:
    """Genera gráfica de barras de escurrimiento por escenario en base64 PNG."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    labels = [f"Sim #{s['simulation_id']}\n({s['precipitation_mm']} mm)" for s in scenarios]
    values = [s["runoff_depth_mm"] for s in scenarios]

    fig, ax = plt.subplots(figsize=(6.5, 3.2))
    ax.bar(labels, values, color="#2563eb")
    ax.set_ylabel("Escurrimiento Q (mm)")
    ax.set_title("Comparativa de Escurrimiento por Escenario")
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    fig.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150)
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def generate_pdf_report(db: Session, parcel_id: int, simulation_ids: list[int]) -> bytes:
    """Genera reporte técnico PDF con WeasyPrint y Matplotlib."""
    from weasyprint import HTML

    comparison = compare_parcel_scenarios(db, parcel_id, simulation_ids)
    chart_b64 = _render_comparison_chart_b64(comparison["scenarios"])

    rows_html = "".join(
        f"<tr>"
        f"<td>{s['simulation_id']}</td>"
        f"<td>{s['curve_number']}</td>"
        f"<td>{s['precipitation_mm']:.2f}</td>"
        f"<td>{s['runoff_depth_mm']:.2f}</td>"
        f"<td>{s['runoff_volume_m3']:.2f}</td>"
        f"<td>{s['peak_flow_m3_s'] if s['peak_flow_m3_s'] is not None else '-'}</td>"
        f"<td>{s['risk'].get('overall_risk', '-')}</td>"
        f"</tr>"
        for s in comparison["scenarios"]
    )

    html = f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8" />
<style>
  body {{ font-family: sans-serif; margin: 24px; color: #1f2937; }}
  h1 {{ color: #1e3a8a; font-size: 20px; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 16px; font-size: 12px; }}
  th, td {{ border: 1px solid #d1d5db; padding: 6px 8px; text-align: left; }}
  th {{ background-color: #f3f4f6; }}
  .chart {{ margin-top: 20px; text-align: center; }}
</style>
</head>
<body>
  <h1>Reporte Técnico de Escurrimiento Superficial</h1>
  <p><strong>Parcela:</strong> {comparison['parcel_name']} (ID: {parcel_id}) |
     <strong>Área:</strong> {comparison['area_ha'] or '-'} ha</p>
  <table>
    <thead>
      <tr>
        <th>Simulación</th><th>CN</th><th>P (mm)</th><th>Q (mm)</th>
        <th>Volumen (m³)</th><th>Qp (m³/s)</th><th>Riesgo</th>
      </tr>
    </thead>
    <tbody>{rows_html}</tbody>
  </table>
  <div class="chart">
    <img src="data:image/png;base64,{chart_b64}" alt="Gráfica comparativa" style="max-width:100%;" />
  </div>
</body>
</html>"""

    return HTML(string=html).write_pdf()


def generate_excel_report(db: Session, parcel_id: int, simulation_ids: list[int]) -> bytes:
    """Genera reporte técnico Excel con OpenPyXL."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    comparison = compare_parcel_scenarios(db, parcel_id, simulation_ids)

    wb = Workbook()
    ws_summary = wb.active
    ws_summary.title = "Resumen Parcela"
    ws_summary.append(["Campo", "Valor"])
    for cell in ws_summary[1]:
        cell.font = Font(bold=True)
    ws_summary.append(["Parcela ID", comparison["parcel_id"]])
    ws_summary.append(["Nombre", comparison["parcel_name"]])
    ws_summary.append(["Área (ha)", comparison["area_ha"]])
    ws_summary.append(["Escenarios", comparison["scenarios_count"]])
    ws_summary.append(["Escurrimiento Mín (mm)", comparison["min_runoff_mm"]])
    ws_summary.append(["Escurrimiento Máx (mm)", comparison["max_runoff_mm"]])
    ws_summary.append(["Caudal Pico Máx (m3/s)", comparison["max_peak_flow_m3_s"]])

    ws_scen = wb.create_sheet("Comparativa Escenarios")
    headers = [
        "Simulación ID",
        "CN",
        "Precipitación (mm)",
        "Escurrimiento Q (mm)",
        "Volumen (m3)",
        "Caudal Pico Qp (m3/s)",
        "Riesgo Inundación",
        "Riesgo Erosión",
        "Riesgo Global",
    ]
    ws_scen.append(headers)
    for cell in ws_scen[1]:
        cell.font = Font(bold=True)

    for s in comparison["scenarios"]:
        risk = s.get("risk", {})
        ws_scen.append([
            s["simulation_id"],
            s["curve_number"],
            s["precipitation_mm"],
            s["runoff_depth_mm"],
            s["runoff_volume_m3"],
            s["peak_flow_m3_s"],
            risk.get("flood_risk"),
            risk.get("erosion_risk"),
            risk.get("overall_risk"),
        ])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
