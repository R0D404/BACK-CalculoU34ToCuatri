"""Motor hidrológico SCS-CN (Número de Curva)."""


def calculate_scs_cn(curve_number: int, precipitation_mm: float) -> dict:
    """
    Calcula retención potencial máxima S (mm), abstracción inicial Ia (mm)
    y lámina de escurrimiento directo Q (mm) a partir de CN in [30, 100] y P (mm).
    """
    if not 30 <= curve_number <= 100:
        raise ValueError("El Número de Curva (CN) debe estar entre 30 y 100.")
    if precipitation_mm < 0:
        raise ValueError("La precipitación P debe ser >= 0.")

    s_mm = (25400.0 / curve_number) - 254.0
    ia_mm = 0.2 * s_mm

    if precipitation_mm > ia_mm:
        q_mm = ((precipitation_mm - ia_mm) ** 2) / (precipitation_mm - ia_mm + s_mm)
    else:
        q_mm = 0.0

    return {
        "s_mm": round(s_mm, 4),
        "ia_mm": round(ia_mm, 4),
        "q_mm": round(q_mm, 4),
        "infiltrated_mm": round(precipitation_mm - q_mm, 4),
    }
