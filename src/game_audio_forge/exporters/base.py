"""Base protocol for engine/project audio exporters."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from game_audio_forge.core.models import ExportSummary, StagingItem
from game_audio_forge.core.staging import StagingStore


class AudioExporter(Protocol):
    """Strategy interface for exporting approved staging items to a target game."""

    name: str
    schema_version: str

    def export(
        self,
        approved_items: list[StagingItem],
        *,
        skipped_unapproved_ids: list[str],
        target_dir: Path,
        staging_store: StagingStore,
    ) -> ExportSummary:
        """Copy approved audio files and write/merge target data/audio.json."""
        ...
