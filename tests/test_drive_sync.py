"""Unit tests for DriveSyncAdapter, batch-push, batch-pull-log, and _run_log.json."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess

from game_audio_forge.cli import main as cli_main
from game_audio_forge.core.batch import ColabRunLog
from game_audio_forge.core.drive_sync import DriveSyncAdapter, validate_batch_jobs_file


REPO_ROOT = Path(__file__).resolve().parent.parent


def test_jangbaek_gaf_batch_validates_and_notebook_logs_run_log() -> None:
    batch_file = REPO_ROOT / "jangbaek_gaf_batch.json"
    if batch_file.exists():
        manifest = validate_batch_jobs_file(batch_file)
        assert manifest.schema_version == "gaf_batch_v1"
        assert len(manifest.jobs) == 18

    nb_text = (REPO_ROOT / "deploy" / "colab_batch.ipynb").read_text(encoding="utf-8")
    assert "_run_log.json" in nb_text
    assert "gaf_colab_run_log_v1" in nb_text
    assert "should_skip_resume" in nb_text
    assert "prompt_changed" in nb_text
    assert "seed_changed" in nb_text
    assert "force_flag" in nb_text


def test_cli_batch_push_and_pull_log_local_drive_dir(tmp_path: Path, capsys) -> None:
    jobs_src = REPO_ROOT / "docs" / "colab_jobs_jangbaek_sfx.json"
    fake_drive = tmp_path / "MyDrive_GameAudioForge"

    # First push -> created
    rc = cli_main(
        [
            "batch-push",
            "--jobs",
            str(jobs_src),
            "--drive-dir",
            str(fake_drive),
            "--json",
        ]
    )
    assert rc == 0
    out1 = json.loads(capsys.readouterr().out)
    assert out1["ok"] is True
    assert out1["batch_push"]["backend"] == "local_drive_dir"
    assert out1["batch_push"]["action"] == "created"
    assert (fake_drive / "jobs" / "colab_jobs.json").exists()

    # Second push -> updated
    rc = cli_main(
        [
            "batch-push",
            "--jobs",
            str(jobs_src),
            "--drive-dir",
            str(fake_drive),
            "--json",
        ]
    )
    assert rc == 0
    out2 = json.loads(capsys.readouterr().out)
    assert out2["batch_push"]["action"] == "updated"

    # Simulate Colab writing outputs/_run_log.json
    outputs_dir = fake_drive / "outputs"
    outputs_dir.mkdir(parents=True, exist_ok=True)
    log_doc = ColabRunLog(
        status="partial",
        gpu_name="Tesla T4",
        total_jobs=2,
        generated_ids=["sfx_roll"],
        failed_jobs=[{"id": "sfx_coin", "error": "CUDA OOM"}],
    )
    (outputs_dir / "_run_log.json").write_text(log_doc.model_dump_json(indent=2), encoding="utf-8")

    local_log_copy = tmp_path / "pulled_log.json"
    rc = cli_main(
        [
            "batch-pull-log",
            "--drive-dir",
            str(fake_drive),
            "--out",
            str(local_log_copy),
            "--json",
        ]
    )
    assert rc == 0
    pulled = json.loads(capsys.readouterr().out)
    assert pulled["ok"] is True
    assert pulled["run_log"]["status"] == "partial"
    assert pulled["run_log"]["generated_ids"] == ["sfx_roll"]
    assert pulled["run_log"]["failed_jobs"][0]["id"] == "sfx_coin"
    assert local_log_copy.exists()


def test_drive_sync_gdrive_cli_update_and_retry(tmp_path: Path) -> None:
    jobs_src = REPO_ROOT / "docs" / "colab_jobs_jangbaek_sfx.json"
    calls: list[list[str]] = []
    state = {"rate_limited_once": False}

    def fake_runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        if cmd[:3] == ["gdrive", "readonly", "search"]:
            if not state["rate_limited_once"]:
                state["rate_limited_once"] = True
                return subprocess.CompletedProcess(cmd, 1, "", "RATE_LIMIT_EXCEEDED")
            return subprocess.CompletedProcess(
                cmd,
                0,
                json.dumps(
                    [
                        {
                            "id": "root_folder_id",
                            "name": "GameAudioForge",
                            "mimeType": "application/vnd.google-apps.folder",
                        }
                    ]
                ),
                "",
            )
        if cmd[:4] == ["gdrive", "readonly", "ls", "root_folder_id"]:
            return subprocess.CompletedProcess(
                cmd,
                0,
                json.dumps(
                    [
                        {
                            "id": "jobs_folder_id",
                            "name": "jobs",
                            "mimeType": "application/vnd.google-apps.folder",
                        },
                        {
                            "id": "outputs_folder_id",
                            "name": "outputs",
                            "mimeType": "application/vnd.google-apps.folder",
                        },
                    ]
                ),
                "",
            )
        if cmd[:4] == ["gdrive", "readonly", "ls", "jobs_folder_id"]:
            return subprocess.CompletedProcess(
                cmd,
                0,
                json.dumps(
                    [
                        {
                            "id": "existing_jobs_file_id",
                            "name": "colab_jobs.json",
                            "mimeType": "application/json",
                        }
                    ]
                ),
                "",
            )
        if cmd[:4] == ["gdrive", "mutate", "update", "existing_jobs_file_id"]:
            return subprocess.CompletedProcess(cmd, 0, "Updated", "")
        if cmd[:4] == ["gdrive", "readonly", "ls", "outputs_folder_id"]:
            return subprocess.CompletedProcess(
                cmd,
                0,
                json.dumps([{"id": "run_log_id", "name": "_run_log.json", "mimeType": "application/json"}]),
                "",
            )
        if cmd[:4] == ["gdrive", "readonly", "download", "run_log_id"]:
            out_idx = cmd.index("--out") + 1
            Path(cmd[out_idx]).write_text(
                ColabRunLog(status="ok", total_jobs=12, generated_ids=["sfx_roll"]).model_dump_json(),
                encoding="utf-8",
            )
            return subprocess.CompletedProcess(cmd, 0, "Downloaded", "")
        raise AssertionError(f"Unexpected gdrive call: {cmd}")

    adapter = DriveSyncAdapter(runner=fake_runner)
    summary = adapter.push_jobs(jobs_src)
    assert summary.backend == "gdrive_cli"
    assert summary.action == "updated"
    assert summary.remote_file_id == "existing_jobs_file_id"

    log = adapter.pull_run_log(out_path=tmp_path / "log.json")
    assert log.status == "ok"
    assert log.generated_ids == ["sfx_roll"]


def test_cli_batch_pull_ids_and_overwrite_local_drive_dir(tmp_path: Path, capsys) -> None:
    fake_drive = tmp_path / "MyDrive_GameAudioForge"
    outputs_dir = fake_drive / "outputs"
    outputs_dir.mkdir(parents=True)
    local_dl = tmp_path / "downloads"

    # Create two assets in fake Drive outputs
    for asset_id, body in (("sfx_coin", b"WAV_V1_COIN"), ("sfx_shield_up", b"WAV_V1_SHIELD")):
        (outputs_dir / f"{asset_id}.wav").write_bytes(body)
        (outputs_dir / f"{asset_id}.meta.json").write_text(
            json.dumps({"id": asset_id, "version": 1}),
            encoding="utf-8",
        )
    (outputs_dir / "_run_log.json").write_text("{}", encoding="utf-8")  # should be ignored by batch-pull

    # 1. Pull only sfx_coin
    rc = cli_main(
        [
            "batch-pull",
            "--drive-dir",
            str(fake_drive),
            "--out-dir",
            str(local_dl),
            "--ids",
            "sfx_coin",
            "--json",
        ]
    )
    assert rc == 0
    out1 = json.loads(capsys.readouterr().out)["batch_pull"]
    assert out1["downloaded_files"] == ["sfx_coin.meta.json", "sfx_coin.wav"]
    assert not (local_dl / "sfx_shield_up.wav").exists()

    # 2. Update sfx_coin on Drive; pull WITHOUT --overwrite skips it
    (outputs_dir / "sfx_coin.wav").write_bytes(b"WAV_V2_COIN")
    rc = cli_main(
        [
            "batch-pull",
            "--drive-dir",
            str(fake_drive),
            "--out-dir",
            str(local_dl),
            "--ids",
            "sfx_coin",
            "--json",
        ]
    )
    assert rc == 0
    out2 = json.loads(capsys.readouterr().out)["batch_pull"]
    assert out2["downloaded_files"] == []
    assert out2["skipped_existing_files"] == ["sfx_coin.meta.json", "sfx_coin.wav"]
    assert (local_dl / "sfx_coin.wav").read_bytes() == b"WAV_V1_COIN"

    # 3. Pull WITH --overwrite replaces local file atomically
    rc = cli_main(
        [
            "batch-pull",
            "--drive-dir",
            str(fake_drive),
            "--out-dir",
            str(local_dl),
            "--ids",
            "sfx_coin",
            "--overwrite",
            "--json",
        ]
    )
    assert rc == 0
    out3 = json.loads(capsys.readouterr().out)["batch_pull"]
    assert out3["downloaded_files"] == ["sfx_coin.meta.json", "sfx_coin.wav"]
    assert (local_dl / "sfx_coin.wav").read_bytes() == b"WAV_V2_COIN"
