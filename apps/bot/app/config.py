from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    gcp_project: str
    gcp_region: str = "asia-south1"
    admin_bearer: str
    discord_bot_token: str = "unset"
    pubsub_topic: str = "apogee-jobs"
    port: int = 8080


settings = Settings()
