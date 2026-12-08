"""Modal HTTPS Web Endpoint provider adapter for Stable Audio Open 1.0."""

from __future__ import annotations

import io
import time

import httpx
import numpy as np
import soundfile as sf

from game_audio_forge.core.config import AppConfig
from game_audio_forge.core.models import AssetRequest
from game_audio_forge.providers.base import GeneratedAudio


class ModalAudioProvider:
    """Calls a deployed Modal HTTPS endpoint (deploy/modal_app.py) via httpx."""

    name = "modal"
    MAX_DURATION_SEC = 47.0  # Stable Audio Open 1.0 hard ceiling

    def __init__(
        self,
        config: AppConfig,
        *,
        client: httpx.Client | None = None,
    ) -> None:
        self._config = config
        self._client = client

    def generate(self, request: AssetRequest, *, duration_sec: float) -> GeneratedAudio:
        if not self._config.modal_endpoint_url:
            raise RuntimeError(
                "MODAL_ENDPOINT_URL is not configured. Set it in .env or use --dry-run."
            )
        if not self._config.modal_api_token:
            raise RuntimeError(
                "MODAL_API_TOKEN is not configured. Set it in .env or use --dry-run."
            )

        clamped_duration = min(max(float(duration_sec), 0.5), self.MAX_DURATION_SEC)
        payload = {
            "prompt": request.prompt,
            "duration_sec": clamped_duration,
            "seed": request.seed,
            "steps": request.steps,
            "cfg_scale": request.cfg_scale,
        }
        headers = {
            "Authorization": f"Bearer {self._config.modal_api_token}",
            "Content-Type": "application/json",
            "Accept": "audio/wav",
        }

        t0 = time.perf_counter()
        if self._client is not None:
            response = self._client.post(
                self._config.modal_endpoint_url,
                json=payload,
                headers=headers,
                timeout=self._config.modal_timeout_sec,
            )
        else:
            with httpx.Client(timeout=self._config.modal_timeout_sec) as client:
                response = client.post(
                    self._config.modal_endpoint_url,
                    json=payload,
                    headers=headers,
                )

        if response.status_code >= 400:
            detail = response.text[:500]
            raise RuntimeError(
                f"Modal endpoint returned HTTP {response.status_code}: {detail}"
            )

        samples, sample_rate = sf.read(
            io.BytesIO(response.content),
            dtype="float32",
            always_2d=True,
        )
        if samples.shape[1] == 1:
            samples = np.repeat(samples, 2, axis=1)
        elif samples.shape[1] > 2:
            samples = samples[:, :2]

        seed_header = response.headers.get("X-Seed")
        seed = int(seed_header) if seed_header and seed_header.lstrip("-").isdigit() else (request.seed or 0)
        model_id = response.headers.get("X-Model-Id", "stabilityai/stable-audio-open-1.0")
        inf_header = response.headers.get("X-Inference-Sec")
        try:
            inference_sec = float(inf_header) if inf_header else round(time.perf_counter() - t0, 3)
        except ValueError:
            inference_sec = round(time.perf_counter() - t0, 3)

        return GeneratedAudio(
            samples=samples.astype(np.float32),
            sample_rate=int(sample_rate),
            seed=seed,
            provider="modal:stable-audio-open-1.0",
            source="ai_stable_audio",
            model_id=model_id,
            license="Stability-Community",
            inference_sec=inference_sec,
        )
