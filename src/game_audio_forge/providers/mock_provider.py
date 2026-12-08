"""Deterministic offline provider for dry_run pipeline verification and automated tests."""

from __future__ import annotations

import hashlib
import time

import numpy as np

from game_audio_forge.core.models import AssetRequest
from game_audio_forge.providers.base import GeneratedAudio


def _deterministic_seed(request: AssetRequest) -> int:
    if request.seed is not None:
        return int(request.seed)
    digest = hashlib.sha256(f"{request.id}:{request.prompt}".encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") & 0x7FFFFFFF


class MockAudioProvider:
    """Synthesizes deterministic stereo audio locally without GPU or network access."""

    name = "mock"
    SAMPLE_RATE = 44100

    def generate(self, request: AssetRequest, *, duration_sec: float) -> GeneratedAudio:
        t0 = time.perf_counter()
        seed = _deterministic_seed(request)
        rng = np.random.default_rng(seed)

        sr = self.SAMPLE_RATE
        n_samples = max(int(round(duration_sec * sr)), int(0.25 * sr))
        t = np.linspace(0.0, n_samples / sr, n_samples, endpoint=False, dtype=np.float64)

        if request.category in ("bgm", "ambience"):
            samples = self._synth_bgm(t, rng, ambience=(request.category == "ambience"))
        else:
            samples = self._synth_sfx(t, sr, rng, ui=(request.category == "ui"))

        elapsed = round(time.perf_counter() - t0, 4)
        return GeneratedAudio(
            samples=samples.astype(np.float32),
            sample_rate=sr,
            seed=seed,
            provider="mock:dry-run",
            source="ai_mock",
            model_id="mock-synth-v1",
            license="CC0-1.0",
            inference_sec=elapsed,
        )

    def _synth_bgm(
        self,
        t: np.ndarray,
        rng: np.random.Generator,
        *,
        ambience: bool,
    ) -> np.ndarray:
        # Pentatonic root selection for pleasant audible preview in GUI
        roots = [196.0, 220.0, 246.94, 261.63, 293.66]
        root = float(rng.choice(roots))
        ratios = [1.0, 1.5, 2.0] if ambience else [1.0, 1.25, 1.5, 2.0]

        left = np.zeros_like(t)
        right = np.zeros_like(t)
        for idx, ratio in enumerate(ratios):
            freq = root * ratio
            detune = 1.0 + (0.002 * (idx + 1))
            amp = 0.14 / (idx + 1)
            left += amp * np.sin(2.0 * np.pi * freq * t)
            right += amp * np.sin(2.0 * np.pi * (freq * detune) * t + 0.3 * idx)

        # Gentle rhythmic envelope so loop seams are audible during review
        lfo_hz = 0.5 if ambience else 2.0
        envelope = 0.75 + 0.25 * np.sin(2.0 * np.pi * lfo_hz * t)
        left *= envelope
        right *= envelope
        return np.stack([left, right], axis=-1)

    def _synth_sfx(
        self,
        t: np.ndarray,
        sr: int,
        rng: np.random.Generator,
        *,
        ui: bool,
    ) -> np.ndarray:
        n = len(t)
        # Deliberately pad leading/trailing silence so DSP silence trimming is exercised
        lead = min(int(0.10 * sr), n // 5)
        trail = min(int(0.15 * sr), n // 4)
        body_len = max(n - lead - trail, int(0.08 * sr))
        tb = np.linspace(0.0, body_len / sr, body_len, endpoint=False, dtype=np.float64)

        if ui:
            f0 = float(rng.uniform(720.0, 1080.0))
            env = np.exp(-tb * 28.0)
            body = 0.35 * env * (np.sin(2.0 * np.pi * f0 * tb) + 0.4 * np.sin(2.0 * np.pi * f0 * 1.5 * tb))
            left_body = body
            right_body = body * 0.96
        else:
            f_start = float(rng.uniform(420.0, 780.0))
            f_end = float(rng.uniform(110.0, 220.0))
            phase = 2.0 * np.pi * (f_start * tb + 0.5 * (f_end - f_start) * (tb**2) / max(tb[-1], 1e-3))
            env = np.exp(-tb * 7.5)
            noise = rng.normal(0.0, 0.18, size=body_len) * np.exp(-tb * 14.0)
            left_body = 0.32 * env * np.sin(phase) + noise
            right_body = 0.32 * env * np.sin(phase + 0.2) + noise * 0.9

        out = np.zeros((n, 2), dtype=np.float64)
        end = min(lead + body_len, n)
        actual_len = end - lead
        out[lead:end, 0] = left_body[:actual_len]
        out[lead:end, 1] = right_body[:actual_len]
        return out
