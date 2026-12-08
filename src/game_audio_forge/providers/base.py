"""Base protocol and value object for audio generation providers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import numpy as np

from game_audio_forge.core.models import AssetRequest


@dataclass(frozen=True)
class GeneratedAudio:
    """Raw audio returned by a provider adapter before DSP post-processing."""

    samples: np.ndarray  # float32 stereo array of shape (n_samples, 2)
    sample_rate: int
    seed: int
    provider: str
    source: str
    model_id: str
    license: str
    inference_sec: float = 0.0


class AudioProvider(Protocol):
    """Strategy interface for any AI or synthetic audio backend."""

    name: str

    def generate(self, request: AssetRequest, *, duration_sec: float) -> GeneratedAudio:
        """Generate raw stereo audio for the given request."""
        ...
