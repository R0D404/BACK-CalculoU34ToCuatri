from pydantic import ConfigDict
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    model_config = ConfigDict(env_file=".env", case_sensitive=True)

    PROJECT_NAME: str = "Plataforma de Análisis de Escurrimiento Superficial"
    API_V1_STR: str = "/api/v1"

    DATABASE_URL: str = "postgresql+psycopg2://postgres:postgres@localhost:5432/escurrimiento_db"

    SECRET_KEY: str = "CHANGE_THIS_SECRET_KEY_IN_PRODUCTION"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    BACKEND_CORS_ORIGINS: list[str] = ["http://localhost:5173", "http://localhost:3000"]

    # Usuario Administrador inicial (semilla)
    FIRST_SUPERUSER_EMAIL: str = "admin@escurrimiento.local"
    FIRST_SUPERUSER_PASSWORD: str = "Admin1234!"
    FIRST_SUPERUSER_NAME: str = "Administrador Principal"

    # Acceso abierto sin pantalla de inicio de sesión
    ALLOW_OPEN_ACCESS: bool = True

    # Respaldos programados (RF-11)
    BACKUP_DIR: str = "./backups"
    ENABLE_SCHEDULED_BACKUPS: bool = False
    BACKUP_INTERVAL_HOURS: int = 24


settings = Settings()
