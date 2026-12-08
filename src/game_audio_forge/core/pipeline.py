"""Core orchestration pipeline connecting Provider -> DSP -> Staging -> Exporter."""

from __future__ import annotations

import json
from pathlib import Path

from game_audio_forge.core.batch import BatchImportSummary, ColabOutputMeta
from game_audio_forge.core.config import AppConfig
from game_audio_forge.core.models import (
    AssetRequest,
    AudioCategory,
    ExportSummary,
    StagingItem,
    StagingStatus,
)
from game_audio_forge.core.staging import StagingStore
from game_audio_forge.dsp.presets import resolve_dsp_preset
from game_audio_forge.dsp.processor import load_audio, process_audio, save_audio
from game_audio_forge.exporters import get_exporter
from game_audio_forge.providers.base import AudioProvider
from game_audio_forge.providers.mock_provider import MockAudioProvider
from game_audio_forge.providers.modal_provider import ModalAudioProvider


class AudioPipeline:
    """Single core facade shared by both the LLM CLI (--json) and human review GUI."""

    def __init__(
        self,
        config: AppConfig,
        *,
        provider: AudioProvider | None = None,
    ) -> None:
        self.config = config
        self.staging = StagingStore(config.staging_dir)
        self._explicit_provider = provider

    def _resolve_provider(self, *, dry_run: bool, provider_name: str) -> AudioProvider:
        if self._explicit_provider is not None:
            return self._explicit_provider
        if dry_run or provider_name == "mock":
            return MockAudioProvider()
        if provider_name == "modal":
            return ModalAudioProvider(self.config)
        raise ValueError(f"Unsupported provider '{provider_name}'. Supported: modal, mock.")

    def generate(self, request: AssetRequest, *, dry_run: bool = False) -> StagingItem:
        """Generate audio via provider, run DSP post-processing, and stage as pending."""

        preset = resolve_dsp_preset(request)
        target_duration = request.resolved_duration()
        # Request extra tail length when seamless looping so post-crossfade length matches target
        gen_duration = target_duration
        if preset.seamless_loop and preset.crossfade_sec > 0.0:
            gen_duration = min(target_duration + preset.crossfade_sec, ModalAudioProvider.MAX_DURATION_SEC)

        provider = self._resolve_provider(dry_run=dry_run, provider_name=request.provider)
        generated = provider.generate(request, duration_sec=gen_duration)

        self.staging.ensure_dir()
        raw_path = self.staging.staging_dir / f"{request.id}.wav"
        save_audio(raw_path, generated.samples, generated.sample_rate, fmt="wav")

        dsp_result = process_audio(generated.samples, generated.sample_rate, preset)
        processed_path = self.staging.staging_dir / f"{request.id}_processed.{preset.output_format}"
        save_audio(processed_path, dsp_result.samples, dsp_result.sample_rate, fmt=preset.output_format)

        item = self._build_staging_item(
            request=request,
            raw_path=raw_path,
            processed_path=processed_path,
            output_format=preset.output_format,
            provider=generated.provider,
            source=generated.source,
            model_id=generated.model_id,
            license_name=generated.license,
            seed=generated.seed,
            duration_requested_sec=round(gen_duration, 3),
            dsp_metrics=dsp_result.metrics,
        )
        return self.staging.upsert_item(item)

    def import_local(
        self,
        source_file: Path,
        *,
        asset_id: str,
        category: AudioCategory,
        name: str | None = None,
        source: str = "import",
        license_name: str = "commercial_owned",
        variant_of: str | None = None,
        volume: float | None = None,
        bpm: int | None = None,
        loop: bool | None = None,
        target_lufs: float | None = None,
        crossfade_sec: float | None = None,
    ) -> StagingItem:
        """Run an existing local/CC0 audio file through the same DSP + staging review flow."""

        source_path = Path(source_file)
        if not source_path.exists():
            raise FileNotFoundError(f"Source audio file not found: {source_path}")

        samples, sample_rate = load_audio(source_path)
        duration_sec = round(samples.shape[0] / float(sample_rate), 3)

        request = AssetRequest(
            id=asset_id,
            category=category,
            prompt=f"imported:{source_path.name}",
            name=name,
            duration_sec=duration_sec,
            provider="import",
            variant_of=variant_of,
            volume=volume,
            bpm=bpm,
            loop=loop,
            target_lufs=target_lufs,
            crossfade_sec=crossfade_sec,
        )
        preset = resolve_dsp_preset(request)

        self.staging.ensure_dir()
        raw_path = self.staging.staging_dir / f"{request.id}.wav"
        save_audio(raw_path, samples, sample_rate, fmt="wav")

        dsp_result = process_audio(samples, sample_rate, preset)
        processed_path = self.staging.staging_dir / f"{request.id}_processed.{preset.output_format}"
        save_audio(processed_path, dsp_result.samples, dsp_result.sample_rate, fmt=preset.output_format)

        item = self._build_staging_item(
            request=request,
            raw_path=raw_path,
            processed_path=processed_path,
            output_format=preset.output_format,
            provider="local:import",
            source=source,
            model_id="local-file",
            license_name=license_name,
            seed=0,
            duration_requested_sec=duration_sec,
            dsp_metrics=dsp_result.metrics,
        )
        return self.staging.upsert_item(item)

    def import_batch(
        self,
        source_dir: Path,
        *,
        overwrite: bool = False,
        ids: list[str] | None = None,
    ) -> BatchImportSummary:
        """Import Colab/Drive batch outputs (`*.meta.json` + `.wav`) through DSP into staging.

        Supports idempotent resume: already-staged asset IDs are skipped unless `overwrite=True`.
        """

        src_root = Path(source_dir)
        if not src_root.exists() or not src_root.is_dir():
            raise FileNotFoundError(f"Batch source directory not found: {src_root}")

        existing_manifest = self.staging.load()
        id_filter = set(ids) if ids else None

        summary = BatchImportSummary(source_dir=str(src_root))
        meta_files = sorted(src_root.glob("*.meta.json"))

        for meta_path in meta_files:
            try:
                raw_meta = json.loads(meta_path.read_text(encoding="utf-8"))
                meta = ColabOutputMeta.model_validate(raw_meta)
            except Exception as exc:
                summary.failed.append({"file": meta_path.name, "error": f"Invalid metadata: {exc}"})
                continue

            if id_filter is not None and meta.id not in id_filter:
                continue

            if not overwrite and meta.id in existing_manifest.items:
                summary.skipped_existing_ids.append(meta.id)
                continue

            audio_path = src_root / meta.audio_file
            if not audio_path.exists():
                summary.failed.append(
                    {
                        "id": meta.id,
                        "file": meta.audio_file,
                        "error": f"Audio file not found: {audio_path}",
                    }
                )
                continue

            try:
                samples, sample_rate = load_audio(audio_path)
                measured_dur = round(samples.shape[0] / float(sample_rate), 3)
                request = meta.to_asset_request(duration_sec=measured_dur)
                preset = resolve_dsp_preset(request)

                self.staging.ensure_dir()
                raw_path = self.staging.staging_dir / f"{request.id}.wav"
                save_audio(raw_path, samples, sample_rate, fmt="wav")

                dsp_result = process_audio(samples, sample_rate, preset)
                processed_path = self.staging.staging_dir / f"{request.id}_processed.{preset.output_format}"
                save_audio(processed_path, dsp_result.samples, dsp_result.sample_rate, fmt=preset.output_format)

                item = self._build_staging_item(
                    request=request,
                    raw_path=raw_path,
                    processed_path=processed_path,
                    output_format=preset.output_format,
                    provider=meta.provider,
                    source=meta.source,
                    model_id=meta.model_id,
                    license_name=meta.license,
                    seed=meta.seed,
                    duration_requested_sec=meta.duration_requested_sec or measured_dur,
                    dsp_metrics=dsp_result.metrics,
                )
                self.staging.upsert_item(item)
                existing_manifest.items[item.id] = item
                summary.imported_ids.append(item.id)
            except Exception as exc:
                summary.failed.append({"id": meta.id, "file": meta.audio_file, "error": str(exc)})

        return summary

    def review(
        self,
        asset_id: str,
        status: StagingStatus,
        *,
        note: str | None = None,
    ) -> StagingItem:
        """Approve, reject, or reset a staged audio item."""

        return self.staging.set_status(asset_id, status, note=note)

    def list_staging(self, status: StagingStatus | None = None) -> list[StagingItem]:
        return self.staging.list_items(status=status)

    def export(
        self,
        target_dir: Path,
        *,
        export_format: str | None = None,
        ids: list[str] | None = None,
    ) -> ExportSummary:
        """Export strictly approved staging items to the target game directory."""

        fmt = export_format or self.config.default_export_format
        exporter = get_exporter(fmt)

        all_items = self.staging.list_items()
        if ids:
            id_set = set(ids)
            all_items = [item for item in all_items if item.id in id_set]

        approved = [item for item in all_items if item.status == "approved"]
        skipped = [item.id for item in all_items if item.status != "approved"]

        return exporter.export(
            approved,
            skipped_unapproved_ids=skipped,
            target_dir=Path(target_dir),
            staging_store=self.staging,
        )

    def _build_staging_item(
        self,
        *,
        request: AssetRequest,
        raw_path: Path,
        processed_path: Path,
        output_format: str,
        provider: str,
        source: str,
        model_id: str,
        license_name: str,
        seed: int,
        duration_requested_sec: float,
        dsp_metrics,
    ) -> StagingItem:
        loop_flag = request.resolved_loop()
        is_ui = request.category == "ui"
        return StagingItem(
            id=request.id,
            name=request.resolved_name(),
            category=request.category,
            status="pending",
            staged_file=raw_path.as_posix(),
            processed_file=processed_path.as_posix(),
            output_format=output_format,  # type: ignore[arg-type]
            provider=provider,
            source=source,
            model_id=model_id,
            license=license_name,
            prompt=request.prompt,
            seed=seed,
            duration_requested_sec=duration_requested_sec,
            variant_of=request.variant_of,
            volume=request.resolved_volume(),
            bpm=request.bpm,
            loop=loop_flag,
            loop_start_sec=request.loop_start_sec,
            loop_end_sec=request.loop_end_sec,
            fade_in_sec=request.fade_in_sec if request.fade_in_sec is not None else 1.2,
            fade_out_sec=request.fade_out_sec if request.fade_out_sec is not None else 1.0,
            pitch_min=request.pitch_min if request.pitch_min is not None else (0.98 if is_ui else 0.94),
            pitch_max=request.pitch_max if request.pitch_max is not None else (1.02 if is_ui else 1.06),
            cooldown_sec=request.cooldown_sec if request.cooldown_sec is not None else (0.04 if is_ui else 0.06),
            max_voices=request.max_voices if request.max_voices is not None else (2 if is_ui else 4),
            dsp_metrics=dsp_metrics,
        )
