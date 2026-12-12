"""LLM-friendly CLI (--json) and GUI launcher for GameAudioForge."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Sequence

from game_audio_forge.core.config import AppConfig
from game_audio_forge.core.dataset_prep import prepare_gugak_dataset
from game_audio_forge.core.drive_sync import DriveSyncAdapter
from game_audio_forge.core.models import AssetRequest
from game_audio_forge.core.pipeline import AudioPipeline


def _emit(payload: dict[str, Any], *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    if not payload.get("ok", True):
        print(f"[ERROR] {payload.get('error', 'Unknown error')}", file=sys.stderr)
        return

    for key, value in payload.items():
        if key == "ok":
            continue
        if isinstance(value, (dict, list)):
            print(f"{key}: {json.dumps(value, ensure_ascii=False, indent=2)}")
        else:
            print(f"{key}: {value}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="audio_tool.py",
        description="GameAudioForge — AI game music/SFX generation, DSP, review GUI, and export CLI",
    )
    parser.add_argument(
        "--staging-dir",
        type=Path,
        default=None,
        help="Override audio_staging directory path",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    # generate
    p_gen = sub.add_parser("generate", help="Generate audio via Provider -> DSP -> audio_staging/")
    p_gen.add_argument("--id", required=True, help="Unique asset ID (e.g. bgm_title, sfx_sword_slash_01)")
    p_gen.add_argument("--category", required=True, choices=["bgm", "sfx", "ui", "ambience"])
    p_gen.add_argument("--prompt", required=True, help="Text prompt describing the music or SFX")
    p_gen.add_argument("--name", default=None, help="Human-readable display name")
    p_gen.add_argument("--duration", type=float, default=None, help="Target output duration in seconds")
    p_gen.add_argument("--seed", type=int, default=None, help="Optional deterministic seed")
    p_gen.add_argument("--steps", type=int, default=100, help="Diffusion inference steps")
    p_gen.add_argument("--cfg-scale", type=float, default=7.0, help="Classifier-free guidance scale")
    p_gen.add_argument("--provider", default="modal", choices=["modal", "mock"])
    p_gen.add_argument("--variant-of", default=None, help="Parent SFX ID for multi-variant grouping")
    p_gen.add_argument("--volume", type=float, default=None, help="Default playback volume (0.0 - 2.0)")
    p_gen.add_argument("--bpm", type=int, default=None, help="Optional BGM tempo in BPM")
    p_gen.add_argument("--loop", action=argparse.BooleanOptionalAction, default=None)
    p_gen.add_argument("--target-lufs", type=float, default=None, help="Override DSP target LUFS")
    p_gen.add_argument("--crossfade-sec", type=float, default=None, help="Override seamless loop crossfade seconds")
    p_gen.add_argument("--dry-run", action="store_true", help="Use offline deterministic MockAudioProvider")
    p_gen.add_argument("--json", action="store_true", dest="as_json", help="Emit structured JSON output")

    # import (local/CC0 audio into same DSP + staging workflow)
    p_imp = sub.add_parser("import", help="Import a local audio file into DSP -> audio_staging/")
    p_imp.add_argument("--file", required=True, type=Path, help="Path to local WAV/OGG/FLAC audio file")
    p_imp.add_argument("--id", required=True, help="Unique asset ID")
    p_imp.add_argument("--category", required=True, choices=["bgm", "sfx", "ui", "ambience"])
    p_imp.add_argument("--name", default=None)
    p_imp.add_argument("--source", default="import", help="Provenance source label (e.g. import, cc0_processed)")
    p_imp.add_argument("--license", default="commercial_owned", dest="license_name")
    p_imp.add_argument("--variant-of", default=None)
    p_imp.add_argument("--volume", type=float, default=None)
    p_imp.add_argument("--bpm", type=int, default=None)
    p_imp.add_argument("--loop", action=argparse.BooleanOptionalAction, default=None)
    p_imp.add_argument("--target-lufs", type=float, default=None)
    p_imp.add_argument("--crossfade-sec", type=float, default=None)
    p_imp.add_argument("--json", action="store_true", dest="as_json")

    # import-batch (Colab / Google Drive output folder -> DSP -> audio_staging/)
    p_imp_batch = sub.add_parser(
        "import-batch",
        help="Batch-import Colab/Drive outputs (*.meta.json + .wav) through DSP into audio_staging/",
    )
    p_imp_batch.add_argument(
        "--dir",
        required=True,
        type=Path,
        dest="source_dir",
        help="Directory containing Colab output *.meta.json and .wav files",
    )
    p_imp_batch.add_argument(
        "--overwrite",
        action="store_true",
        help="Re-import and re-process items even if their ID already exists in audio_staging/",
    )
    p_imp_batch.add_argument(
        "--ids",
        default=None,
        help="Optional comma-separated subset of asset IDs to import",
    )
    p_imp_batch.add_argument("--json", action="store_true", dest="as_json")

    # batch-push (validate gaf_batch_v1 JSON and upload/update on Google Drive)
    p_bpush = sub.add_parser(
        "batch-push",
        help="Validate a batch jobs JSON (gaf_batch_v1) and upload/update it to Google Drive jobs/",
    )
    p_bpush.add_argument("--jobs", required=True, type=Path, help="Local batch JSON file (e.g. jangbaek_gaf_batch.json)")
    p_bpush.add_argument("--remote-folder", default="GameAudioForge", help="Top-level Drive folder name")
    p_bpush.add_argument("--remote-name", default="colab_jobs.json", help="Target filename inside Drive jobs/")
    p_bpush.add_argument(
        "--drive-dir",
        type=Path,
        default=None,
        help="Optional local Google Drive synced directory (e.g. G:\\내 드라이브\\GameAudioForge); omits gdrive CLI",
    )
    p_bpush.add_argument("--json", action="store_true", dest="as_json")

    # batch-pull-log (download Colab outputs/_run_log.json for feedback & error diagnosis)
    p_blog = sub.add_parser(
        "batch-pull-log",
        help="Download and display Colab outputs/_run_log.json from Google Drive",
    )
    p_blog.add_argument("--remote-folder", default="GameAudioForge", help="Top-level Drive folder name")
    p_blog.add_argument(
        "--drive-dir",
        type=Path,
        default=None,
        help="Optional local Google Drive synced directory",
    )
    p_blog.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Optional local path to save a copy of _run_log.json",
    )
    p_blog.add_argument("--json", action="store_true", dest="as_json")

    # batch-pull (download Colab outputs/*.wav & *.meta.json from Google Drive)
    p_bpull = sub.add_parser(
        "batch-pull",
        help="Download Colab generated .wav and .meta.json files from Google Drive outputs/",
    )
    p_bpull.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Local destination directory (default: <staging_dir>/colab_downloads)",
    )
    p_bpull.add_argument("--ids", default=None, help="Optional comma-separated subset of asset IDs to pull")
    p_bpull.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing local files (use when pulling regenerated assets)",
    )
    p_bpull.add_argument("--remote-folder", default="GameAudioForge", help="Top-level Drive folder name")
    p_bpull.add_argument(
        "--drive-dir",
        type=Path,
        default=None,
        help="Optional local Google Drive synced directory",
    )
    p_bpull.add_argument("--json", action="store_true", dest="as_json")

    # dataset-prep (preprocess National Gugak Center WAV/ZIP files into LoRA training dataset)
    p_dprep = sub.add_parser(
        "dataset-prep",
        help="Preprocess National Gugak Center (KOGL-1) WAV/ZIP downloads into a LoRA training dataset",
    )
    p_dprep.add_argument("--src", required=True, type=Path, help="Folder containing downloaded Gugak WAV/ZIP files")
    p_dprep.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Output dataset directory (default: <staging_dir>/datasets/<name>)",
    )
    p_dprep.add_argument("--name", default="joseon_gugak", help="Dataset & LoRA name")
    p_dprep.add_argument("--trigger", default="joseon_gugak", help="Trigger token injected into every caption")
    p_dprep.add_argument("--max-sec", type=float, default=15.0, help="Maximum clip duration in seconds")
    p_dprep.add_argument("--min-sec", type=float, default=0.2, help="Minimum clip duration after silence trim")
    p_dprep.add_argument("--json", action="store_true", dest="as_json")

    # dataset-push (zip & upload prepared LoRA dataset to Google Drive datasets/<name>.zip)
    p_dpush = sub.add_parser(
        "dataset-push",
        help="Zip and upload a prepared LoRA dataset to Google Drive datasets/<name>.zip",
    )
    p_dpush.add_argument("--dir", required=True, type=Path, dest="dataset_dir", help="Prepared dataset directory")
    p_dpush.add_argument("--name", default=None, help="Remote dataset name (defaults to folder name)")
    p_dpush.add_argument("--remote-folder", default="GameAudioForge", help="Top-level Drive folder name")
    p_dpush.add_argument(
        "--drive-dir",
        type=Path,
        default=None,
        help="Optional local Google Drive synced directory",
    )
    p_dpush.add_argument("--json", action="store_true", dest="as_json")

    # status / list
    p_status = sub.add_parser("status", aliases=["list"], help="List staged audio assets and review states")
    p_status.add_argument("--status", choices=["pending", "approved", "rejected"], default=None)
    p_status.add_argument("--json", action="store_true", dest="as_json")

    # approve
    p_approve = sub.add_parser("approve", help="Mark a staged asset as approved for export")
    p_approve.add_argument("--id", required=True)
    p_approve.add_argument("--note", default="")
    p_approve.add_argument("--json", action="store_true", dest="as_json")

    # reject
    p_reject = sub.add_parser("reject", help="Mark a staged asset as rejected with feedback note")
    p_reject.add_argument("--id", required=True)
    p_reject.add_argument("--note", default="")
    p_reject.add_argument("--json", action="store_true", dest="as_json")

    # export
    p_export = sub.add_parser("export", help="Export strictly approved assets to target game directory")
    p_export.add_argument("--target-dir", required=True, type=Path, help="Target game root directory")
    p_export.add_argument("--format", dest="export_format", choices=["jangbaek", "universal"], default=None)
    p_export.add_argument("--ids", default=None, help="Optional comma-separated subset of approved IDs")
    p_export.add_argument("--json", action="store_true", dest="as_json")

    # ui
    p_ui = sub.add_parser("ui", help="Launch PySide6 human review GUI (or run --self-test)")
    p_ui.add_argument("--self-test", action="store_true", help="Run offscreen automated GUI verification")
    p_ui.add_argument("--json", action="store_true", dest="as_json")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    as_json = bool(getattr(args, "as_json", False))

    config = AppConfig.from_env(staging_dir_override=args.staging_dir)
    pipeline = AudioPipeline(config)

    try:
        if args.command == "generate":
            req = AssetRequest(
                id=args.id,
                category=args.category,
                prompt=args.prompt,
                name=args.name,
                duration_sec=args.duration,
                seed=args.seed,
                steps=args.steps,
                cfg_scale=args.cfg_scale,
                provider="mock" if args.dry_run else args.provider,
                variant_of=args.variant_of,
                volume=args.volume,
                bpm=args.bpm,
                loop=args.loop,
                target_lufs=args.target_lufs,
                crossfade_sec=args.crossfade_sec,
            )
            item = pipeline.generate(req, dry_run=args.dry_run)
            _emit({"ok": True, "item": item.model_dump()}, as_json=as_json)
            return 0

        if args.command == "import":
            item = pipeline.import_local(
                args.file,
                asset_id=args.id,
                category=args.category,
                name=args.name,
                source=args.source,
                license_name=args.license_name,
                variant_of=args.variant_of,
                volume=args.volume,
                bpm=args.bpm,
                loop=args.loop,
                target_lufs=args.target_lufs,
                crossfade_sec=args.crossfade_sec,
            )
            _emit({"ok": True, "item": item.model_dump()}, as_json=as_json)
            return 0

        if args.command == "import-batch":
            ids = [s.strip() for s in args.ids.split(",") if s.strip()] if args.ids else None
            summary = pipeline.import_batch(
                args.source_dir,
                overwrite=args.overwrite,
                ids=ids,
            )
            _emit({"ok": True, "batch_import": summary.model_dump()}, as_json=as_json)
            return 0

        if args.command == "batch-push":
            sync = DriveSyncAdapter(
                drive_dir=args.drive_dir,
                remote_folder=args.remote_folder,
            )
            push_summary = sync.push_jobs(args.jobs, remote_name=args.remote_name)
            _emit({"ok": True, "batch_push": push_summary.model_dump()}, as_json=as_json)
            return 0

        if args.command == "batch-pull-log":
            sync = DriveSyncAdapter(
                drive_dir=args.drive_dir,
                remote_folder=args.remote_folder,
            )
            run_log = sync.pull_run_log(out_path=args.out)
            _emit({"ok": True, "run_log": run_log.model_dump()}, as_json=as_json)
            return 0

        if args.command == "batch-pull":
            sync = DriveSyncAdapter(
                drive_dir=args.drive_dir,
                remote_folder=args.remote_folder,
            )
            ids = [s.strip() for s in args.ids.split(",") if s.strip()] if args.ids else None
            out_dir = args.out_dir if args.out_dir is not None else (config.staging_dir / "colab_downloads")
            pull_summary = sync.pull_outputs(out_dir, ids=ids, overwrite=args.overwrite)
            _emit({"ok": True, "batch_pull": pull_summary.model_dump()}, as_json=as_json)
            return 0

        if args.command == "dataset-prep":
            out_dir = args.out if args.out is not None else (config.staging_dir / "datasets" / args.name)
            prep_summary = prepare_gugak_dataset(
                args.src,
                out_dir,
                dataset_name=args.name,
                trigger_word=args.trigger,
                min_duration_sec=args.min_sec,
                max_duration_sec=args.max_sec,
            )
            _emit({"ok": True, "dataset_prep": prep_summary.model_dump()}, as_json=as_json)
            return 0

        if args.command == "dataset-push":
            sync = DriveSyncAdapter(
                drive_dir=args.drive_dir,
                remote_folder=args.remote_folder,
            )
            push_summary = sync.push_dataset(args.dataset_dir, dataset_name=args.name)
            _emit({"ok": True, "dataset_push": push_summary.model_dump()}, as_json=as_json)
            return 0

        if args.command in ("status", "list"):
            items = pipeline.list_staging(status=args.status)
            _emit(
                {
                    "ok": True,
                    "staging_dir": str(pipeline.staging.staging_dir),
                    "count": len(items),
                    "items": [it.model_dump() for it in items],
                },
                as_json=as_json,
            )
            return 0

        if args.command == "approve":
            item = pipeline.review(args.id, "approved", note=args.note)
            _emit({"ok": True, "item": item.model_dump()}, as_json=as_json)
            return 0

        if args.command == "reject":
            item = pipeline.review(args.id, "rejected", note=args.note)
            _emit({"ok": True, "item": item.model_dump()}, as_json=as_json)
            return 0

        if args.command == "export":
            ids = [s.strip() for s in args.ids.split(",") if s.strip()] if args.ids else None
            summary = pipeline.export(
                args.target_dir,
                export_format=args.export_format,
                ids=ids,
            )
            _emit({"ok": True, "export": summary.model_dump()}, as_json=as_json)
            return 0

        if args.command == "ui":
            from game_audio_forge.ui.app import launch_ui

            result = launch_ui(config, self_test=args.self_test)
            if isinstance(result, dict):
                _emit(result, as_json=as_json)
                return 0
            return int(result)

        parser.error(f"Unknown command: {args.command}")
        return 2

    except Exception as exc:
        _emit({"ok": False, "error": str(exc)}, as_json=as_json)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
