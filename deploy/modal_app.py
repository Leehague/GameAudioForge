"""Modal Serverless GPU worker for Stable Audio Open 1.0.

Deploy once with:
    modal secret create gaf-secrets HF_TOKEN=hf_... MODAL_API_TOKEN=your-secret-token
    modal deploy deploy/modal_app.py

Then copy the printed HTTPS endpoint URL and MODAL_API_TOKEN into your local `.env`.
"""

from __future__ import annotations

import io
import os
import secrets
import time
from typing import Any

import modal

APP_NAME = "game-audio-forge-stable-audio"
MODEL_ID = "stabilityai/stable-audio-open-1.0"
HF_CACHE_DIR = "/cache/huggingface"

app = modal.App(APP_NAME)
hf_cache_volume = modal.Volume.from_name("gaf-hf-cache", create_if_missing=True)

image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("libsndfile1")
    .pip_install(
        "torch==2.5.1",
        "diffusers>=0.31.0",
        "transformers>=4.46.0",
        "accelerate>=1.0.0",
        "safetensors>=0.4.5",
        "soundfile>=0.12.1",
        "numpy>=1.26.0",
        "fastapi[standard]>=0.115.0",
        "torchsde>=0.2.6",
    )
    .env({"HF_HOME": HF_CACHE_DIR})
)


@app.cls(
    image=image,
    gpu="L4",
    volumes={HF_CACHE_DIR: hf_cache_volume},
    secrets=[modal.Secret.from_name("gaf-secrets")],
    scaledown_window=120,
    timeout=300,
)
class StableAudioWorker:
    """Warm-loaded Stable Audio Open 1.0 worker exposing an authenticated HTTPS POST endpoint."""

    @modal.enter()
    def load_model(self) -> None:
        import torch
        from diffusers import StableAudioPipeline

        hf_token = os.environ.get("HF_TOKEN")
        self.pipe = StableAudioPipeline.from_pretrained(
            MODEL_ID,
            torch_dtype=torch.float16,
            token=hf_token,
        ).to("cuda")
        hf_cache_volume.commit()

    @modal.fastapi_endpoint(method="POST")
    def generate(self, payload: dict[str, Any], request: Any) -> Any:
        import numpy as np
        import soundfile as sf
        import torch
        from fastapi import HTTPException, Response

        expected_token = os.environ.get("MODAL_API_TOKEN", "")
        auth_header = request.headers.get("authorization", "")
        if not expected_token or not auth_header.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Missing or invalid Bearer token")
        provided_token = auth_header[len("Bearer ") :].strip()
        if not secrets.compare_digest(provided_token, expected_token):
            raise HTTPException(status_code=403, detail="Invalid API token")

        prompt = str(payload.get("prompt", "")).strip()
        if not prompt:
            raise HTTPException(status_code=400, detail="prompt is required")

        duration_sec = float(payload.get("duration_sec", 10.0))
        duration_sec = min(max(duration_sec, 0.5), 47.0)
        steps = int(payload.get("steps", 100))
        steps = min(max(steps, 10), 200)
        cfg_scale = float(payload.get("cfg_scale", 7.0))
        seed_raw = payload.get("seed")
        seed = int(seed_raw) if seed_raw is not None else secrets.randbelow(2**31 - 1)

        t0 = time.perf_counter()
        generator = torch.Generator(device="cuda").manual_seed(seed)
        result = self.pipe(
            prompt=prompt,
            negative_prompt="low quality, distortion, clipping, noise",
            num_inference_steps=steps,
            audio_end_in_s=duration_sec,
            guidance_scale=cfg_scale,
            num_waveforms_per_prompt=1,
            generator=generator,
        )
        audio_tensor = result.audios[0].T.float().cpu().numpy()
        audio_np = np.clip(audio_tensor, -1.0, 1.0)
        sample_rate = int(self.pipe.vae.sampling_rate)

        buf = io.BytesIO()
        sf.write(buf, audio_np, sample_rate, format="WAV", subtype="PCM_16")
        elapsed = round(time.perf_counter() - t0, 3)

        return Response(
            content=buf.getvalue(),
            media_type="audio/wav",
            headers={
                "X-Seed": str(seed),
                "X-Model-Id": MODEL_ID,
                "X-Inference-Sec": str(elapsed),
            },
        )
