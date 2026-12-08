"""Integration tests for AudioPipeline, staging approval guard, and Exporters."""

from __future__ import annotations

import json
from pathlib import Path

from game_audio_forge.core.config import AppConfig
from game_audio_forge.core.models import AssetRequest
from game_audio_forge.core.pipeline import AudioPipeline
from game_audio_forge.dsp.processor import save_audio
import numpy as np


def _make_pipeline(tmp_path: Path) -> AudioPipeline:
    cfg = AppConfig(
        staging_dir=tmp_path / "audio_staging",
        default_export_format="jangbaek",
        modal_endpoint_url=None,
        modal_api_token=None,
        modal_timeout_sec=30.0,
    )
    return AudioPipeline(cfg)


def test_jangbaek_export_contract_and_non_destructive_merge(tmp_path: Path) -> None:
    pipeline = _make_pipeline(tmp_path)
    target_game = tmp_path / "jangbaek_game"

    # Pre-seed an existing data/audio.json matching docs/export_contract_jangbaek.md
    contract_sample = Path(__file__).resolve().parent.parent / "docs" / "export_contract_jangbaek.md"
    existing_doc = json.loads(contract_sample.read_text(encoding="utf-8"))
    manifest_path = target_game / "data" / "audio.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(existing_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    # Generate BGM, 2 SFX variants, UI SFX, and 1 unapproved BGM
    pipeline.generate(
        AssetRequest(
            id="bgm_field_jangbaek",
            name="장백 산야 테마",
            category="bgm",
            prompt="traditional korean wind flute field theme",
            duration_sec=3.0,
            seed=11,
            bpm=96,
        ),
        dry_run=True,
    )
    pipeline.generate(
        AssetRequest(
            id="sfx_sword_slash_01",
            name="기본 검격",
            category="sfx",
            prompt="sharp steel sword slash 1",
            duration_sec=0.8,
            seed=21,
            variant_of="sfx_sword_slash",
        ),
        dry_run=True,
    )
    pipeline.generate(
        AssetRequest(
            id="sfx_sword_slash_02",
            name="기본 검격",
            category="sfx",
            prompt="sharp steel sword slash 2",
            duration_sec=0.8,
            seed=22,
            variant_of="sfx_sword_slash",
        ),
        dry_run=True,
    )
    pipeline.generate(
        AssetRequest(
            id="sfx_ui_confirm",
            name="UI 확인음",
            category="ui",
            prompt="soft wooden ui click",
            duration_sec=0.5,
            seed=31,
        ),
        dry_run=True,
    )
    pipeline.generate(
        AssetRequest(
            id="bgm_unapproved_draft",
            category="bgm",
            prompt="unapproved draft",
            duration_sec=3.0,
            seed=41,
        ),
        dry_run=True,
    )

    # Approve all except bgm_unapproved_draft
    for asset_id in ("bgm_field_jangbaek", "sfx_sword_slash_01", "sfx_sword_slash_02", "sfx_ui_confirm"):
        pipeline.review(asset_id, "approved", note="ready for demo")

    summary = pipeline.export(target_game, export_format="jangbaek")

    assert summary.schema_version == "jangbaek_audio_v1"
    assert "bgm_unapproved_draft" in summary.skipped_unapproved_ids
    assert "bgm_unapproved_draft" not in summary.exported_ids
    assert not (target_game / "assets" / "audio" / "bgm" / "bgm_unapproved_draft.ogg").exists()

    merged = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert merged["schema_version"] == "jangbaek_audio_v1"
    # Existing bindings & buses must be preserved intact
    assert merged["buses"] == existing_doc["buses"]
    assert merged["bindings"] == existing_doc["bindings"]

    bgm_ids = {item["id"]: item for item in merged["bgm"]}
    assert "bgm_title" in bgm_ids  # pre-existing entry preserved
    assert "bgm_field_jangbaek" in bgm_ids
    assert bgm_ids["bgm_field_jangbaek"]["path"] == "assets/audio/bgm/bgm_field_jangbaek.ogg"
    assert bgm_ids["bgm_field_jangbaek"]["bpm"] == 96
    assert (target_game / bgm_ids["bgm_field_jangbaek"]["path"]).exists()

    sfx_ids = {item["id"]: item for item in merged["sfx"]}
    assert sfx_ids["sfx_sword_slash"]["variants"] == [
        "assets/audio/sfx/sfx_sword_slash_01.wav",
        "assets/audio/sfx/sfx_sword_slash_02.wav",
    ]
    assert sfx_ids["sfx_ui_confirm"]["bus"] == "ui"
    for rel in sfx_ids["sfx_sword_slash"]["variants"] + sfx_ids["sfx_ui_confirm"]["variants"]:
        assert (target_game / rel).exists()


def test_universal_exporter_and_local_import(tmp_path: Path) -> None:
    pipeline = _make_pipeline(tmp_path)

    # Create a local WAV and run it through import_local -> DSP -> approve -> universal export
    sr = 44100
    t = np.linspace(0.0, 1.0, sr, endpoint=False, dtype=np.float32)
    wave = 0.2 * np.sin(2.0 * np.pi * 440.0 * t)
    local_wav = tmp_path / "external_chime.wav"
    save_audio(local_wav, np.stack([wave, wave], axis=-1), sr, fmt="wav")

    item = pipeline.import_local(
        local_wav,
        asset_id="sfx_level_up",
        category="sfx",
        name="레벨업 효과음",
        source="cc0_processed",
        license_name="CC0-1.0",
    )
    assert item.status == "pending"
    assert item.source == "cc0_processed"

    pipeline.review("sfx_level_up", "approved")
    target = tmp_path / "universal_game"
    summary = pipeline.export(target, export_format="universal")

    assert summary.schema_version == "1.0.0"
    doc = json.loads((target / "data" / "audio.json").read_text(encoding="utf-8"))
    assert "sfx_level_up" in doc["assets"]
    assert doc["assets"]["sfx_level_up"]["path"] == "audio/sfx/sfx_level_up.wav"
    assert (target / doc["assets"]["sfx_level_up"]["path"]).exists()
