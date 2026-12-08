"""Persistent staging area manager for audio_staging/ and its manifest.json."""

from __future__ import annotations

import json
from pathlib import Path

from game_audio_forge.core.models import (
    StagingItem,
    StagingManifest,
    StagingStatus,
    utc_now_iso,
)


class StagingStore:
    """Manages temporary generated assets and approval states inside audio_staging/."""

    MANIFEST_FILENAME = "manifest.json"

    def __init__(self, staging_dir: Path) -> None:
        self.staging_dir = Path(staging_dir)
        self.manifest_path = self.staging_dir / self.MANIFEST_FILENAME

    def ensure_dir(self) -> None:
        self.staging_dir.mkdir(parents=True, exist_ok=True)

    def load(self) -> StagingManifest:
        if not self.manifest_path.exists():
            return StagingManifest()
        raw = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        return StagingManifest.model_validate(raw)

    def save(self, manifest: StagingManifest) -> Path:
        self.ensure_dir()
        manifest.updated_at = utc_now_iso()
        tmp_path = self.manifest_path.with_suffix(".json.tmp")
        tmp_path.write_text(
            manifest.model_dump_json(indent=2) + "\n",
            encoding="utf-8",
        )
        tmp_path.replace(self.manifest_path)
        return self.manifest_path

    def upsert_item(self, item: StagingItem) -> StagingItem:
        manifest = self.load()
        manifest.items[item.id] = item
        self.save(manifest)
        return item

    def get_item(self, asset_id: str) -> StagingItem:
        manifest = self.load()
        if asset_id not in manifest.items:
            raise KeyError(f"Asset '{asset_id}' not found in staging ({self.manifest_path}).")
        return manifest.items[asset_id]

    def list_items(self, status: StagingStatus | None = None) -> list[StagingItem]:
        manifest = self.load()
        items = list(manifest.items.values())
        if status is not None:
            items = [item for item in items if item.status == status]
        items.sort(key=lambda it: it.id)
        return items

    def set_status(
        self,
        asset_id: str,
        status: StagingStatus,
        *,
        note: str | None = None,
    ) -> StagingItem:
        manifest = self.load()
        if asset_id not in manifest.items:
            raise KeyError(f"Asset '{asset_id}' not found in staging ({self.manifest_path}).")
        item = manifest.items[asset_id]
        item.status = status
        if note is not None:
            item.review_note = note
        item.reviewed_at = utc_now_iso() if status in ("approved", "rejected") else None
        self.save(manifest)
        return item

    def resolve_path(self, relative_or_abs: str) -> Path:
        candidate = Path(relative_or_abs)
        if candidate.is_absolute():
            return candidate
        # Support paths stored relative to project root or relative to staging_dir
        if candidate.exists():
            return candidate
        in_staging = self.staging_dir / candidate.name
        if in_staging.exists():
            return in_staging
        return candidate
