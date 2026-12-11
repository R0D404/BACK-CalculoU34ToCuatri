from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from passlib.context import CryptContext
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.API_V1_STR}/auth/token", auto_error=False)


class RoleEnum(str, Enum):
    ADMIN = "admin"              # Administrador
    TECHNICIAN = "technician"    # Técnico Agrícola
    ANALYST = "analyst"          # Analista Hidrológico
    PRODUCER = "producer"        # Productor Agrícola
    VIEWER = "viewer"            # Usuario de Consulta


ALL_ROLES = (
    RoleEnum.ADMIN,
    RoleEnum.TECHNICIAN,
    RoleEnum.ANALYST,
    RoleEnum.PRODUCER,
    RoleEnum.VIEWER,
)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_access_token(token: str) -> dict:
    try:
        return jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token inválido o expirado",
            headers={"WWW-Authenticate": "Bearer"},
        )


def get_current_user(
    token: Optional[str] = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
):
    """Obtiene el usuario autenticado activo desde la base de datos."""
    from app.models.user import User

    if not token:
        if settings.ALLOW_OPEN_ACCESS:
            open_user = (
                db.query(User)
                .filter(User.email == settings.FIRST_SUPERUSER_EMAIL, User.is_active.is_(True))
                .first()
            )
            if not open_user:
                open_user = (
                    db.query(User)
                    .filter(User.role == RoleEnum.ADMIN, User.is_active.is_(True))
                    .first()
                )
            if open_user:
                return open_user
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="No autenticado",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_access_token(token)
    user_id = payload.get("user_id")
    email = payload.get("sub")

    if user_id is None and email is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credenciales de token inválidas",
            headers={"WWW-Authenticate": "Bearer"},
        )

    query = db.query(User)
    user = query.filter(User.id == user_id).first() if user_id else query.filter(User.email == email).first()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario no encontrado",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Usuario inactivo",
        )
    return user


def require_roles(*allowed_roles: RoleEnum):
    """Dependencia RBAC para restringir endpoints por perfil de usuario."""
    allowed_values = {r.value for r in allowed_roles}

    def role_checker(current_user=Depends(get_current_user)):
        user_role = current_user.role.value if isinstance(current_user.role, RoleEnum) else str(current_user.role)
        if user_role not in allowed_values:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="No tiene permisos suficientes para esta operación",
            )
        return current_user

    return role_checker
