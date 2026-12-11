from fastapi import APIRouter

from app.api.v1 import auth, comparison, parcels, rainfall, reports, simulations

api_router = APIRouter()
api_router.include_router(auth.router, prefix="/auth", tags=["Auth & RBAC (Dev 1)"])
api_router.include_router(parcels.router, prefix="/parcels", tags=["Parcelas y Suelos (Dev 1)"])
api_router.include_router(rainfall.router, prefix="/rainfall", tags=["Lluvias y Estaciones (Dev 1)"])
api_router.include_router(simulations.router, prefix="/simulations", tags=["DEM, Hidrología y Riesgos (Dev 2)"])
api_router.include_router(comparison.router, prefix="/comparison", tags=["Comparativas (Dev 2)"])
api_router.include_router(reports.router, prefix="/reports", tags=["Comparativas y Reportes (Dev 2)"])
