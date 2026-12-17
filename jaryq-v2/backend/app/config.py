from pathlib import Path
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BASE_DIR.parent
UPLOADS_DIR = ROOT_DIR / "uploads"
LOGS_DIR = ROOT_DIR / "logs"
FONTS_DIR = BASE_DIR / "app" / "fonts"
FRONTEND_DIST_DIR = ROOT_DIR / "frontend" / "dist"


class Settings(BaseSettings):
    APP_PORT: int = 8090
    JWT_SECRET: str = "jaryq_v2_secret_key_change_in_prod"
    JWT_EXPIRE_HOURS: int = 24
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8090,http://127.0.0.1:8090"

    POSTGRES_DSN: str = "postgresql+psycopg://postgres:password@localhost:5432/jaryq_v2"
    LEGACY_POSTGRES_DSN: str = "postgresql+psycopg://postgres:password@localhost:5432/ECOTEC"
    MSSQL_ODBC_CONN: str = (
        "DRIVER={ODBC Driver 17 for SQL Server};SERVER=localhost,1433;"
        "DATABASE=ENERGY;UID=sa;PWD=password;TrustServerCertificate=yes;"
    )

    SOAP_ENDPOINT: str = "http://localhost:1081/soap/IRemoteEnergy"
    SOAP_LOGIN: str = "admin"
    SOAP_PASSWORD: str = ""
    SOAP_SRV_LOGIN: str = "admin"
    SOAP_SRV_PASSWORD: str = ""

    SMTP_HOST: str = "mail.oraljaryq.kz"
    SMTP_PORT: int = 587
    SMTP_USER: str = "info@oraljaryq.kz"
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = "info@oraljaryq.kz"

    TELEGRAM_BOT_TOKEN: str = ""
    SYNC_INTERVAL_SECONDS: int = 45
    CITY_LAT: float = 51.233175
    CITY_LON: float = 51.417403
    CITY_TZ: str = "Asia/Aqtobe"

    MCC_DEFAULT_SCHEDULE_ID: int = 3
    MCC_ISS_LOGS_DIR: str = r"C:\Program Files (x86)\MCC Energy 6\Services\ISS\Logs"
    MCC_SM_LOGS_DIR: str = r"C:\Program Files (x86)\MCC Energy 6\Services\Logs"

    MAX_UPLOAD_MB: int = 10
    LOGIN_RATE_LIMIT_PER_MIN: int = 10
    LOG_LEVEL: str = "INFO"

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origins_list(self) -> List[str]:
        raw = (self.CORS_ORIGINS or "").strip()
        if not raw or raw == "*":
            return []
        return [x.strip() for x in raw.split(",") if x.strip()]


settings = Settings()
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
LOGS_DIR.mkdir(parents=True, exist_ok=True)
