from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    zincsearch_url: str
    file_root_path: str
    secret_key: str
    database_path: Path
    host: str
    port: int
    zincsearch_verify_tls: bool
    default_page_size: int
    max_page_size: int
    history_limit: int
    request_timeout_seconds: float


def load_settings() -> Settings:
    load_dotenv(PROJECT_ROOT / ".env")

    database_path = resolve_project_path(env("DATABASE_PATH", "data/zinsearch_ui.sqlite3"))
    default_page_size = env_int("DEFAULT_PAGE_SIZE", 50)
    max_page_size = max(default_page_size, env_int("MAX_PAGE_SIZE", 200))

    return Settings(
        zincsearch_url=env("ZINCSEARCH_URL", "http://localhost:4080").rstrip("/"),
        file_root_path=env("FILE_ROOT_PATH", ""),
        secret_key=env("SECRET_KEY", secrets.token_urlsafe(32)),
        database_path=database_path,
        host=env("HOST", "0.0.0.0"),
        port=env_int("PORT", 5000),
        zincsearch_verify_tls=env_bool("ZINCSEARCH_VERIFY_TLS", True),
        default_page_size=default_page_size,
        max_page_size=max_page_size,
        history_limit=env_int("HISTORY_LIMIT", 50),
        request_timeout_seconds=env_float("REQUEST_TIMEOUT_SECONDS", 20.0),
    )


def env(name: str, default: str) -> str:
    return os.getenv(name, default).strip()


def env_int(name: str, default: int) -> int:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    try:
        return int(raw_value)
    except ValueError:
        return default


def env_float(name: str, default: float) -> float:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    try:
        return float(raw_value)
    except ValueError:
        return default


def env_bool(name: str, default: bool) -> bool:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    return raw_value.strip().lower() in {"1", "true", "yes", "on"}


def resolve_project_path(value: str) -> Path:
    path = Path(value)
    if path.is_absolute():
        return path
    return PROJECT_ROOT / path
