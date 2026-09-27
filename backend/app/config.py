from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_database_url: str = "sqlite:///./data/clinic.db"
    app_task_mode: str = "inline"
    app_storage_dir: str = "./data/audio"
    app_cors_origins: str = "http://localhost:5173"
    app_demo_auth: bool = False
    app_demo_doctor_id: str = "demo-doctor"
    app_emr_writeback_enabled: bool = False
    celery_broker_url: str = "redis://localhost:6379/0"
    ai_chat_base_url: str = ""
    ai_chat_api_key: str = ""
    ai_chat_model: str = ""
    ai_asr_url: str = ""
    ai_asr_api_key: str = ""
    ai_asr_model: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
