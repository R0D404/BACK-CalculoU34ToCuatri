"""Clasificador configurable de riesgo de inundación y erosión hídrica (Dev 2)."""

from typing import Any, Optional

DEFAULT_THRESHOLDS: dict[str, dict[str, float]] = {
    "flood_runoff_mm": {"medium": 25.0, "high": 60.0},
    "erosion_runoff_mm": {"medium": 20.0, "high": 50.0},
    "erosion_slope_deg": {"medium": 5.0, "high": 15.0},
}

_LEVEL_RANK = {"low": 0, "medium": 1, "high": 2}


def classify_risk(
    runoff_depth_mm: float,
    slope_deg: float,
    thresholds: Optional[dict[str, dict[str, float]]] = None,
) -> dict[str, Any]:
    """Clasifica el nivel de riesgo (low, medium, high) según umbrales configurables."""
    if runoff_depth_mm < 0 or slope_deg < 0:
        raise ValueError("La lámina de escurrimiento y la pendiente deben ser >= 0.")

    cfg = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
    flood_cfg = cfg["flood_runoff_mm"]
    erosion_q_cfg = cfg["erosion_runoff_mm"]
    erosion_s_cfg = cfg["erosion_slope_deg"]

    if runoff_depth_mm >= flood_cfg["high"]:
        flood_risk = "high"
    elif runoff_depth_mm >= flood_cfg["medium"]:
        flood_risk = "medium"
    else:
        flood_risk = "low"

    if runoff_depth_mm >= erosion_q_cfg["high"] and slope_deg >= erosion_s_cfg["high"]:
        erosion_risk = "high"
    elif runoff_depth_mm >= erosion_q_cfg["medium"] or slope_deg >= erosion_s_cfg["medium"]:
        erosion_risk = "medium"
    else:
        erosion_risk = "low"

    overall_risk = (
        flood_risk
        if _LEVEL_RANK[flood_risk] >= _LEVEL_RANK[erosion_risk]
        else erosion_risk
    )

    return {
        "flood_risk": flood_risk,
        "erosion_risk": erosion_risk,
        "overall_risk": overall_risk,
        "runoff_depth_mm": round(runoff_depth_mm, 4),
        "slope_deg": round(slope_deg, 3),
        "thresholds_used": cfg,
    }
