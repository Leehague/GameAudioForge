"""Jangbaek exporter matching docs/export_contract_jangbaek.md (jangbaek_audio_v1)."""

from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path
import shutil
from typing import Any

from game_audio_forge.core.models import ExportSummary, StagingItem
from game_audio_forge.core.staging import StagingStore

DEFAULT_BUSES: dict[str, float] = {
    "master": 1.0,
    "bgm": 0.70,
    "sfx": 0.85,
    "ambience": 0.55,
    "ui": 0.80,
    "bgm_crossfade_sec": 1.2,
}

DEFAULT_BINDINGS: dict[str, dict[str, str]] = {
    "states": {},
    "maps": {},
    "regions": {},
    "skills": {},
    "events": {},
}


class JangbaekExporter:
    """Exports approved audio assets into the jangbaek_audio_v1 contract.

    Preserves existing buses, bindings, and unmanaged entries when merging into an
    already-existing target `data/audio.json`.
    """

    name = "jangbaek"
    schema_version = "jangbaek_audio_v1"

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
        bgm_dir = target_dir / "assets" / "audio" / "bgm"
        sfx_dir = target_dir / "assets" / "audio" / "sfx"

        doc = self._load_or_init_manifest(manifest_path)
        bgm_by_id: dict[str, dict[str, Any]] = {
            entry["id"]: entry for entry in doc.get("bgm", []) if isinstance(entry, dict) and "id" in entry
        }
        sfx_by_id: dict[str, dict[str, Any]] = {
            entry["id"]: entry for entry in doc.get("sfx", []) if isinstance(entry, dict) and "id" in entry
        }

        copied_files: list[str] = []
        exported_ids: list[str] = []

        # Separate BGM/ambience entries from SFX/UI entries (supporting SFX variants)
        sfx_groups: dict[str, list[StagingItem]] = defaultdict(list)

        for item in approved_items:
            src_path = staging_store.resolve_path(item.processed_file)
            if not src_path.exists():
                raise FileNotFoundError(
                    f"Processed audio file for '{item.id}' not found: {src_path}"
                )

            if item.category in ("bgm", "ambience"):
                bgm_dir.mkdir(parents=True, exist_ok=True)
                filename = f"{item.id}.{item.output_format}"
                dst_path = bgm_dir / filename
                shutil.copy2(src_path, dst_path)
                rel_path = f"assets/audio/bgm/{filename}"
                copied_files.append(rel_path)
                exported_ids.append(item.id)

                existing = bgm_by_id.get(item.id, {})
                loop_end = (
                    item.loop_end_sec
                    if item.loop_end_sec is not None
                    else round(item.dsp_metrics.output_duration_sec, 2)
                )
                entry: dict[str, Any] = {
                    "id": item.id,
                    "name": item.name,
                    "path": rel_path,
                    "volume": round(float(item.volume), 3),
                    "loop": bool(item.loop),
                    "loop_start_sec": round(float(item.loop_start_sec), 2),
                    "loop_end_sec": round(float(loop_end), 2),
                    "fade_in_sec": round(float(item.fade_in_sec), 2),
                    "fade_out_sec": round(float(item.fade_out_sec), 2),
                    "bpm": item.bpm if item.bpm is not None else existing.get("bpm", 120),
                    "layers": existing.get("layers", []),
                    "meta": {
                        "source": item.source,
                        "license": item.license,
                        "lufs": round(float(item.dsp_metrics.output_lufs), 1),
                    },
                }
                bgm_by_id[item.id] = entry
            else:
                group_id = item.variant_of or item.id
                sfx_groups[group_id].append(item)

        for group_id, group_items in sorted(sfx_groups.items()):
            sfx_dir.mkdir(parents=True, exist_ok=True)
            group_items_sorted = sorted(group_items, key=lambda it: it.id)
            primary = group_items_sorted[0]

            variant_paths: list[str] = []
            for item in group_items_sorted:
                src_path = staging_store.resolve_path(item.processed_file)
                filename = f"{item.id}.{item.output_format}"
                dst_path = sfx_dir / filename
                shutil.copy2(src_path, dst_path)
                rel_path = f"assets/audio/sfx/{filename}"
                copied_files.append(rel_path)
                variant_paths.append(rel_path)
                exported_ids.append(item.id)

            bus = "ui" if primary.category == "ui" else "sfx"
            entry = {
                "id": group_id,
                "name": primary.name,
                "bus": bus,
                "variants": variant_paths,
                "volume": round(float(primary.volume), 3),
                "pitch_min": round(float(primary.pitch_min), 3),
                "pitch_max": round(float(primary.pitch_max), 3),
                "cooldown_sec": round(float(primary.cooldown_sec), 3),
                "max_voices": int(primary.max_voices),
                "meta": {
                    "source": primary.source,
                    "license": primary.license,
                    "lufs": round(float(primary.dsp_metrics.output_lufs), 1),
                },
            }
            sfx_by_id[group_id] = entry

        doc["schema_version"] = self.schema_version
        doc["bgm"] = list(bgm_by_id.values())
        doc["sfx"] = list(sfx_by_id.values())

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
            extra={
                "bgm_count": len(doc["bgm"]),
                "sfx_count": len(doc["sfx"]),
            },
        )

    def _load_or_init_manifest(self, manifest_path: Path) -> dict[str, Any]:
        if manifest_path.exists():
            raw = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and raw.get("schema_version") == self.schema_version:
                raw.setdefault("buses", dict(DEFAULT_BUSES))
                raw.setdefault("bgm", [])
                raw.setdefault("sfx", [])
                raw.setdefault("bindings", {k: dict(v) for k, v in DEFAULT_BINDINGS.items()})
                return raw

        return {
            "schema_version": self.schema_version,
            "buses": dict(DEFAULT_BUSES),
            "bgm": [],
            "sfx": [],
            "bindings": {k: dict(v) for k, v in DEFAULT_BINDINGS.items()},
        }
