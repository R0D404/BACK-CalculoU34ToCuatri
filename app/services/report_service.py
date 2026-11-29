"""Servicio de generación de reportes técnicos PDF y Excel (Dev 2)."""


def generate_pdf_report(parcel_id: int, simulation_ids: list[int]) -> bytes:
    """Genera reporte técnico PDF con WeasyPrint y Matplotlib."""
    raise NotImplementedError("Por implementar (Dev 2)")


def generate_excel_report(parcel_id: int, simulation_ids: list[int]) -> bytes:
    """Genera reporte técnico Excel con OpenPyXL."""
    raise NotImplementedError("Por implementar (Dev 2)")
