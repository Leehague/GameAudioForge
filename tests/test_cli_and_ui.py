"""End-to-end tests for CLI (--json) commands and PySide6 GUI --self-test."""

from __future__ import annotations

import json
from pathlib import Path

from game_audio_forge.cli import main as cli_main


def test_cli_dry_run_lifecycle_json(tmp_path: Path, capsys) -> None:
    staging = tmp_path / "audio_staging"
    target = tmp_path / "game_demo"

    # 1. Generate BGM via --dry-run --json
    rc = cli_main(
        [
            "--staging-dir",
            str(staging),
            "generate",
            "--id",
            "bgm_title",
            "--name",
            "장백비록 메인 테마",
            "--category",
            "bgm",
            "--prompt",
            "epic korean traditional flute and drums",
            "--duration",
            "3.0",
            "--bpm",
            "86",
            "--dry-run",
            "--json",
        ]
    )
    assert rc == 0
    gen_out = json.loads(capsys.readouterr().out)
    assert gen_out["ok"] is True
    assert gen_out["item"]["status"] == "pending"

    # 2. Check status --json
    rc = cli_main(["--staging-dir", str(staging), "status", "--json"])
    assert rc == 0
    status_out = json.loads(capsys.readouterr().out)
    assert status_out["count"] == 1

    # 3. Approve --json
    rc = cli_main(["--staging-dir", str(staging), "approve", "--id", "bgm_title", "--note", "LGTM", "--json"])
    assert rc == 0
    approve_out = json.loads(capsys.readouterr().out)
    assert approve_out["item"]["status"] == "approved"

    # 4. Export to Jangbaek contract --json
    rc = cli_main(
        [
            "--staging-dir",
            str(staging),
            "export",
            "--target-dir",
            str(target),
            "--format",
            "jangbaek",
            "--json",
        ]
    )
    assert rc == 0
    export_out = json.loads(capsys.readouterr().out)
    assert export_out["ok"] is True
    assert export_out["export"]["exported_ids"] == ["bgm_title"]
    assert (target / "data" / "audio.json").exists()
    assert (target / "assets" / "audio" / "bgm" / "bgm_title.ogg").exists()


def test_cli_ui_self_test_json(capsys) -> None:
    rc = cli_main(["ui", "--self-test", "--json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    assert out["self_test"] == "passed"
    assert out["schema_version"] == "jangbaek_audio_v1"
