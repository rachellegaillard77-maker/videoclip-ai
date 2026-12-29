from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    media_dir: Path = Path("./media")
    max_upload_mb: int = 500
    max_video_seconds: int = 3600
    media_ttl_hours: int = 24
    allowed_origins: str = "http://localhost:3000"
    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"
    whisper_api_url: str | None = None
    whisper_api_key: SecretStr | None = None
    whisper_model: str = "Systran/faster-whisper-small"
    whisper_timeout_seconds: int = 1800

    model_config = SettingsConfigDict(env_file="../.env", env_ignore_empty=True, extra="ignore")

    @property
    def origins(self) -> list[str]:
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
