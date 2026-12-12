"""Batch job & Colab output metadata schemas for Google Drive + Colab workflows."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from game_audio_forge.core.models import (
    AssetRequest,
    AudioCategory,
    _ID_PATTERN,
    default_duration_for_category,
    default_loop_for_category,
    default_volume_for_category,
    utc_now_iso,
)
from game_audio_forge.dsp.presets import DEFAULT_PRESETS


class BatchJobItem(BaseModel):
    """Single generation job inside colab_jobs.json."""

    id: str
    category: AudioCategory
    prompt: str
    name: str | None = None
    duration_sec: float | None = None
    seed: int | None = None
    steps: int = Field(default=100, ge=1, le=250)
    cfg_scale: float = Field(default=7.0, ge=1.0, le=20.0)
    variant_of: str | None = None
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
    target_lufs: float | None = None
    crossfade_sec: float | None = Field(default=None, ge=0.0, le=10.0)
    force: bool = False
    lora: str | None = None
    lora_scale: float | None = Field(default=None, ge=0.0, le=2.0)

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        if not _ID_PATTERN.match(value):
            raise ValueError(f"Invalid job id '{value}'.")
        return value

    def effective_generation_duration(self, *, max_model_sec: float = 47.0) -> float:
        """Compute raw generation length including extra tail for seamless loop crossfade."""

        target = self.duration_sec if self.duration_sec is not None else default_duration_for_category(self.category)
        loop_enabled = self.loop if self.loop is not None else default_loop_for_category(self.category)
        xfade = (
            self.crossfade_sec
            if self.crossfade_sec is not None
            else DEFAULT_PRESETS[self.category].crossfade_sec
        )
        gen = target + xfade if (loop_enabled and xfade > 0.0) else target
        return round(min(max(gen, 0.5), max_model_sec), 3)


class BatchJobManifest(BaseModel):
    """Root schema for Google Drive `jobs/colab_jobs.json`."""

    schema_version: Literal["gaf_batch_v1"] = "gaf_batch_v1"
    model_id: str = "stabilityai/stable-audio-open-1.0"
    jobs: list[BatchJobItem] = Field(default_factory=list)


class ColabOutputMeta(BaseModel):
    """Sidecar metadata written by Colab next to each generated WAV (`<id>.meta.json`)."""

    schema_version: str = "gaf_colab_out_v1"
    id: str
    category: AudioCategory
    audio_file: str
    prompt: str
    name: str | None = None
    seed: int = 0
    provider: str = "colab:stable-audio-open-1.0"
    source: str = "ai_stable_audio"
    model_id: str = "stabilityai/stable-audio-open-1.0"
    license: str = "Stability-Community"
    duration_requested_sec: float | None = None
    inference_sec: float = 0.0
    variant_of: str | None = None
    volume: float | None = None
    bpm: int | None = None
    loop: bool | None = None
    loop_start_sec: float = 0.0
    loop_end_sec: float | None = None
    fade_in_sec: float | None = None
    fade_out_sec: float | None = None
    pitch_min: float | None = None
    pitch_max: float | None = None
    cooldown_sec: float | None = None
    max_voices: int | None = None
    target_lufs: float | None = None
    crossfade_sec: float | None = None
    trim_silence: bool | None = None
    generated_at: str = Field(default_factory=utc_now_iso)

    def to_asset_request(self, *, duration_sec: float) -> AssetRequest:
        return AssetRequest(
            id=self.id,
            category=self.category,
            prompt=self.prompt,
            name=self.name,
            duration_sec=duration_sec,
            seed=self.seed,
            provider="colab",
            variant_of=self.variant_of,
            volume=self.volume if self.volume is not None else default_volume_for_category(self.category),
            bpm=self.bpm,
            loop=self.loop,
            loop_start_sec=self.loop_start_sec,
            loop_end_sec=self.loop_end_sec,
            fade_in_sec=self.fade_in_sec,
            fade_out_sec=self.fade_out_sec,
            pitch_min=self.pitch_min,
            pitch_max=self.pitch_max,
            cooldown_sec=self.cooldown_sec,
            max_voices=self.max_voices,
            target_lufs=self.target_lufs,
            crossfade_sec=self.crossfade_sec,
            trim_silence=self.trim_silence,
        )


class BatchImportSummary(BaseModel):
    """Structured result returned by `AudioPipeline.import_batch` and CLI `--json`."""

    source_dir: str
    imported_ids: list[str] = Field(default_factory=list)
    skipped_existing_ids: list[str] = Field(default_factory=list)
    failed: list[dict[str, Any]] = Field(default_factory=list)


class ColabRunLog(BaseModel):
    """Schema for Colab `outputs/_run_log.json` feedback log."""

    schema_version: str = "gaf_colab_run_log_v1"
    status: Literal["running", "ok", "partial", "error"] = "ok"
    started_at: str | None = None
    finished_at: str | None = None
    elapsed_sec: float = 0.0
    gpu_name: str = "unknown"
    model_id: str = "stabilityai/stable-audio-open-1.0"
    use_drive_model_cache: bool = True
    resume: bool = True
    jobs_file: str = ""
    total_jobs: int = 0
    generated_ids: list[str] = Field(default_factory=list)
    skipped_ids: list[str] = Field(default_factory=list)
    failed_jobs: list[dict[str, Any]] = Field(default_factory=list)
    fatal_error: dict[str, Any] | None = None


class BatchPushSummary(BaseModel):
    """Structured result returned by `batch-push` CLI `--json`."""

    backend: Literal["gdrive_cli", "local_drive_dir"]
    action: Literal["created", "updated"]
    local_jobs_path: str
    remote_target: str
    remote_file_id: str | None = None
    job_count: int
    job_ids: list[str] = Field(default_factory=list)


class BatchPullSummary(BaseModel):
    """Structured result returned by `batch-pull` CLI `--json`."""

    backend: Literal["gdrive_cli", "local_drive_dir"]
    source: str
    out_dir: str
    downloaded_files: list[str] = Field(default_factory=list)
    skipped_existing_files: list[str] = Field(default_factory=list)
    failed: list[dict[str, Any]] = Field(default_factory=list)


class DatasetPushSummary(BaseModel):
    """Structured result returned by `dataset-push` CLI `--json`."""

    backend: Literal["gdrive_cli", "local_drive_dir"]
    action: Literal["created", "updated"]
    dataset_name: str
    local_dataset_dir: str
    remote_target: str
    remote_file_id: str | None = None
    zip_size_bytes: int
