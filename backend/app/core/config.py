"""Application settings, read from environment variables (see .env.example)."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[3]  # .../loadforge


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(ROOT_DIR / ".env"), extra="ignore")

    database_url: str = f"sqlite:///{(ROOT_DIR / 'loadforge.db').as_posix()}"
    scripts_dir: Path = ROOT_DIR / "generated_scripts"
    reports_dir: Path = ROOT_DIR / "reports"
    frontend_dist: Path = ROOT_DIR / "frontend" / "dist"

    k6_binary: str = "k6"
    # Safety limits (enforced by the API, never by the frontend alone)
    max_vus: int = 200
    max_browser_vus: int = 5
    max_duration_seconds: int = 3600  # total planned test time incl. ramps
    max_concurrent_runs: int = 2
    execution_grace_seconds: int = 60  # extra time before a run is force-killed
    allow_private_targets: bool = False  # SSRF protection: localhost / private IPs

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    log_level: str = "INFO"
    access_token: str = ""  # if set, every /api call (except /api/health) needs this token

    # Optional AI insights (OpenAI-compatible or Anthropic). Works without a key.
    llm_provider: str = "openai"  # openai | anthropic
    llm_api_key: str = ""
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.scripts_dir.mkdir(parents=True, exist_ok=True)
    s.reports_dir.mkdir(parents=True, exist_ok=True)
    return s
