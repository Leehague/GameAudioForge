"""Tests for Colab batch schemas, notebook syntax, and CLI `import-batch` workflow."""

from __future__ import annotations

import json
from pathlib import Path

from game_audio_forge.cli import main as cli_main
from game_audio_forge.core.batch import BatchJobManifest, ColabOutputMeta
from game_audio_forge.core.models import AssetRequest
from game_audio_forge.dsp.processor import save_audio
from game_audio_forge.providers.mock_provider import MockAudioProvider


REPO_ROOT = Path(__file__).resolve().parent.parent


def test_sample_colab_jobs_manifest_validates() -> None:
    sample_path = REPO_ROOT / "docs" / "colab_jobs_jangbaek.sample.json"
    raw = json.loads(sample_path.read_text(encoding="utf-8"))
    manifest = BatchJobManifest.model_validate(raw)

    assert manifest.schema_version == "gaf_batch_v1"
    assert len(manifest.jobs) >= 5
    by_id = {job.id: job for job in manifest.jobs}
    assert by_id["bgm_title"].effective_generation_duration() == 31.5
    assert by_id["sfx_sword_slash_01"].effective_generation_duration() == 1.2


def test_jangbaek_sfx_batch_covers_all_contract_bindings() -> None:
    sfx_batch_path = REPO_ROOT / "docs" / "colab_jobs_jangbaek_sfx.json"
    contract_path = REPO_ROOT / "docs" / "export_contract_jangbaek.md"

    batch = BatchJobManifest.model_validate(json.loads(sfx_batch_path.read_text(encoding="utf-8")))
    contract = json.loads(contract_path.read_text(encoding="utf-8"))

    # Every job in the SFX-only pack must be sfx or ui
    assert all(job.category in ("sfx", "ui") for job in batch.jobs)
    covered_ids = {job.variant_of or job.id for job in batch.jobs}

    expected_sfx_ids = set(contract["bindings"]["skills"].values()) | set(
        contract["bindings"]["events"].values()
    )
    missing = expected_sfx_ids - covered_ids
    assert not missing, f"Missing SFX bindings in colab_jobs_jangbaek_sfx.json: {missing}"


def test_colab_notebook_is_valid_json_and_compiles() -> None:
    nb_path = REPO_ROOT / "deploy" / "colab_batch.ipynb"
    nb = json.loads(nb_path.read_text(encoding="utf-8"))

    assert nb["nbformat"] == 4
    code_cells = [c for c in nb["cells"] if c["cell_type"] == "code"]
    assert len(code_cells) >= 4
    for idx, cell in enumerate(code_cells):
        source = "".join(cell["source"])
        compile(source, f"colab_batch.ipynb:cell_{idx}", "exec")


def test_cli_import_batch_resume_overwrite_and_jangbaek_export(tmp_path: Path, capsys) -> None:
    colab_out = tmp_path / "drive_outputs"
    colab_out.mkdir(parents=True)
    staging = tmp_path / "audio_staging"
    target_game = tmp_path / "jangbaek_demo"

    mock = MockAudioProvider()

    # Simulate Colab outputs: 1 BGM + 2 SFX variants + 1 broken meta missing its WAV
    specs = [
        ("bgm_title", "장백비록 메인 테마", "bgm", 4.5, None, 86),
        ("sfx_sword_slash_01", "기본 검격", "sfx", 1.0, "sfx_sword_slash", None),
        ("sfx_sword_slash_02", "기본 검격", "sfx", 1.0, "sfx_sword_slash", None),
    ]
    for asset_id, name, cat, dur, variant_of, bpm in specs:
        req = AssetRequest(id=asset_id, category=cat, prompt=f"test prompt for {asset_id}", seed=42)
        gen = mock.generate(req, duration_sec=dur)
        wav_name = f"{asset_id}.wav"
        save_audio(colab_out / wav_name, gen.samples, gen.sample_rate, fmt="wav")
        meta = ColabOutputMeta(
            id=asset_id,
            name=name,
            category=cat,
            audio_file=wav_name,
            prompt=req.prompt,
            seed=gen.seed,
            duration_requested_sec=dur,
            variant_of=variant_of,
            bpm=bpm,
        )
        (colab_out / f"{asset_id}.meta.json").write_text(
            meta.model_dump_json(indent=2),
            encoding="utf-8",
        )

    broken_meta = ColabOutputMeta(
        id="sfx_missing_wav",
        category="sfx",
        audio_file="does_not_exist.wav",
        prompt="missing file test",
    )
    (colab_out / "sfx_missing_wav.meta.json").write_text(
        broken_meta.model_dump_json(indent=2),
        encoding="utf-8",
    )

    # First import-batch run
    rc = cli_main(["--staging-dir", str(staging), "import-batch", "--dir", str(colab_out), "--json"])
    assert rc == 0
    first = json.loads(capsys.readouterr().out)["batch_import"]
    assert first["imported_ids"] == ["bgm_title", "sfx_sword_slash_01", "sfx_sword_slash_02"]
    assert first["skipped_existing_ids"] == []
    assert len(first["failed"]) == 1
    assert first["failed"][0]["id"] == "sfx_missing_wav"

    # Second import-batch run without --overwrite (Resume/idempotency check)
    rc = cli_main(["--staging-dir", str(staging), "import-batch", "--dir", str(colab_out), "--json"])
    assert rc == 0
    second = json.loads(capsys.readouterr().out)["batch_import"]
    assert second["imported_ids"] == []
    assert second["skipped_existing_ids"] == ["bgm_title", "sfx_sword_slash_01", "sfx_sword_slash_02"]

    # Third import-batch run with --overwrite --ids bgm_title
    rc = cli_main(
        [
            "--staging-dir",
            str(staging),
            "import-batch",
            "--dir",
            str(colab_out),
            "--overwrite",
            "--ids",
            "bgm_title",
            "--json",
        ]
    )
    assert rc == 0
    third = json.loads(capsys.readouterr().out)["batch_import"]
    assert third["imported_ids"] == ["bgm_title"]

    # Approve all 3 and export to Jangbaek contract
    for asset_id in ("bgm_title", "sfx_sword_slash_01", "sfx_sword_slash_02"):
        assert cli_main(["--staging-dir", str(staging), "approve", "--id", asset_id, "--json"]) == 0
        capsys.readouterr()

    assert (
        cli_main(
            [
                "--staging-dir",
                str(staging),
                "export",
                "--target-dir",
                str(target_game),
                "--format",
                "jangbaek",
                "--json",
            ]
        )
        == 0
    )
    capsys.readouterr()

    exported = json.loads((target_game / "data" / "audio.json").read_text(encoding="utf-8"))
    assert exported["schema_version"] == "jangbaek_audio_v1"
    assert exported["bgm"][0]["id"] == "bgm_title"
    assert exported["bgm"][0]["meta"]["source"] == "ai_stable_audio"
    assert exported["bgm"][0]["meta"]["license"] == "Stability-Community"
    assert exported["sfx"][0]["id"] == "sfx_sword_slash"
    assert exported["sfx"][0]["variants"] == [
        "assets/audio/sfx/sfx_sword_slash_01.wav",
        "assets/audio/sfx/sfx_sword_slash_02.wav",
    ]
