"""Configuration loader for Monobot."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
PUBLIC_DIR = ROOT_DIR / "public"
DOCS_DIR = ROOT_DIR / "docs"


def _parse_csv(raw: str) -> list[str]:
    return [item.strip().rstrip("/") for item in raw.split(",") if item.strip()]


@dataclass
class Settings:
    host: str = field(default_factory=lambda: os.getenv("MONOBOT_HOST", "0.0.0.0"))
    port: int = field(default_factory=lambda: int(os.getenv("MONOBOT_PORT", "8787")))
    data_dir: Path = field(
        default_factory=lambda: Path(os.getenv("MONOBOT_DATA", str(ROOT_DIR / "data")))
    )
    public_url: str = field(
        default_factory=lambda: os.getenv("MONOBOT_PUBLIC_URL", "").strip().rstrip("/")
    )
    extra_origins: list[str] = field(
        default_factory=lambda: _parse_csv(os.getenv("MONOBOT_ORIGINS", ""))
    )
    llm_base_url: str = field(
        default_factory=lambda: os.getenv("MONOBOT_LLM_BASE_URL", "").strip().rstrip("/")
    )
    llm_api_key: str = field(
        default_factory=lambda: os.getenv("MONOBOT_LLM_API_KEY", "").strip()
    )
    llm_model: str = field(
        default_factory=lambda: os.getenv("MONOBOT_LLM_MODEL", "").strip()
    )
    password: str = field(
        default_factory=lambda: os.getenv("MONOBOT_PASSWORD", "").strip()
    )
    session_ttl_seconds: int = 30 * 24 * 3600
    pairing_ttl_seconds: int = 5 * 60
    claim_ttl_seconds: int = 15 * 60
    signal_wait_seconds: int = 24
    # Runtime-updated when a quick tunnel starts
    tunnel_url: str = ""

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "monobot.db"

    @property
    def owner_key_path(self) -> Path:
        return self.data_dir / "owner.key"

    @property
    def muse_key_path(self) -> Path:
        return self.data_dir / "muse.key"

    def effective_public_url(self) -> str:
        return (self.tunnel_url or self.public_url or f"http://localhost:{self.port}").rstrip("/")


def load_settings() -> Settings:
    s = Settings()
    s.ensure_dirs()
    return s
