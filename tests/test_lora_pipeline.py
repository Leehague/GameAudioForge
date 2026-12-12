"""Tests for Gugak dataset preparation, dataset-push CLI, and Colab LoRA training notebook."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import zipfile

import numpy as np
import soundfile as sf

from game_audio_forge.cli import main as cli_main
from game_audio_forge.core.dataset_prep import build_gugak_caption
from game_audio_forge.core.drive_sync import DriveSyncAdapter


REPO_ROOT = Path(__file__).resolve().parent.parent


def _write_test_wav(path: Path, duration_sec: float, sr: int = 44100, mono: bool = False) -> None:
    n = int(round(duration_sec * sr))
    lead = int(0.15 * sr)
    trail = int(0.15 * sr)
    body_n = max(1, n - lead - trail)
    t = np.linspace(0.0, body_n / sr, body_n, endpoint=False, dtype=np.float32)
    sig = 0.25 * np.sin(2.0 * np.pi * 330.0 * t)
    full = np.concatenate([np.zeros(lead, dtype=np.float32), sig, np.zeros(trail, dtype=np.float32)])
    data = full if mono else np.stack([full, full], axis=-1)
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), data, sr, format="WAV", subtype="PCM_16")


def test_gugak_korean_caption_mapping() -> None:
    c1 = build_gugak_caption(Path("가야금_산조_농현_01.wav"), trigger_word="joseon_gugak")
    assert "joseon_gugak" in c1
    assert "gayageum" in c1
    assert "sanjo" in c1

    c2 = build_gugak_caption(Path("타악기/편경_단음_02.wav"), trigger_word="joseon_gugak")
    assert "pyeongyeong" in c2
    assert "single clean isolated hit" in c2

    c3 = build_gugak_caption(Path("징_강타_여운.wav"), trigger_word="joseon_gugak")
    assert "jing" in c3
    assert "resonant decay" in c3


def test_cli_dataset_prep_and_push_with_zip_and_resample(tmp_path: Path, capsys) -> None:
    raw_dir = tmp_path / "gugak_downloads"
    raw_dir.mkdir()

    # 1) Direct Korean WAV (mono 22050Hz -> should resample to stereo 44100Hz)
    _write_test_wav(raw_dir / "대금_정악_01.wav", duration_sec=1.4, sr=22050, mono=True)
    # 2) Direct WAV with manual sidecar .txt caption override
    _write_test_wav(raw_dir / "징_타격.wav", duration_sec=1.2, sr=44100, mono=False)
    (raw_dir / "징_타격.txt").write_text("deep ceremonial bronze gong hit", encoding="utf-8")
    # 3) ZIP archive containing another Korean WAV (like National Gugak Center batch downloads)
    inner_wav = tmp_path / "가야금_글리산도.wav"
    _write_test_wav(inner_wav, duration_sec=1.5, sr=44100, mono=False)
    with zipfile.ZipFile(raw_dir / "gugak_pack.zip", "w") as zf:
        zf.write(inner_wav, arcname="현악기/가야금_글리산도.wav")
    # 4) Ultra-short silent file that should be skipped
    sf.write(str(raw_dir / "tiny_noise.wav"), np.zeros((100, 2), dtype=np.float32), 44100)

    out_ds = tmp_path / "prepared_joseon"
    rc = cli_main(
        [
            "dataset-prep",
            "--src",
            str(raw_dir),
            "--out",
            str(out_ds),
            "--name",
            "joseon_gugak",
            "--trigger",
            "joseon_gugak",
            "--json",
        ]
    )
    assert rc == 0
    prep_out = json.loads(capsys.readouterr().out)["dataset_prep"]
    assert prep_out["clip_count"] == 3
    assert len(prep_out["skipped_files"]) == 1
    assert (out_ds / "ATTRIBUTION.txt").exists()
    assert (out_ds / "dataset_info.json").exists()

    lines = [json.loads(ln) for ln in (out_ds / "metadata.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines) == 3
    prompts = [ln["prompt"] for ln in lines]
    assert all("joseon_gugak" in p for p in prompts)
    assert any("daegeum" in p for p in prompts)
    assert any("gayageum" in p for p in prompts)
    assert any("deep ceremonial bronze gong hit" in p for p in prompts)

    # Verify every processed WAV is stereo 44.1kHz
    for ln in lines:
        samples, sr = sf.read(str(out_ds / ln["file_name"]), always_2d=True)
        assert sr == 44100
        assert samples.shape[1] == 2

    # Push prepared dataset ZIP to local fake Drive directory
    fake_drive = tmp_path / "MyDrive_GameAudioForge"
    rc = cli_main(
        [
            "dataset-push",
            "--dir",
            str(out_ds),
            "--name",
            "joseon_gugak",
            "--drive-dir",
            str(fake_drive),
            "--json",
        ]
    )
    assert rc == 0
    push_out = json.loads(capsys.readouterr().out)["dataset_push"]
    assert push_out["action"] == "created"
    assert push_out["zip_size_bytes"] > 1000
    assert (fake_drive / "datasets" / "joseon_gugak.zip").exists()


def test_drive_sync_push_dataset_via_gdrive_cli(tmp_path: Path) -> None:
    ds_dir = tmp_path / "joseon_gugak"
    (ds_dir / "audio").mkdir(parents=True)
    _write_test_wav(ds_dir / "audio" / "clip_0001.wav", duration_sec=0.8)
    (ds_dir / "metadata.jsonl").write_text(
        json.dumps({"file_name": "audio/clip_0001.wav", "prompt": "joseon_gugak, jing"}) + "\n",
        encoding="utf-8",
    )

    state = {"created_folder": False, "uploaded": False}

    def fake_runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
        if cmd[:3] == ["gdrive", "readonly", "search"]:
            return subprocess.CompletedProcess(
                cmd,
                0,
                json.dumps([{"id": "root_id", "name": "GameAudioForge", "mimeType": "application/vnd.google-apps.folder"}]),
                "",
            )
        if cmd[:4] == ["gdrive", "readonly", "ls", "root_id"]:
            items = []
            if state["created_folder"]:
                items.append({"id": "datasets_id", "name": "datasets", "mimeType": "application/vnd.google-apps.folder"})
            return subprocess.CompletedProcess(cmd, 0, json.dumps(items), "")
        if cmd[:4] == ["gdrive", "mutate", "mkdir", "datasets"]:
            state["created_folder"] = True
            return subprocess.CompletedProcess(cmd, 0, "Created", "")
        if cmd[:4] == ["gdrive", "readonly", "ls", "datasets_id"]:
            items = []
            if state["uploaded"]:
                items.append({"id": "zip_id", "name": "joseon_gugak.zip", "mimeType": "application/zip"})
            return subprocess.CompletedProcess(cmd, 0, json.dumps(items), "")
        if cmd[:3] == ["gdrive", "mutate", "upload"]:
            state["uploaded"] = True
            return subprocess.CompletedProcess(cmd, 0, "Uploaded", "")
        raise AssertionError(f"Unexpected command: {cmd}")

    adapter = DriveSyncAdapter(runner=fake_runner)
    res = adapter.push_dataset(ds_dir, dataset_name="joseon_gugak")
    assert res.backend == "gdrive_cli"
    assert res.action == "created"
    assert res.remote_file_id == "zip_id"


def test_lora_training_and_batch_notebooks_compile() -> None:
    for nb_name in ("colab_train_lora.ipynb", "colab_batch.ipynb"):
        nb_path = REPO_ROOT / "deploy" / nb_name
        nb = json.loads(nb_path.read_text(encoding="utf-8"))
        assert nb["nbformat"] == 4
        code_cells = [c for c in nb["cells"] if c["cell_type"] == "code"]
        assert len(code_cells) >= 4
        for idx, cell in enumerate(code_cells):
            compile("".join(cell["source"]), f"{nb_name}:cell_{idx}", "exec")
