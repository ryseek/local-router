from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration; every field overridable by same-named env var."""

    model_config = SettingsConfigDict(env_prefix="", extra="ignore")

    database_url: str = "postgresql+asyncpg://router:router@localhost:5432/router"
    upstream_connect_timeout_s: float = 10.0
    upstream_read_timeout_s: float = 600.0
    discover_timeout_s: float = 5.0
    static_dir: str = "web/dist"


@lru_cache
def get_settings() -> Settings:
    return Settings()
