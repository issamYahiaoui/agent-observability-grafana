"""Settings, read from the environment (prefix BEACON_) and validated with pydantic-settings."""

from pathlib import Path

from pydantic import Field, HttpUrl
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="BEACON_", extra="ignore", env_ignore_empty=True)

    otlp_endpoint: HttpUrl = Field(
        default=HttpUrl("http://localhost:4318"), description="Beacon collector, OTLP/HTTP"
    )
    tempo_url: HttpUrl = Field(default=HttpUrl("http://localhost:3200"))
    fixtures_dir: Path = Path("fixtures")
    sample_interval_s: float = Field(default=10.0, gt=0)
    sample_runs_per_fixture: int = Field(default=1, ge=1, le=50)
    git_commit: str = Field(default="unknown", description="Commit that replayed scores are attributed to")
    scorer: str = Field(
        default="auto",
        pattern=r"^(auto|rule|trail|[\w.]+:\w+)$",
        description='"auto" (trajassert when installed, else "rule"), "rule", "trail", or "module:function"',
    )
    trail_max_steps: int = Field(default=20, ge=1, description="trajassert max_steps limit")
    trail_cost_under_usd: float | None = Field(default=None, gt=0)
    trail_input_tokens_under: int | None = Field(default=None, ge=0)
    trail_output_tokens_under: int | None = Field(default=None, ge=0)
    trail_step_ms_under: float | None = Field(default=None, gt=0)
