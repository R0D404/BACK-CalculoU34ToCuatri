"""Motor hidrológico Método Racional."""


def calculate_rational_peak_flow(runoff_coeff_c: float, intensity_mm_h: float, area_ha: float) -> float:
    """
    Calcula el caudal pico Qp = (C * I * A) / 360 en m^3/s.
    """
    if not 0.0 <= runoff_coeff_c <= 1.0:
        raise ValueError("El coeficiente de escorrentía C debe estar entre 0 y 1.")
    if intensity_mm_h < 0 or area_ha < 0:
        raise ValueError("La intensidad I y el área A deben ser >= 0.")

    qp_m3_s = (runoff_coeff_c * intensity_mm_h * area_ha) / 360.0
    return round(qp_m3_s, 6)
