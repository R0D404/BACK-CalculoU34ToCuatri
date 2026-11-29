from fastapi import APIRouter, Depends, HTTPException, status

from app.core.security import RoleEnum, require_roles
from app.schemas.auth import LoginRequest, Token, UserCreate, UserOut

router = APIRouter()


@router.post("/login", response_model=Token, summary="Iniciar sesión y obtener JWT")
def login(credentials: LoginRequest):
    """Autenticación JWT para los 5 perfiles de usuario."""
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Por implementar (Dev 1)")


@router.post(
    "/users",
    response_model=UserOut,
    dependencies=[Depends(require_roles(RoleEnum.ADMIN))],
    summary="Crear usuario (Solo Administrador)",
)
def create_user(user_in: UserCreate):
    """RF-11: Gestión de usuarios y asignación de roles."""
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Por implementar (Dev 1)")


@router.post(
    "/backups",
    dependencies=[Depends(require_roles(RoleEnum.ADMIN))],
    summary="Ejecutar respaldo programado/manual (Solo Administrador)",
)
def trigger_backup():
    """RF-11: Respaldo de base de datos PostGIS."""
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Por implementar (Dev 1)")
