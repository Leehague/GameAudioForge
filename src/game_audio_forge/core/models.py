"""Core Pydantic domain models for generation, DSP metrics, staging, and export."""

from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

AudioCategory = Literal["bgm", "sfx", "ui", "ambience"]
StagingStatus = Literal["pending", "approved", "rejected"]
ExportFormat = Literal["jangbaek", "universal"]

_ID_PATTERN = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,127}$")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def default_duration_for_category(category: AudioCategory) -> float:
    if category in ("bgm", "ambience"):
        return 30.0
    if category == "ui":
        return 0.8
    return 2.0


def default_loop_for_category(category: AudioCategory) -> bool:
    return category in ("bgm", "ambience")


def default_volume_for_category(category: AudioCategory) -> float:
    if category == "bgm":
        return 0.85
    if category == "ambience":
        return 0.65
    if category == "ui":
        return 0.70
    return 0.85


class AssetRequest(BaseModel):
    """Input specification for generating and post-processing a single game audio asset."""

    id: str
    category: AudioCategory
    prompt: str
    name: str | None = None
    duration_sec: float | None = None
    seed: int | None = None
    steps: int = Field(default=100, ge=1, le=250)
    cfg_scale: float = Field(default=7.0, ge=1.0, le=20.0)
    provider: str = "modal"
    variant_of: str | None = None

    # Optional game-runtime metadata overrides (used by exporters like jangbaek_audio_v1)
    volume: float | None = Field(default=None, ge=0.0, le=2.0)
    bpm: int | None = Field(default=None, ge=20, le=300)
    loop: bool | None = None
    loop_start_sec: float = Field(default=0.0, ge=0.0)
    loop_end_sec: float | None = Field(default=None, ge=0.0)
    fade_in_sec: float | None = Field(default=None, ge=0.0)
    fade_out_sec: float | None = Field(default=None, ge=0.0)
    pitch_min: float | None = Field(default=None, gt=0.0, le=4.0)
    pitch_max: float | None = Field(default=None, gt=0.0, le=4.0)
    cooldown_sec: float | None = Field(default=None, ge=0.0)
    max_voices: int | None = Field(default=None, ge=1, le=64)

    # Optional DSP overrides
    target_lufs: float | None = None
    crossfade_sec: float | None = Field(default=None, ge=0.0, le=10.0)
    trim_silence: bool | None = None

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        if not _ID_PATTERN.match(value):
            raise ValueError(
                f"Invalid asset id '{value}': use letters, digits, underscores, or hyphens."
            )
        return value

    @field_validator("variant_of")
    @classmethod
    def validate_variant_of(cls, value: str | None) -> str | None:
        if value is not None and not _ID_PATTERN.match(value):
            raise ValueError(
                f"Invalid variant_of '{value}': use letters, digits, underscores, or hyphens."
            )
        return value

    def resolved_name(self) -> str:
        return self.name.strip() if self.name and self.name.strip() else self.id

    def resolved_duration(self) -> float:
        return self.duration_sec if self.duration_sec is not None else default_duration_for_category(self.category)

    def resolved_loop(self) -> bool:
        return self.loop if self.loop is not None else default_loop_for_category(self.category)

    def resolved_volume(self) -> float:
        return self.volume if self.volume is not None else default_volume_for_category(self.category)


class DspMetrics(BaseModel):
    """Measured acoustic & processing statistics produced by the DSP layer."""

    sample_rate: int
    channels: int
    input_duration_sec: float
    output_duration_sec: float
    input_lufs: float
    output_lufs: float
    true_peak_dbtp: float
    trimmed_leading_sec: float = 0.0
    trimmed_trailing_sec: float = 0.0
    crossfade_sec: float = 0.0


class StagingItem(BaseModel):
    """Full provenance, review status, and DSP record stored in audio_staging/manifest.json."""

    id: str
    name: str
    category: AudioCategory
    status: StagingStatus = "pending"
    staged_file: str
    processed_file: str
    output_format: Literal["ogg", "wav"]
    provider: str
    source: str
    model_id: str
    license: str
    prompt: str
    seed: int
    duration_requested_sec: float
    variant_of: str | None = None

    # Runtime export parameters
    volume: float = 0.85
    bpm: int | None = None
    loop: bool = False
    loop_start_sec: float = 0.0
    loop_end_sec: float | None = None
    fade_in_sec: float = 1.0
    fade_out_sec: float = 1.0
    pitch_min: float = 0.95
    pitch_max: float = 1.05
    cooldown_sec: float = 0.06
    max_voices: int = 4

    dsp_metrics: DspMetrics
    review_note: str = ""
    created_at: str = Field(default_factory=utc_now_iso)
    reviewed_at: str | None = None


class StagingManifest(BaseModel):
    """Root schema for audio_staging/manifest.json."""

    schema_version: str = "1.0.0"
    updated_at: str = Field(default_factory=utc_now_iso)
    items: dict[str, StagingItem] = Field(default_factory=dict)


class ExportSummary(BaseModel):
    """Structured result returned by Exporters and surfaced by CLI --json."""

    exporter: str
    schema_version: str
    target_dir: str
    manifest_path: str
    exported_ids: list[str]
    skipped_unapproved_ids: list[str]
    copied_files: list[str]
    extra: dict[str, Any] = Field(default_factory=dict)
