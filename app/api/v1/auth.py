from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.core.backup import get_backup_file_path, list_backups, run_database_backup
from app.core.database import get_db
from app.core.security import (
    RoleEnum,
    create_access_token,
    get_current_user,
    get_password_hash,
    require_roles,
    verify_password,
)
from app.models.user import User
from app.schemas.auth import (
    BackupInfo,
    BackupTriggerResponse,
    LoginRequest,
    Token,
    UserCreate,
    UserOut,
    UserPasswordChange,
    UserUpdate,
)

router = APIRouter()


def _authenticate_user(db: Session, email: str, password: str) -> User:
    user = db.query(User).filter(User.email == email).first()
    if not user or not verify_password(password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Correo o contraseña incorrectos",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="La cuenta de usuario está desactivada",
        )
    user.last_login = datetime.now(timezone.utc)
    db.commit()
    db.refresh(user)
    return user


def _build_token_response(user: User) -> Token:
    role_val = user.role.value if isinstance(user.role, RoleEnum) else str(user.role)
    access_token = create_access_token(
        data={"sub": user.email, "user_id": user.id, "role": role_val}
    )
    return Token(access_token=access_token, role=RoleEnum(role_val), user_id=user.id)


@router.post("/login", response_model=Token, summary="Iniciar sesión (JSON) y obtener JWT")
def login(credentials: LoginRequest, db: Session = Depends(get_db)):
    """Autenticación JWT para los 5 perfiles de usuario."""
    user = _authenticate_user(db, credentials.email, credentials.password)
    return _build_token_response(user)


@router.post("/token", response_model=Token, summary="OAuth2 Token (Swagger Authorize)")
def login_oauth2(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    """Endpoint compatible con OAuth2PasswordRequestForm para el botón Authorize de Swagger."""
    user = _authenticate_user(db, form_data.username, form_data.password)
    return _build_token_response(user)


@router.post("/logout", summary="Cerrar sesión (stateless JWT)")
def logout():
    """Confirmación de cierre de sesión para el cliente frontend."""
    return {"message": "Sesión cerrada correctamente"}


@router.get("/me", response_model=UserOut, summary="Perfil del usuario autenticado")
def read_current_user(current_user: User = Depends(get_current_user)):
    return current_user


@router.get(
    "/users",
    response_model=list[UserOut],
    dependencies=[Depends(require_roles(RoleEnum.ADMIN))],
    summary="Listar usuarios (Solo Administrador)",
)
def list_users(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    """RF-11: Listado de usuarios registrados en la plataforma."""
    return db.query(User).order_by(User.id.asc()).offset(skip).limit(limit).all()


@router.get(
    "/users/{user_id}",
    response_model=UserOut,
    summary="Obtener detalle de usuario",
)
def get_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role != RoleEnum.ADMIN and current_user.id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No tiene permisos para consultar este usuario",
        )
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Usuario no encontrado")
    return user


@router.post(
    "/users",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_roles(RoleEnum.ADMIN))],
    summary="Crear usuario (Solo Administrador)",
)
def create_user(user_in: UserCreate, db: Session = Depends(get_db)):
    """RF-11: Gestión de usuarios y asignación de roles."""
    existing = db.query(User).filter(User.email == user_in.email).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ya existe un usuario registrado con ese correo electrónico",
        )
    raw_password = user_in.password or "Temporal123!"
    user = User(
        email=user_in.email,
        full_name=user_in.full_name,
        hashed_password=get_password_hash(raw_password),
        role=user_in.role,
        department=user_in.department,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.put(
    "/users/{user_id}",
    response_model=UserOut,
    dependencies=[Depends(require_roles(RoleEnum.ADMIN))],
    summary="Actualizar usuario, rol o estado (Solo Administrador)",
)
def update_user(
    user_id: int,
    user_in: UserUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(RoleEnum.ADMIN)),
):
    """RF-11: Asignación de roles/permisos y activación/desactivación de usuarios."""
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Usuario no encontrado")

    if user_id == current_user.id and user_in.is_active is False:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No puedes desactivar tu propia cuenta de administrador",
        )

    if user_in.full_name is not None:
        user.full_name = user_in.full_name
    if user_in.role is not None:
        user.role = user_in.role
    if user_in.department is not None:
        user.department = user_in.department
    if user_in.is_active is not None:
        user.is_active = user_in.is_active

    db.commit()
    db.refresh(user)
    return user


