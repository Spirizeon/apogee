from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    gcp_project: str
    gcp_region: str = "asia-south1"
    vertex_location: str = "global"
    vertex_model: str = "gemini-3.8-flash"
    vertex_escalate_model: str = "gemini-3.8-flash"
    gemini_api_key: str = ""
    apogee_allow_local_sandbox: bool = False
    discord_bot_token: str = "unset"
    port: int = 8080


settings = Settings()
