from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.core.security import RoleEnum


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: RoleEnum
    user_id: int


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(..., min_length=2, max_length=255)
    password: Optional[str] = Field("Temporal123!", min_length=6, max_length=128)
    role: RoleEnum = RoleEnum.VIEWER
    department: Optional[str] = Field(None, max_length=255)


class UserUpdate(BaseModel):
    full_name: Optional[str] = Field(None, min_length=2, max_length=255)
    role: Optional[RoleEnum] = None
    department: Optional[str] = Field(None, max_length=255)
    is_active: Optional[bool] = None


class UserPasswordChange(BaseModel):
    current_password: Optional[str] = None
    new_password: str = Field(..., min_length=6, max_length=128)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    full_name: str
    role: RoleEnum
    department: Optional[str] = None
    is_active: bool
    last_login: Optional[datetime] = None
    created_at: Optional[datetime] = None


class BackupInfo(BaseModel):
    filename: str
    size_bytes: int
    created_at: str


class BackupTriggerResponse(BaseModel):
    filename: str
    method: str
    size_bytes: int
    created_at: str