@router.patch(
    "/users/{user_id}/password",
    summary="Cambiar contraseña de usuario",
)
def change_password(
    user_id: int,
    payload: UserPasswordChange,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """RF-11: Cambio de contraseña por el propio usuario o restablecimiento por Administrador."""
    is_admin = current_user.role == RoleEnum.ADMIN
    if not is_admin and current_user.id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No tiene permisos para cambiar la contraseña de otro usuario",
        )

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Usuario no encontrado")

    if not is_admin:
        if not payload.current_password or not verify_password(payload.current_password, user.hashed_password):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="La contraseña actual es incorrecta",
            )

    user.hashed_password = get_password_hash(payload.new_password)
    db.commit()
    return {"message": "Contraseña actualizada correctamente"}


@router.delete(
    "/users/{user_id}",
    status_code=status.HTTP_200_OK,
    summary="Eliminar usuario (Solo Administrador)",
)
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(RoleEnum.ADMIN)),
):
    if current_user.id == user_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No puedes eliminar tu propia cuenta",
        )
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Usuario no encontrado")

    db.delete(user)
    db.commit()
    return {"message": "Usuario eliminado correctamente"}


@router.post(
    "/backups",
    response_model=BackupTriggerResponse,
    dependencies=[Depends(require_roles(RoleEnum.ADMIN))],
    summary="Ejecutar respaldo manual de base de datos (Solo Administrador)",
)
def trigger_backup(db: Session = Depends(get_db)):
    """RF-11: Respaldo de base de datos PostGIS / exportación lógica."""
    return run_database_backup(db)


@router.get(
    "/backups",
    response_model=list[BackupInfo],
    dependencies=[Depends(require_roles(RoleEnum.ADMIN))],
    summary="Listar respaldos disponibles (Solo Administrador)",
)
def get_backups():
    """RF-11: Historial de respaldos generados."""
    return list_backups()


@router.get(
    "/audit-simulations",
    dependencies=[Depends(require_roles(RoleEnum.ADMIN))],
    summary="Auditoría de simulaciones ejecutadas (Solo Administrador)",
)
def list_simulation_audits(db: Session = Depends(get_db)):
    """RF-11: Registro de auditoría de simulaciones ejecutadas."""
    from app.models.simulation import Simulation

    sims = db.query(Simulation).order_by(Simulation.created_at.desc()).limit(200).all()
    return [
        {
            "id": str(s.id),
            "parcelId": str(s.parcel_id),
            "parcelName": s.parcel.name if s.parcel else f"Parcela #{s.parcel_id}",
            "analystName": s.executed_by.full_name if s.executed_by else "Sistema / Analista",
            "executedAt": s.created_at.isoformat() if s.created_at else "",
            "method": s.method or "SCS-CN",
            "rainfallMm": s.precipitation_mm,
            "durationHours": s.duration_h or 1.0,
            "runoffVolumeM3": s.runoff_volume_m3,
            "peakDischargeM3s": s.peak_flow_m3_s,
            "computeDurationSec": 0.4,
            "provenance": "estimated",
        }
        for s in sims
    ]


@router.get(
    "/backups/{filename}",
    dependencies=[Depends(require_roles(RoleEnum.ADMIN))],
    summary="Descargar archivo de respaldo (Solo Administrador)",
)
def download_backup(filename: str):
    try:
        path = get_backup_file_path(filename)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    return FileResponse(path=str(path), filename=path.name)
