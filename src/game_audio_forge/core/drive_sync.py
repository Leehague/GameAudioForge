"""Google Drive sync adapter supporting both `gdrive` CLI and local synced Drive folders."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Callable

from game_audio_forge.core.batch import (
    BatchJobManifest,
    BatchPullSummary,
    BatchPushSummary,
    ColabRunLog,
    DatasetPushSummary,
)
from game_audio_forge.core.dataset_prep import pack_dataset_zip

CommandRunner = Callable[[list[str]], subprocess.CompletedProcess[str]]

_FOLDER_MIME = "application/vnd.google-apps.folder"


def _default_runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def validate_batch_jobs_file(jobs_path: Path) -> BatchJobManifest:
    """Load and validate a batch job manifest against `gaf_batch_v1` before uploading."""

    path = Path(jobs_path)
    if not path.exists():
        raise FileNotFoundError(f"Batch jobs file not found: {path}")
    raw = json.loads(path.read_text(encoding="utf-8"))
    manifest = BatchJobManifest.model_validate(raw)
    if not manifest.jobs:
        raise ValueError(f"Batch jobs manifest has no jobs: {path}")
    return manifest


class DriveSyncAdapter:
    """Uploads Colab job manifests and pulls `_run_log.json` via local Drive dir or `gdrive` CLI."""

    def __init__(
        self,
        *,
        drive_dir: Path | None = None,
        remote_folder: str = "GameAudioForge",
        runner: CommandRunner | None = None,
        max_retries: int = 4,
    ) -> None:
        self.drive_dir = Path(drive_dir) if drive_dir is not None else None
        self.remote_folder = remote_folder
        self._runner = runner or _default_runner
        self._max_retries = max(1, int(max_retries))

    def push_jobs(
        self,
        jobs_path: Path,
        *,
        remote_name: str = "colab_jobs.json",
    ) -> BatchPushSummary:
        """Validate `jobs_path` and upload/update it as `<Drive>/GameAudioForge/jobs/<remote_name>`."""

        src = Path(jobs_path)
        manifest = validate_batch_jobs_file(src)
        job_ids = [job.id for job in manifest.jobs]

        if self.drive_dir is not None:
            jobs_dir = self.drive_dir / "jobs"
            jobs_dir.mkdir(parents=True, exist_ok=True)
            dst = jobs_dir / remote_name
            existed = dst.exists()
            tmp = dst.with_suffix(".json.tmp")
            shutil.copy2(src, tmp)
            tmp.replace(dst)
            return BatchPushSummary(
                backend="local_drive_dir",
                action="updated" if existed else "created",
                local_jobs_path=str(src),
                remote_target=str(dst),
                remote_file_id=None,
                job_count=len(job_ids),
                job_ids=job_ids,
            )

        root_id = self._find_folder_id(self.remote_folder)
        jobs_folder_id = self._find_child_id(root_id, "jobs", folder_only=True)
        if jobs_folder_id is None:
            self._run_gdrive(["gdrive", "mutate", "mkdir", "jobs", "--parent", root_id])
            jobs_folder_id = self._find_child_id(root_id, "jobs", folder_only=True)
            if jobs_folder_id is None:
                raise RuntimeError("Created 'jobs' folder on Drive but could not resolve its ID.")

        existing_id = self._find_child_id(jobs_folder_id, remote_name, folder_only=False)
        if existing_id is not None:
            self._run_gdrive(["gdrive", "mutate", "update", existing_id, str(src)])
            return BatchPushSummary(
                backend="gdrive_cli",
                action="updated",
                local_jobs_path=str(src),
                remote_target=f"gdrive://{self.remote_folder}/jobs/{remote_name}",
                remote_file_id=existing_id,
                job_count=len(job_ids),
                job_ids=job_ids,
            )

        # Ensure uploaded file receives the exact remote_name (e.g. colab_jobs.json)
        with tempfile.TemporaryDirectory(prefix="gaf_push_") as tmp_dir:
            staged_upload = Path(tmp_dir) / remote_name
            shutil.copy2(src, staged_upload)
            self._run_gdrive(
                ["gdrive", "mutate", "upload", str(staged_upload), "--parent", jobs_folder_id]
            )
        new_id = self._find_child_id(jobs_folder_id, remote_name, folder_only=False)
        return BatchPushSummary(
            backend="gdrive_cli",
            action="created",
            local_jobs_path=str(src),
            remote_target=f"gdrive://{self.remote_folder}/jobs/{remote_name}",
            remote_file_id=new_id,
            job_count=len(job_ids),
            job_ids=job_ids,
        )

    def pull_run_log(
        self,
        *,
        out_path: Path | None = None,
        log_filename: str = "_run_log.json",
    ) -> ColabRunLog:
        """Download and validate `outputs/_run_log.json` written by Colab."""

        if self.drive_dir is not None:
            log_path = self.drive_dir / "outputs" / log_filename
            if not log_path.exists():
                raise FileNotFoundError(f"Colab run log not found: {log_path}")
            raw_text = log_path.read_text(encoding="utf-8")
            log = ColabRunLog.model_validate(json.loads(raw_text))
            if out_path is not None:
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(log.model_dump_json(indent=2) + "\n", encoding="utf-8")
            return log

        root_id = self._find_folder_id(self.remote_folder)
        outputs_id = self._find_child_id(root_id, "outputs", folder_only=True)
        if outputs_id is None:
            raise FileNotFoundError(
                f"Folder '{self.remote_folder}/outputs' not found on Google Drive."
            )
        log_file_id = self._find_child_id(outputs_id, log_filename, folder_only=False)
        if log_file_id is None:
            raise FileNotFoundError(
                f"'{self.remote_folder}/outputs/{log_filename}' not found on Google Drive. "
                "Run colab_batch.ipynb first."
            )

        with tempfile.TemporaryDirectory(prefix="gaf_log_") as tmp_dir:
            target_file = out_path if out_path is not None else (Path(tmp_dir) / log_filename)
            target_file.parent.mkdir(parents=True, exist_ok=True)
            self._run_gdrive(["gdrive", "readonly", "download", log_file_id, "--out", str(target_file)])
            raw_text = target_file.read_text(encoding="utf-8")
            return ColabRunLog.model_validate(json.loads(raw_text))

    def pull_outputs(
        self,
        out_dir: Path,
        *,
        ids: list[str] | None = None,
        overwrite: bool = False,
    ) -> BatchPullSummary:
        """Download Colab `.wav` and `.meta.json` outputs into `out_dir`."""

        dst_root = Path(out_dir)
        dst_root.mkdir(parents=True, exist_ok=True)
        allowed_names: set[str] | None = None
        if ids:
            allowed_names = set()
            for asset_id in ids:
                allowed_names.add(f"{asset_id}.wav")
                allowed_names.add(f"{asset_id}.meta.json")

        def _is_target(filename: str) -> bool:
            if not (filename.endswith(".wav") or filename.endswith(".meta.json")):
                return False
            if allowed_names is not None:
                return filename in allowed_names
            return True

        if self.drive_dir is not None:
            src_outputs = self.drive_dir / "outputs"
            if not src_outputs.exists():
                raise FileNotFoundError(f"Drive outputs directory not found: {src_outputs}")
            summary = BatchPullSummary(
                backend="local_drive_dir",
                source=str(src_outputs),
                out_dir=str(dst_root),
            )
            for src_file in sorted(src_outputs.iterdir()):
                if not src_file.is_file() or not _is_target(src_file.name):
                    continue
                dst_file = dst_root / src_file.name
                if not overwrite and dst_file.exists() and dst_file.stat().st_size > 0:
                    summary.skipped_existing_files.append(src_file.name)
                    continue
                tmp_file = dst_root / f".{src_file.name}.tmp"
                shutil.copy2(src_file, tmp_file)
                tmp_file.replace(dst_file)
                summary.downloaded_files.append(src_file.name)
            return summary

        root_id = self._find_folder_id(self.remote_folder)
        outputs_id = self._find_child_id(root_id, "outputs", folder_only=True)
        if outputs_id is None:
            raise FileNotFoundError(
                f"Folder '{self.remote_folder}/outputs' not found on Google Drive."
            )

        out_json = self._run_gdrive(["gdrive", "readonly", "ls", outputs_id, "--max", "500", "--json"])
        entries = json.loads(out_json)
        targets = [
            e for e in entries
            if e.get("mimeType") != _FOLDER_MIME and _is_target(str(e.get("name", "")))
        ]
        targets.sort(key=lambda e: str(e.get("name", "")))

        summary = BatchPullSummary(
            backend="gdrive_cli",
            source=f"gdrive://{self.remote_folder}/outputs",
            out_dir=str(dst_root),
        )
        for entry in targets:
            name = str(entry["name"])
            file_id = str(entry["id"])
            dst_file = dst_root / name
            if not overwrite and dst_file.exists() and dst_file.stat().st_size > 0:
                summary.skipped_existing_files.append(name)
                continue
            tmp_file = dst_root / f".{name}.tmp"
            try:
                self._run_gdrive(["gdrive", "readonly", "download", file_id, "--out", str(tmp_file)])
                if not tmp_file.exists() or tmp_file.stat().st_size == 0:
                    raise RuntimeError("Downloaded empty file")
                tmp_file.replace(dst_file)
                summary.downloaded_files.append(name)
            except Exception as exc:
                if tmp_file.exists():
                    tmp_file.unlink(missing_ok=True)
                summary.failed.append({"file": name, "id": file_id, "error": str(exc)})
        return summary

    def push_dataset(
        self,
        dataset_dir: Path,
        *,
        dataset_name: str | None = None,
    ) -> DatasetPushSummary:
        """Zip a prepared LoRA dataset folder and upload/update it to Drive `datasets/<name>.zip`."""

        src_dir = Path(dataset_dir)
        resolved_name = (dataset_name or src_dir.name).strip()
        remote_zip_name = f"{resolved_name}.zip"

        with tempfile.TemporaryDirectory(prefix="gaf_ds_zip_") as tmp_dir:
            zip_path = pack_dataset_zip(src_dir, Path(tmp_dir) / remote_zip_name)
            zip_size = zip_path.stat().st_size

            if self.drive_dir is not None:
                ds_dir = self.drive_dir / "datasets"
                ds_dir.mkdir(parents=True, exist_ok=True)
                dst = ds_dir / remote_zip_name
                existed = dst.exists()
                tmp_dst = dst.with_suffix(".zip.tmp")
                shutil.copy2(zip_path, tmp_dst)
                tmp_dst.replace(dst)
                return DatasetPushSummary(
                    backend="local_drive_dir",
                    action="updated" if existed else "created",
                    dataset_name=resolved_name,
                    local_dataset_dir=str(src_dir),
                    remote_target=str(dst),
                    remote_file_id=None,
                    zip_size_bytes=zip_size,
                )

            root_id = self._find_folder_id(self.remote_folder)
            datasets_folder_id = self._find_child_id(root_id, "datasets", folder_only=True)
            if datasets_folder_id is None:
                self._run_gdrive(["gdrive", "mutate", "mkdir", "datasets", "--parent", root_id])
                datasets_folder_id = self._find_child_id(root_id, "datasets", folder_only=True)
                if datasets_folder_id is None:
                    raise RuntimeError("Created 'datasets' folder on Drive but could not resolve its ID.")

            existing_id = self._find_child_id(datasets_folder_id, remote_zip_name, folder_only=False)
            if existing_id is not None:
                self._run_gdrive(["gdrive", "mutate", "update", existing_id, str(zip_path)])
                return DatasetPushSummary(
                    backend="gdrive_cli",
                    action="updated",
                    dataset_name=resolved_name,
                    local_dataset_dir=str(src_dir),
                    remote_target=f"gdrive://{self.remote_folder}/datasets/{remote_zip_name}",
                    remote_file_id=existing_id,
                    zip_size_bytes=zip_size,
                )

            self._run_gdrive(
                ["gdrive", "mutate", "upload", str(zip_path), "--parent", datasets_folder_id]
            )
            new_id = self._find_child_id(datasets_folder_id, remote_zip_name, folder_only=False)
            return DatasetPushSummary(
                backend="gdrive_cli",
                action="created",
                dataset_name=resolved_name,
                local_dataset_dir=str(src_dir),
                remote_target=f"gdrive://{self.remote_folder}/datasets/{remote_zip_name}",
                remote_file_id=new_id,
                zip_size_bytes=zip_size,
            )

    def _run_gdrive(self, cmd: list[str]) -> str:
        last_err = ""
        for attempt in range(1, self._max_retries + 1):
            proc = self._runner(cmd)
            if proc.returncode == 0:
                return proc.stdout
            combined = f"{proc.stdout}\n{proc.stderr}".strip()
            last_err = combined
            if "RATE_LIMIT_EXCEEDED" in combined or "rateLimitExceeded" in combined:
                if attempt < self._max_retries:
                    continue
            break
        raise RuntimeError(f"gdrive command failed ({' '.join(cmd)}): {last_err}")

    def _find_folder_id(self, folder_name: str) -> str:
        out = self._run_gdrive(
            ["gdrive", "readonly", "search", "--name-contains", folder_name, "--json"]
        )
        entries = json.loads(out)
        for entry in entries:
            if entry.get("name") == folder_name and entry.get("mimeType") == _FOLDER_MIME:
                return str(entry["id"])
        raise FileNotFoundError(
            f"Google Drive folder '{folder_name}' not found. "
            "Create it in MyDrive or run colab_batch.ipynb setup cell once."
        )

    def _find_child_id(
        self,
        parent_id: str,
        name: str,
        *,
        folder_only: bool,
    ) -> str | None:
        out = self._run_gdrive(["gdrive", "readonly", "ls", parent_id, "--max", "500", "--json"])
        entries = json.loads(out)
        for entry in entries:
            if entry.get("name") != name:
                continue
            if folder_only and entry.get("mimeType") != _FOLDER_MIME:
                continue
            if not folder_only and entry.get("mimeType") == _FOLDER_MIME:
                continue
            return str(entry["id"])
        return None
