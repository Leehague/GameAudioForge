"""Unit tests for ModalAudioProvider using httpx.MockTransport (no network needed)."""

from __future__ import annotations

import io
import json
from pathlib import Path

import httpx
import numpy as np
import pytest
import soundfile as sf

from game_audio_forge.core.config import AppConfig
from game_audio_forge.core.models import AssetRequest
from game_audio_forge.providers.modal_provider import ModalAudioProvider


def _wav_bytes(duration_sec: float = 0.5, sr: int = 44100) -> bytes:
    n = int(duration_sec * sr)
    t = np.linspace(0.0, duration_sec, n, endpoint=False, dtype=np.float32)
    stereo = np.stack([0.1 * np.sin(2.0 * np.pi * 220.0 * t)] * 2, axis=-1)
    buf = io.BytesIO()
    sf.write(buf, stereo, sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()


def test_modal_provider_sends_bearer_token_and_decodes_wav(tmp_path: Path) -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["auth"] = request.headers.get("Authorization")
        captured["url"] = str(request.url)
        captured["body"] = request.content.decode("utf-8")
        return httpx.Response(
            status_code=200,
            content=_wav_bytes(),
            headers={
                "Content-Type": "audio/wav",
                "X-Seed": "777",
                "X-Model-Id": "stabilityai/stable-audio-open-1.0",
                "X-Inference-Sec": "2.41",
            },
        )

    cfg = AppConfig(
        staging_dir=tmp_path / "staging",
        default_export_format="jangbaek",
        modal_endpoint_url="https://example.modal.run/generate",
        modal_api_token="secret-token-123",
        modal_timeout_sec=30.0,
    )
    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = ModalAudioProvider(cfg, client=client)

    req = AssetRequest(id="bgm_test", category="bgm", prompt="mountain flute", seed=777)
    gen = provider.generate(req, duration_sec=60.0)  # intentionally > 47s to test clamping

    assert captured["auth"] == "Bearer secret-token-123"
    parsed_body = json.loads(str(captured["body"]))
    assert parsed_body["duration_sec"] == 47.0
    assert parsed_body["prompt"] == "mountain flute"
    assert gen.sample_rate == 44100
    assert gen.samples.shape[1] == 2
    assert gen.seed == 777
    assert gen.license == "Stability-Community"
    assert gen.inference_sec == 2.41


def test_modal_provider_requires_env_configuration(tmp_path: Path) -> None:
    cfg = AppConfig(
        staging_dir=tmp_path / "staging",
        default_export_format="jangbaek",
        modal_endpoint_url=None,
        modal_api_token=None,
        modal_timeout_sec=30.0,
    )
    provider = ModalAudioProvider(cfg)
    req = AssetRequest(id="sfx_test", category="sfx", prompt="boom")
    with pytest.raises(RuntimeError, match="MODAL_ENDPOINT_URL"):
        provider.generate(req, duration_sec=2.0)
