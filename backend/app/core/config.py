from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    app_env: str = "development"
    database_url: str = "sqlite:///./data/dev.db"
    storage_root: Path = Path("data/audio")
    redis_url: str = "redis://localhost:6379/0"
    task_mode: str = "local"  # local CLI worker or celery; never run ASR in HTTP requests
    asr_provider: str = "demo"
    asr_model: str = "Qwen/Qwen3-ASR-1.7B"
    asr_aligner: str = "Qwen/Qwen3-ForcedAligner-0.6B"
    asr_device: str = "cuda:0"
    asr_language: str = "Chinese"
    asr_slice_seconds: int = 240
    session_hours: int = 8
    session_idle_seconds: int = 1800
    cookie_secure: bool = False
    trusted_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8080,http://127.0.0.1:8080"
    max_recording_seconds: int = 3600
    max_chunk_bytes: int = 2 * 1024 * 1024
    max_audio_bytes: int = 40 * 1024 * 1024
    recording_lease_seconds: int = 120
    job_lease_seconds: int = 180
    job_max_attempts: int = 3
    task_dispatch_limit: int = 8
    task_redelivery_seconds: int = 300
    db_pool_size: int = 10
    db_max_overflow: int = 5
    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"

    @model_validator(mode="after")
    def production_config(self):
        if self.task_mode not in {"local", "celery"} or self.asr_provider not in {"demo", "qwen"}:
            raise ValueError("Invalid task_mode or asr_provider")
        if self.app_env == "production":
            if not self.cookie_secure or self.database_url.startswith("sqlite"):
                raise ValueError("Production requires PostgreSQL and COOKIE_SECURE=true")
            if self.asr_provider == "demo":
                raise ValueError("Demo ASR must not be enabled in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
