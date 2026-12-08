"""Category-specific DSP presets for game audio mixing."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal

from game_audio_forge.core.models import AssetRequest, AudioCategory


@dataclass(frozen=True)
class DspPreset:
    """Post-processing configuration for a given audio category."""

    target_lufs: float
    true_peak_dbtp: float
    trim_silence: bool
    silence_threshold_db: float
    pad_ms: float
    seamless_loop: bool
    crossfade_sec: float
    output_format: Literal["ogg", "wav"]


DEFAULT_PRESETS: dict[AudioCategory, DspPreset] = {
    "bgm": DspPreset(
        target_lufs=-16.0,
        true_peak_dbtp=-1.0,
        trim_silence=False,
        silence_threshold_db=-50.0,
        pad_ms=0.0,
        seamless_loop=True,
        crossfade_sec=1.5,
        output_format="ogg",
    ),
    "ambience": DspPreset(
        target_lufs=-18.0,
        true_peak_dbtp=-1.0,
        trim_silence=False,
        silence_threshold_db=-55.0,
        pad_ms=0.0,
        seamless_loop=True,
        crossfade_sec=2.0,
        output_format="ogg",
    ),
    "sfx": DspPreset(
        target_lufs=-12.0,
        true_peak_dbtp=-1.0,
        trim_silence=True,
        silence_threshold_db=-45.0,
        pad_ms=10.0,
        seamless_loop=False,
        crossfade_sec=0.0,
        output_format="wav",
    ),
    "ui": DspPreset(
        target_lufs=-18.0,
        true_peak_dbtp=-1.0,
        trim_silence=True,
        silence_threshold_db=-45.0,
        pad_ms=5.0,
        seamless_loop=False,
        crossfade_sec=0.0,
        output_format="wav",
    ),
}


def resolve_dsp_preset(request: AssetRequest) -> DspPreset:
    """Resolve category defaults with any explicit per-request DSP overrides."""

    base = DEFAULT_PRESETS[request.category]
    return replace(
        base,
        target_lufs=request.target_lufs if request.target_lufs is not None else base.target_lufs,
        seamless_loop=request.loop if request.loop is not None else base.seamless_loop,
        crossfade_sec=request.crossfade_sec if request.crossfade_sec is not None else base.crossfade_sec,
        trim_silence=request.trim_silence if request.trim_silence is not None else base.trim_silence,
    )
