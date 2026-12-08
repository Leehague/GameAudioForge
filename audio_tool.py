#!/usr/bin/env python3
"""Root entry point for GameAudioForge CLI & PySide6 Review GUI."""

from __future__ import annotations

from pathlib import Path
import sys

# Allow running `python audio_tool.py ...` directly from repository root without editable install
_SRC_DIR = Path(__file__).resolve().parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from game_audio_forge.cli import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main())
