"""Konfiguráció: kizárólag környezeti változókból (pydantic-settings)."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    service_name: str = "orszem"
    log_level: str = "INFO"

    # Az adatbázis-URL darabokból áll össze, így K8s-ben elég a jelszót Secretből adni.
    database_host: str = "localhost"
    database_port: int = 5432
    database_name: str = "orszem"
    database_user: str = "orszem"
    database_password: str = ""
    redis_url: str = "redis://localhost:6379/0"

    min_interval_seconds: int = Field(default=10, ge=1)
    scheduler_tick_seconds: float = Field(default=1.0, gt=0)
    scheduler_batch_size: int = Field(default=100, ge=1)
    check_user_agent: str = "orszem/1.0"

    webhook_backoff_base_seconds: float = Field(default=2.0, gt=0)
    webhook_max_attempts: int = Field(default=5, ge=1)
    webhook_timeout_seconds: float = Field(default=5.0, gt=0)
    # Ennyi ideig "bérli" a scheduler a sorba tett kézbesítést; ha a worker közben
    # meghal, a bérlet lejárta után a scheduler újra sorba teszi.
    webhook_lease_seconds: float = Field(default=30.0, gt=0)

    # SSRF-védelem (ADR-0005): host-regex, amelyre teljes egyezés kell.
    target_allowlist: str = ""

    # Csak a `cli ensure-bootstrap-key` olvassa; hash-elve kerül a DB-be.
    bootstrap_api_key: str = ""

    # A worker és a scheduler saját üzemeltetési portja (/metrics, /healthz, /readyz).
    ops_port: int = 9100
    heartbeat_max_age_seconds: float = Field(default=60.0, gt=0)

    @property
    def database_url(self) -> URL:
        return URL.create(
            "postgresql+psycopg",
            username=self.database_user,
            password=self.database_password,
            host=self.database_host,
            port=self.database_port,
            database=self.database_name,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
