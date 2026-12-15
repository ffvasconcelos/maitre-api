from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    postgres_db: str
    postgres_user: str
    postgres_password: str
    postgres_host: str
    postgres_port: int
    oauth_issuer: str = "http://127.0.0.1:8080/realms/maitre"
    oauth_audience: str = "maitre-api"
    oauth_swagger_client_id: str = "maitre-swagger"
    oauth_jwks_url: str | None = None
    keycloak_creator_secret: SecretStr | None = None
    sql_echo: bool = False
    sql_echo_pool: bool = False

    @property
    def database_url(self) -> URL:
        return URL.create(
            "postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password,
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )
