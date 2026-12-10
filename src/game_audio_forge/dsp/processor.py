"""Deterministic DSP algorithms: silence trimming, seamless loop, LUFS normalization, and I/O."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import numpy as np
import pyloudnorm as pyln
from scipy.signal import resample_poly
import soundfile as sf

from game_audio_forge.core.models import DspMetrics
from game_audio_forge.dsp.presets import DspPreset


@dataclass(frozen=True)
class DspResult:
    """Processed stereo samples paired with measured acoustic metrics."""

    samples: np.ndarray  # float32 stereo (n_samples, 2)
    sample_rate: int
    metrics: DspMetrics


def ensure_stereo(samples: np.ndarray) -> np.ndarray:
    """Ensure audio is float32 with shape (n_samples, 2)."""

    arr = np.asarray(samples, dtype=np.float32)
    if arr.ndim == 1:
        arr = np.stack([arr, arr], axis=-1)
    elif arr.shape[1] == 1:
        arr = np.repeat(arr, 2, axis=1)
    elif arr.shape[1] > 2:
        arr = arr[:, :2]
    return np.ascontiguousarray(arr, dtype=np.float32)


def measure_true_peak_dbtp(samples: np.ndarray, *, oversample: int = 4) -> float:
    """Estimate inter-sample True Peak in dBTP via polyphase oversampling."""

    arr = ensure_stereo(samples)
    if arr.size == 0:
        return -120.0
    if arr.shape[0] >= 16 and oversample > 1:
        upsampled = resample_poly(arr.astype(np.float64), up=oversample, down=1, axis=0)
        peak = float(np.max(np.abs(upsampled)))
    else:
        peak = float(np.max(np.abs(arr)))
    if peak <= 1e-12:
        return -120.0
    return float(20.0 * np.log10(peak))


def measure_lufs(samples: np.ndarray, sample_rate: int) -> float:
    """Measure integrated loudness (ITU-R BS.1770-4 LUFS), safe for short SFX clips."""

    arr = ensure_stereo(samples).astype(np.float64)
    if arr.size == 0 or float(np.max(np.abs(arr))) < 1e-8:
        return -70.0

    duration = arr.shape[0] / float(sample_rate)
    if duration < 0.12:
        pad_len = int(np.ceil(0.12 * sample_rate)) - arr.shape[0]
        arr = np.pad(arr, ((0, pad_len), (0, 0)), mode="constant")
        duration = arr.shape[0] / float(sample_rate)

    block_size = 0.400 if duration >= 0.45 else max(0.05, duration * 0.45)
    meter = pyln.Meter(sample_rate, block_size=block_size)
    loudness = float(meter.integrated_loudness(arr))
    if not np.isfinite(loudness):
        rms = float(np.sqrt(np.mean(arr**2)))
        return float(20.0 * np.log10(max(rms, 1e-7)))
    return loudness


def trim_silence(
    samples: np.ndarray,
    sample_rate: int,
    *,
    threshold_db: float = -45.0,
    pad_ms: float = 10.0,
) -> tuple[np.ndarray, float, float]:
    """Trim leading and trailing silence below threshold_db with micro-fade protection."""

    arr = ensure_stereo(samples)
    total = arr.shape[0]
    if total == 0:
        return arr, 0.0, 0.0

    threshold_lin = 10.0 ** (threshold_db / 20.0)
    envelope = np.max(np.abs(arr), axis=1)
    active = np.flatnonzero(envelope >= threshold_lin)
    if active.size == 0:
        return arr, 0.0, 0.0

    pad_samples = int(round((pad_ms / 1000.0) * sample_rate))
    start = max(0, int(active[0]) - pad_samples)
    end = min(total, int(active[-1]) + 1 + pad_samples)

    trimmed = arr[start:end].copy()
    # Apply 2ms anti-click micro-fade at edges
    fade_n = min(int(0.002 * sample_rate), trimmed.shape[0] // 4)
    if fade_n > 1:
        ramp = np.linspace(0.0, 1.0, fade_n, dtype=np.float32)[:, None]
        trimmed[:fade_n] *= ramp
        trimmed[-fade_n:] *= ramp[::-1]

    leading_sec = start / float(sample_rate)
    trailing_sec = (total - end) / float(sample_rate)
    return trimmed, leading_sec, trailing_sec


def apply_seamless_loop(
    samples: np.ndarray,
    sample_rate: int,
    *,
    crossfade_sec: float = 1.5,
) -> tuple[np.ndarray, float]:
    """Create a click-free seamless loop via Equal-Power tail-to-head crossfade.

    Takes the last `n` samples (tail) and mixes them across the first `n` samples (head)
    so that the resulting clip wraps smoothly from its end back to sample 0.
    """

    arr = ensure_stereo(samples)
    total = arr.shape[0]
    if crossfade_sec <= 0.0 or total < 64:
        return arr, 0.0

    max_xfade_samples = total // 3
    n = min(int(round(crossfade_sec * sample_rate)), max_xfade_samples)
    if n < 8:
        return arr, 0.0

    head = arr[:n].astype(np.float64)
    body = arr[n : total - n].astype(np.float64)
    tail = arr[total - n :].astype(np.float64)

    angle = np.linspace(0.0, np.pi / 2.0, n, endpoint=True, dtype=np.float64)[:, None]
    fade_in = np.sin(angle)
    fade_out = np.cos(angle)
    seam = tail * fade_out + head * fade_in

    looped = np.concatenate([seam, body], axis=0).astype(np.float32)
    return looped, n / float(sample_rate)


def normalize_lufs_and_limit(
    samples: np.ndarray,
    sample_rate: int,
    *,
    target_lufs: float,
    true_peak_dbtp: float = -1.0,
) -> np.ndarray:
    """Normalize integrated loudness to target_lufs while enforcing a True Peak ceiling."""

    arr = ensure_stereo(samples).astype(np.float64)
    if arr.size == 0 or float(np.max(np.abs(arr))) < 1e-8:
        return arr.astype(np.float32)

    current_lufs = measure_lufs(arr, sample_rate)
    gain_db = target_lufs - current_lufs
    # Guard against extreme gain boost on near-silent noise floors
    gain_db = float(np.clip(gain_db, -36.0, 36.0))
    gained = arr * (10.0 ** (gain_db / 20.0))

    # Enforce True Peak ceiling cleanly without hard clipping distortion
    ceiling_lin = 10.0 ** (true_peak_dbtp / 20.0)
    measured_tp_db = measure_true_peak_dbtp(gained)
    if measured_tp_db > true_peak_dbtp:
        # Soft-knee limiter for moderate overshoots, then exact true-peak trim
        knee = ceiling_lin * 0.90
        abs_sig = np.abs(gained)
        over = abs_sig > knee
        if np.any(over):
            headroom = max(ceiling_lin - knee, 1e-4)
            excess = (abs_sig[over] - knee) / headroom
            gained[over] = np.sign(gained[over]) * (knee + headroom * np.tanh(excess))

        post_tp_db = measure_true_peak_dbtp(gained)
        if post_tp_db > true_peak_dbtp:
            trim_gain = 10.0 ** ((true_peak_dbtp - post_tp_db - 0.05) / 20.0)
            gained *= trim_gain

    return np.clip(gained, -1.0, 1.0).astype(np.float32)


def process_audio(
    samples: np.ndarray,
    sample_rate: int,
    preset: DspPreset,
) -> DspResult:
    """Run the complete DSP chain (trim -> seamless loop -> LUFS normalize & limit)."""

    arr = ensure_stereo(samples)
    input_duration = arr.shape[0] / float(sample_rate)
    input_lufs = measure_lufs(arr, sample_rate)

    trimmed_leading = 0.0
    trimmed_trailing = 0.0
    if preset.trim_silence:
        arr, trimmed_leading, trimmed_trailing = trim_silence(
            arr,
            sample_rate,
            threshold_db=preset.silence_threshold_db,
            pad_ms=preset.pad_ms,
        )

    applied_crossfade = 0.0
    if preset.seamless_loop and preset.crossfade_sec > 0.0:
        arr, applied_crossfade = apply_seamless_loop(
            arr,
            sample_rate,
            crossfade_sec=preset.crossfade_sec,
        )

    arr = normalize_lufs_and_limit(
        arr,
        sample_rate,
        target_lufs=preset.target_lufs,
        true_peak_dbtp=preset.true_peak_dbtp,
    )

    output_duration = arr.shape[0] / float(sample_rate)
    output_lufs = measure_lufs(arr, sample_rate)
    output_tp = measure_true_peak_dbtp(arr)

    metrics = DspMetrics(
        sample_rate=sample_rate,
        channels=arr.shape[1],
        input_duration_sec=round(input_duration, 3),
        output_duration_sec=round(output_duration, 3),
        input_lufs=round(input_lufs, 2),
        output_lufs=round(output_lufs, 2),
        true_peak_dbtp=round(output_tp, 2),
        trimmed_leading_sec=round(trimmed_leading, 3),
        trimmed_trailing_sec=round(trimmed_trailing, 3),
        crossfade_sec=round(applied_crossfade, 3),
    )
    return DspResult(samples=arr, sample_rate=sample_rate, metrics=metrics)


def save_audio(
    path: Path,
    samples: np.ndarray,
    sample_rate: int,
    fmt: Literal["ogg", "wav"],
    *,
    chunk_frames: int = 32768,
) -> Path:
    """Write stereo audio to WAV (PCM_16) or OGG (VORBIS) in bounded chunks.

    Chunked writes avoid Windows thread stack overflows inside libsndfile/libvorbis
    when encoding long (>10s) BGM buffers in a single call.
    """

    path.parent.mkdir(parents=True, exist_ok=True)
    arr = ensure_stereo(samples)
    sf_format = "OGG" if fmt == "ogg" else "WAV"
    sf_subtype = "VORBIS" if fmt == "ogg" else "PCM_16"

    with sf.SoundFile(
        str(path),
        mode="w",
        samplerate=sample_rate,
        channels=arr.shape[1],
        format=sf_format,
        subtype=sf_subtype,
    ) as handle:
        total = arr.shape[0]
        for start in range(0, total, chunk_frames):
            handle.write(arr[start : start + chunk_frames])
    return path


def load_audio(path: Path) -> tuple[np.ndarray, int]:
    """Load an audio file as float32 stereo array + sample rate."""

    samples, sr = sf.read(str(path), dtype="float32", always_2d=True)
    return ensure_stereo(samples), int(sr)
