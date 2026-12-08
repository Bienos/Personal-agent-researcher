"""Runtime configuration. All settings come from environment variables so the
same code runs locally, in CI and on Render. Nothing here holds secrets by default."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _env(name: str, default: str | None = None) -> str | None:
    v = os.environ.get(name)
    return v if v not in (None, "") else default


@dataclass(frozen=True)
class Settings:
    db_path: Path = field(default_factory=lambda: Path(_env("DOS_DB_PATH", str(ROOT / "data" / "intel.db"))))
    raw_dir: Path = field(default_factory=lambda: Path(_env("DOS_RAW_DIR", str(ROOT / "data" / "raw"))))
    timezone: str = field(default_factory=lambda: _env("DOS_TIMEZONE", "Europe/Warsaw"))
    paeval_base: str = field(default_factory=lambda: _env("DOS_PAEVAL_BASE", "https://paeval.com"))
    user_agent: str = field(default_factory=lambda: _env("DOS_USER_AGENT", "DoddyIntelligenceOS/0.1 (research; respectful crawler)"))
    # Optional provider credentials. Absent keys disable the provider, never crash.
    anthropic_api_key: str | None = field(default_factory=lambda: _env("ANTHROPIC_API_KEY"))
    anthropic_base_url: str = field(default_factory=lambda: _env("DOS_ANTHROPIC_BASE_URL", "https://api.anthropic.com"))
    exa_api_key: str | None = field(default_factory=lambda: _env("EXA_API_KEY"))
    github_token: str | None = field(default_factory=lambda: _env("DOS_GITHUB_TOKEN"))
    # Model routing: economical vs capable models.
    model_fast: str = field(default_factory=lambda: _env("DOS_MODEL_FAST", "claude-haiku-5-5"))
    model_deep: str = field(default_factory=lambda: _env("DOS_MODEL_DEEP", "claude-opus-5-5"))
    model_default: str = field(default_factory=lambda: _env("DOS_MODEL_DEFAULT", "claude-sonnet-5-5"))
    daily_llm_budget_usd: float = field(default_factory=lambda: float(_env("DOS_DAILY_LLM_BUDGET_USD", "5")))
    # Simple shared-secret auth for write endpoints. If unset, writes are allowed
    # only from localhost (development).
    api_token: str | None = field(default_factory=lambda: _env("DOS_API_TOKEN"))
    web_dist: Path = field(default_factory=lambda: Path(_env("DOS_WEB_DIST", str(ROOT / "web" / "dist"))))
    doddy_repo_path: Path = field(default_factory=lambda: Path(_env("DOS_DODDY_REPO", "/home/user/bienos/doddy.2")))


settings = Settings()


def pseudonym_key() -> bytes:
    """Secret for author pseudonyms: DOS_PSEUDONYM_KEY, else a random key generated once next to the database."""
    k = os.environ.get("DOS_PSEUDONYM_KEY")
    if k:
        return k.encode()
    f = settings.db_path.parent / ".pseudonym_key"
    if not f.exists():
        import secrets
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(secrets.token_hex(32))
        f.chmod(0o600)
    return f.read_text().strip().encode()
