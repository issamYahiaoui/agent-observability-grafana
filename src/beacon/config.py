"""Settings, read from the environment (prefix BEACON_) and validated with pydantic-settings."""

from pathlib import Path
from typing import Self

from pydantic import Field, HttpUrl, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from beacon.domain.findings import FindingSettings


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


class LokiSettings(BaseSettings):
    """Where messages and findings are kept."""

    model_config = SettingsConfigDict(env_prefix="BEACON_", extra="ignore", env_ignore_empty=True)

    loki_url: HttpUrl = Field(default=HttpUrl("http://localhost:3100"))
    loki_tenant: str = Field(default="", description="X-Scope-OrgID, for a Loki with several tenants")
    loki_username: str = Field(default="", description="Basic auth user, when Loki sits behind it")
    loki_password: SecretStr = SecretStr("")


class RuleSettings(BaseSettings):
    """When each failure rule speaks up."""

    model_config = SettingsConfigDict(env_prefix="BEACON_RULE_", extra="ignore", env_ignore_empty=True)

    repeated_calls: int = Field(default=3, ge=2, description="Same tool, same arguments, in one run")
    failures_in_a_row: int = Field(default=3, ge=1, description="The same tool failing again and again")
    cost_budget_usd: float = Field(default=1.0, gt=0, description="One run, sub-agents included")
    max_steps: int = Field(default=50, ge=1, description="Model and tool calls of one agent run")
    context_share: float = Field(default=0.8, gt=0, le=1, description="Share of the context window used")

    def limits(self) -> FindingSettings:
        return FindingSettings(**self.model_dump())


class ServeSettings(LokiSettings):
    """`beacon serve`: where it listens and what it does."""

    serve_host: str = Field(default="127.0.0.1", description="Address to listen on; 0.0.0.0 in a container")
    serve_port: int = Field(default=4320, ge=1, le=65535)
    serve_max_body_mb: int = Field(default=16, ge=1, le=256, description="Larger requests get a 413")
    capture_content: bool = Field(default=False, description="Keep messages; must match the collector")
    agento11y_token: SecretStr = Field(
        default=SecretStr(""), description="Accept HTTP uploads from agento11y SDKs that send this token"
    )


class ScoreSettings(BaseSettings):
    """Scoring finished runs with a model of your own. Off while the rate is 0."""

    model_config = SettingsConfigDict(env_prefix="BEACON_SCORE_", extra="ignore", env_ignore_empty=True)

    rate: float = Field(default=0, ge=0, le=1, description="Share of finished runs that are scored")
    base_url: HttpUrl | None = Field(default=None, description="OpenAI-compatible, e.g. https://host/v1")
    api_key: SecretStr = SecretStr("")
    model: str = ""
    daily_tokens: int = Field(default=200_000, ge=1, description="Per UTC day, input and output")

    @model_validator(mode="after")
    def _say_where_messages_go(self) -> Self:
        if self.rate > 0 and (self.base_url is None or not self.model):
            raise ValueError("scoring needs BEACON_SCORE_BASE_URL and BEACON_SCORE_MODEL")
        return self
