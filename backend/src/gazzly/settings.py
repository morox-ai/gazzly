from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class DatabaseSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="GAZZLY_DB_")

    host: str = "127.0.0.1"
    port: int = 5432
    user: str = "gazzly"
    password: SecretStr
    name: str = "gazzly"

    @property
    def url(self) -> URL:
        return URL.create(
            "postgresql+asyncpg",
            username=self.user,
            password=self.password.get_secret_value(),
            host=self.host,
            port=self.port,
            database=self.name,
        )


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="GAZZLY_")

    database: DatabaseSettings = Field(default_factory=lambda: load_database_settings())
    secret_key: SecretStr = Field(min_length=32)
    public_url: str = "http://localhost:8080"
    google_client_id: str = ""
    google_client_secret: SecretStr = SecretStr("")
    openrouter_api_key: SecretStr = SecretStr("")
    embedding_model: str = "qwen/qwen3-embedding-8b"
    story_similarity: float = 0.77
    translated_story_similarity: float = 0.675
    codex_model: str = "gpt-6.2-sol"
    codex_effort: str = "high"
    catalog_disabled: str = ""

    @property
    def google_redirect_uri(self) -> str:
        return f"{self.public_url}/api/auth/google/callback"

    @property
    def google_configured(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret.get_secret_value())

    @property
    def disabled_sites(self) -> set[str]:
        return {site.strip() for site in self.catalog_disabled.split(",") if site.strip()}

    @property
    def secure_cookies(self) -> bool:
        return self.public_url.startswith("https://")


def load_database_settings() -> DatabaseSettings:
    return DatabaseSettings.model_validate({})


def load_settings() -> Settings:
    return Settings.model_validate({})
