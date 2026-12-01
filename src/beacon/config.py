"""Settings, read from the environment (prefix BEACON_) and validated with pydantic-settings."""

from pathlib import Path

from pydantic import Field, HttpUrl
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="BEACON_", extra="ignore")

    otlp_endpoint: HttpUrl = Field(
        default=HttpUrl("http://localhost:4318"), description="Beacon collector, OTLP/HTTP"
    )
    tempo_url: HttpUrl = Field(default=HttpUrl("http://localhost:3200"))
    fixtures_dir: Path = Path("fixtures")
    sample_interval_s: float = Field(default=10.0, gt=0)
    sample_runs_per_fixture: int = Field(default=1, ge=1, le=50)
    git_commit: str = Field(default="unknown", description="Commit that replayed scores are attributed to")
    scorer: str = Field(default="rule", description='"rule" or "module:function" for agent-trajectory-evals')
