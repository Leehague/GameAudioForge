"""Engine-agnostic universal game audio exporter (universal_v1)."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
from typing import Any

from game_audio_forge.core.models import ExportSummary, StagingItem, utc_now_iso
from game_audio_forge.core.staging import StagingStore


class UniversalExporter:
    """Exports approved audio assets into a lightweight engine-agnostic data/audio.json."""

    name = "universal"
    schema_version = "1.0.0"

    def export(
        self,
        approved_items: list[StagingItem],
        *,
        skipped_unapproved_ids: list[str],
        target_dir: Path,
        staging_store: StagingStore,
    ) -> ExportSummary:
        target_dir = Path(target_dir)
        manifest_path = target_dir / "data" / "audio.json"

        doc = self._load_or_init_manifest(manifest_path)
        assets: dict[str, Any] = doc.get("assets", {})

        copied_files: list[str] = []
        exported_ids: list[str] = []

        for item in approved_items:
            src_path = staging_store.resolve_path(item.processed_file)
            if not src_path.exists():
                raise FileNotFoundError(
                    f"Processed audio file for '{item.id}' not found: {src_path}"
                )

            category_dir = target_dir / "audio" / item.category
            category_dir.mkdir(parents=True, exist_ok=True)
            filename = f"{item.id}.{item.output_format}"
            dst_path = category_dir / filename
            shutil.copy2(src_path, dst_path)

            rel_path = f"audio/{item.category}/{filename}"
            copied_files.append(rel_path)
            exported_ids.append(item.id)

            assets[item.id] = {
                "id": item.id,
                "name": item.name,
                "category": item.category,
                "path": rel_path,
                "format": item.output_format,
                "sample_rate": item.dsp_metrics.sample_rate,
                "channels": item.dsp_metrics.channels,
                "duration_sec": item.dsp_metrics.output_duration_sec,
                "loop": bool(item.loop),
                "loop_crossfade_sec": item.dsp_metrics.crossfade_sec,
                "lufs": item.dsp_metrics.output_lufs,
                "true_peak_dbtp": item.dsp_metrics.true_peak_dbtp,
                "volume_default": round(float(item.volume), 3),
            }

        doc["schema_version"] = self.schema_version
        doc["updated_at"] = utc_now_iso()
        doc["assets"] = assets

        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = manifest_path.with_suffix(".json.tmp")
        tmp_path.write_text(
            json.dumps(doc, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        tmp_path.replace(manifest_path)

        return ExportSummary(
            exporter=self.name,
            schema_version=self.schema_version,
            target_dir=str(target_dir),
            manifest_path=str(manifest_path),
            exported_ids=exported_ids,
            skipped_unapproved_ids=skipped_unapproved_ids,
            copied_files=copied_files,
            extra={"asset_count": len(assets)},
        )

    def _load_or_init_manifest(self, manifest_path: Path) -> dict[str, Any]:
        if manifest_path.exists():
            raw = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("assets"), dict):
                return raw
        return {
            "schema_version": self.schema_version,
            "updated_at": utc_now_iso(),
            "assets": {},
        }
