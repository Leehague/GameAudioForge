"""Environment-based runtime configuration (no hardcoded secrets)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class AppConfig:
    """Resolved runtime settings loaded from environment variables / .env."""

    staging_dir: Path
    default_export_format: str
    modal_endpoint_url: str | None
    modal_api_token: str | None
    modal_timeout_sec: float

    @classmethod
    def from_env(
        cls,
        *,
        env_file: Path | None = None,
        staging_dir_override: Path | None = None,
    ) -> "AppConfig":
        if env_file is not None:
            load_dotenv(dotenv_path=env_file, override=False)
        else:
            load_dotenv(override=False)

        staging_raw = (
            str(staging_dir_override)
            if staging_dir_override is not None
            else os.getenv("GAF_STAGING_DIR", "audio_staging")
        )
        timeout_raw = os.getenv("GAF_MODAL_TIMEOUT_SEC", "180")
        try:
            timeout_sec = float(timeout_raw)
        except ValueError:
            timeout_sec = 180.0

        endpoint = (os.getenv("MODAL_ENDPOINT_URL") or "").strip() or None
        token = (os.getenv("MODAL_API_TOKEN") or "").strip() or None
        export_fmt = (os.getenv("GAF_DEFAULT_EXPORT_FORMAT") or "jangbaek").strip().lower()

        return cls(
            staging_dir=Path(staging_raw),
            default_export_format=export_fmt,
            modal_endpoint_url=endpoint,
            modal_api_token=token,
            modal_timeout_sec=timeout_sec,
        )
