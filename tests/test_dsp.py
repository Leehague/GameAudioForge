"""Unit tests for the DSP post-processing layer."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from game_audio_forge.dsp.presets import DEFAULT_PRESETS
from game_audio_forge.dsp.processor import (
    apply_seamless_loop,
    load_audio,
    measure_lufs,
    process_audio,
    save_audio,
    trim_silence,
)


def _make_sine_stereo(duration_sec: float, sr: int = 44100, amp: float = 0.05) -> np.ndarray:
    n = int(round(duration_sec * sr))
    t = np.linspace(0.0, duration_sec, n, endpoint=False, dtype=np.float32)
    left = amp * np.sin(2.0 * np.pi * 220.0 * t)
    right = amp * np.sin(2.0 * np.pi * 330.0 * t)
    return np.stack([left, right], axis=-1)


def test_bgm_dsp_normalizes_lufs_and_loops_seamlessly(tmp_path: Path) -> None:
    sr = 44100
    raw = _make_sine_stereo(5.5, sr=sr, amp=0.03)
    preset = DEFAULT_PRESETS["bgm"]  # -16 LUFS, 1.5s crossfade, .ogg

    result = process_audio(raw, sr, preset)

    assert abs(result.metrics.output_duration_sec - 4.0) < 0.05
    assert abs(result.metrics.output_lufs - (-16.0)) < 0.8
    assert result.metrics.true_peak_dbtp <= -0.9
    assert abs(result.metrics.crossfade_sec - 1.5) < 0.02

    out_file = tmp_path / "bgm_test.ogg"
    save_audio(out_file, result.samples, sr, fmt="ogg")
    loaded, loaded_sr = load_audio(out_file)
    assert loaded_sr == sr
    assert loaded.shape[1] == 2
    assert abs(loaded.shape[0] / sr - 4.0) < 0.1


def test_sfx_dsp_trims_silence_and_limits_peak(tmp_path: Path) -> None:
    sr = 44100
    lead = np.zeros((int(0.25 * sr), 2), dtype=np.float32)
    body = _make_sine_stereo(0.6, sr=sr, amp=0.25)
    trail = np.zeros((int(0.30 * sr), 2), dtype=np.float32)
    raw = np.concatenate([lead, body, trail], axis=0)

    preset = DEFAULT_PRESETS["sfx"]  # -12 LUFS, silence trim, .wav
    result = process_audio(raw, sr, preset)

    assert result.metrics.trimmed_leading_sec >= 0.20
    assert result.metrics.trimmed_trailing_sec >= 0.25
    assert result.metrics.output_duration_sec < 0.70
    assert result.metrics.true_peak_dbtp <= -0.9
    assert abs(result.metrics.output_lufs - (-12.0)) < 1.2

    out_file = tmp_path / "sfx_test.wav"
    save_audio(out_file, result.samples, sr, fmt="wav")
    loaded, loaded_sr = load_audio(out_file)
    assert loaded_sr == sr
    assert loaded.shape[1] == 2


def test_trim_silence_handles_all_silence_without_empty_array() -> None:
    sr = 44100
    silent = np.zeros((sr // 2, 2), dtype=np.float32)
    trimmed, lead, trail = trim_silence(silent, sr)
    assert trimmed.shape == silent.shape
    assert lead == 0.0 and trail == 0.0
    assert measure_lufs(silent, sr) == -70.0


def test_seamless_loop_seam_continuity() -> None:
    sr = 44100
    # Integer number of cycles across body + crossfade ensures smooth waveform
    raw = _make_sine_stereo(4.0, sr=sr, amp=0.2)
    looped, applied = apply_seamless_loop(raw, sr, crossfade_sec=1.0)
    assert abs(applied - 1.0) < 0.01
    assert looped.shape[0] == raw.shape[0] - sr
    assert np.all(np.isfinite(looped))


def test_save_long_ogg_does_not_stack_overflow_on_windows(tmp_path: Path) -> None:
    """Regression test: chunked OGG Vorbis write must succeed for >30s stereo BGM."""

    sr = 44100
    long_bgm = _make_sine_stereo(32.0, sr=sr, amp=0.15)
    out_file = tmp_path / "long_bgm.ogg"
    save_audio(out_file, long_bgm, sr, fmt="ogg")

    loaded, loaded_sr = load_audio(out_file)
    assert loaded_sr == sr
    assert loaded.shape[1] == 2
    assert abs(loaded.shape[0] / sr - 32.0) < 0.1
