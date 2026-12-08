"""Exporter layer (Strategy pattern for target game audio manifests and assets)."""

from game_audio_forge.exporters.base import AudioExporter
from game_audio_forge.exporters.jangbaek_exporter import JangbaekExporter
from game_audio_forge.exporters.universal_exporter import UniversalExporter


def get_exporter(format_name: str) -> AudioExporter:
    """Resolve an exporter strategy by format name."""

    key = format_name.strip().lower()
    if key in ("jangbaek", "jangbaek_audio_v1"):
        return JangbaekExporter()
    if key in ("universal", "universal_v1"):
        return UniversalExporter()
    raise ValueError(f"Unsupported export format '{format_name}'. Supported: jangbaek, universal.")


__all__ = ["AudioExporter", "JangbaekExporter", "UniversalExporter", "get_exporter"]
