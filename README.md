# Backend — Plataforma Web para el Análisis del Escurrimiento Superficial del Agua de Lluvia en Terrenos Agrícolas

API REST y motores hidrológicos construidos con **Python 3.11+**, **FastAPI**, **PostgreSQL 16 + PostGIS**, **SQLAlchemy 2.0 + GeoAlchemy2** y **PySheds**.

## Estructura del Proyecto y División de Equipo

```
app/
├── main.py                     # Punto de entrada FastAPI, CORS, routers v1, /docs
├── core/                       # (Dev 1) Config, PostgreSQL/PostGIS, JWT & RBAC (5 roles)
├── models/                     # (Dev 1 / compartido) Modelos SQLAlchemy + GeoAlchemy2
├── schemas/                    # (Dev 1 / compartido) Esquemas Pydantic v2 (contratos Swagger)
├── api/v1/
│   ├── auth.py                 # (Dev 1) Login JWT, usuarios, permisos RBAC, respaldos
│   ├── parcels.py              # (Dev 1) CRUD parcelas (ST_Area, ST_Intersects), suelos/cultivos
│   ├── rainfall.py             # (Dev 1) Estaciones, lluvias manuales y carga CSV/Excel
│   ├── simulations.py          # (Dev 2) Recorte DEM, malla 3D, PySheds, SCS-CN, Racional
│   └── reports.py              # (Dev 2) Comparativa multi-escenario y exportación PDF/Excel
├── engines/                    # (Dev 2) Motores científicos desacoplados de HTTP
│   ├── dem_processor.py        # Recorte DEM al polígono, pendientes, malla 3D 128x128
│   ├── pysheds_engine.py       # Relleno depresiones, dirección y acumulación de flujo
│   ├── scs_cn_model.py         # Modelo SCS-CN (S, Ia, Q)
│   ├── rational_model.py       # Método Racional (Qp = C*I*A/360)
│   └── risk_classifier.py      # Clasificador configurable de riesgo inundación/erosión
└── services/                   # (Dev 2) Orquestación de simulaciones y reportes
    ├── simulation_service.py
    └── report_service.py
```

## Arranque Rápido

1. Copiar variables de entorno:
   ```bash
   cp .env.example .env
   ```
2. Levantar PostGIS y API con Docker:
   ```bash
   docker compose up --build
   ```
3. Documentación interactiva (Swagger UI): `http://localhost:8000/docs`
