"""PySide6 slim review & approval studio window + offscreen --self-test runner."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from game_audio_forge.core.config import AppConfig
from game_audio_forge.core.models import AssetRequest, StagingItem, StagingStatus
from game_audio_forge.core.pipeline import AudioPipeline
from game_audio_forge.ui.audio_player import LoopAudioPlayer
from game_audio_forge.ui.waveform_widget import WaveformWidget


class ReviewMainWindow(QMainWindow):
    """Slim review studio: staging queue + waveform + loop-seam audition + approve/export."""

    def __init__(self, pipeline: AudioPipeline, *, interactive_dialogs: bool = True) -> None:
        super().__init__()
        self.pipeline = pipeline
        self._interactive_dialogs = interactive_dialogs
        self._current_item: StagingItem | None = None
        self.player = LoopAudioPlayer(self)

        self.setWindowTitle("GameAudioForge — Review & Export Studio")
        self.resize(1040, 680)
        self._build_ui()
        self.refresh_queue()

    def _build_ui(self) -> None:
        root = QWidget(self)
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)

        splitter = QSplitter(Qt.Orientation.Horizontal, root)
        outer.addWidget(splitter, stretch=1)

        # Left Panel: Staging Queue
        left_widget = QWidget(splitter)
        left_layout = QVBoxLayout(left_widget)

        filter_row = QHBoxLayout()
        filter_row.addWidget(QLabel("Status:"))
        self.status_filter = QComboBox()
        self.status_filter.addItems(["all", "pending", "approved", "rejected"])
        self.status_filter.currentTextChanged.connect(self.refresh_queue)
        filter_row.addWidget(self.status_filter, stretch=1)

        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.clicked.connect(self.refresh_queue)
        filter_row.addWidget(self.refresh_btn)
        left_layout.addLayout(filter_row)

        self.queue_list = QListWidget()
        self.queue_list.currentItemChanged.connect(self._on_selection_changed)
        left_layout.addWidget(self.queue_list, stretch=1)

        # Right Panel: Inspector, Waveform, Playback, Review
        right_widget = QWidget(splitter)
        right_layout = QVBoxLayout(right_widget)

        meta_group = QGroupBox("Asset Provenance & DSP Metrics")
        meta_form = QFormLayout(meta_group)
        self.lbl_id = QLabel("-")
        self.lbl_category = QLabel("-")
        self.lbl_provider = QLabel("-")
        self.lbl_license = QLabel("-")
        self.lbl_prompt = QLabel("-")
        self.lbl_prompt.setWordWrap(True)
        self.lbl_dsp = QLabel("-")
        self.lbl_dsp.setWordWrap(True)

        meta_form.addRow("ID / Name:", self.lbl_id)
        meta_form.addRow("Category / Loop:", self.lbl_category)
        meta_form.addRow("Provider / Model:", self.lbl_provider)
        meta_form.addRow("License / Seed:", self.lbl_license)
        meta_form.addRow("Prompt:", self.lbl_prompt)
        meta_form.addRow("DSP Metrics:", self.lbl_dsp)
        right_layout.addWidget(meta_group)

        self.waveform = WaveformWidget()
        right_layout.addWidget(self.waveform, stretch=1)

        # Playback controls
        play_row = QHBoxLayout()
        self.play_btn = QPushButton("Play")
        self.play_btn.clicked.connect(self._on_play)
        self.loop_checkbox = QCheckBox("Loop")
        self.seam_btn = QPushButton("Test Loop Seam (Last 2s → First 2s)")
        self.seam_btn.clicked.connect(self._on_play_seam)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.clicked.connect(self.player.stop)
        self.lbl_play_state = QLabel("stopped")

        play_row.addWidget(self.play_btn)
        play_row.addWidget(self.loop_checkbox)
        play_row.addWidget(self.seam_btn)
        play_row.addWidget(self.stop_btn)
        play_row.addWidget(self.lbl_play_state)
        play_row.addStretch(1)
        right_layout.addLayout(play_row)
        self.player.state_changed.connect(self.lbl_play_state.setText)

        # Review actions
        review_row = QHBoxLayout()
        self.note_input = QLineEdit()
        self.note_input.setPlaceholderText("Review note (e.g., loop seam click, regenerate softer)...")
        self.approve_btn = QPushButton("Approve")
        self.approve_btn.clicked.connect(lambda: self.apply_review("approved"))
        self.reject_btn = QPushButton("Reject")
        self.reject_btn.clicked.connect(lambda: self.apply_review("rejected"))
        self.pending_btn = QPushButton("Reset Pending")
        self.pending_btn.clicked.connect(lambda: self.apply_review("pending"))

        review_row.addWidget(self.note_input, stretch=1)
        review_row.addWidget(self.approve_btn)
        review_row.addWidget(self.reject_btn)
        review_row.addWidget(self.pending_btn)
        right_layout.addLayout(review_row)

        splitter.setSizes([320, 720])

        # Bottom Export Bar
        export_group = QGroupBox("Export Approved Assets to Target Game")
        export_row = QHBoxLayout(export_group)
        self.target_dir_input = QLineEdit()
        self.target_dir_input.setPlaceholderText("Select target game directory (writes data/audio.json)...")
        self.browse_btn = QPushButton("Browse...")
        self.browse_btn.clicked.connect(self._on_browse_target)
        self.format_combo = QComboBox()
        self.format_combo.addItems(["jangbaek", "universal"])
        default_idx = self.format_combo.findText(self.pipeline.config.default_export_format)
        if default_idx >= 0:
            self.format_combo.setCurrentIndex(default_idx)
        self.export_btn = QPushButton("Export Approved")
        self.export_btn.clicked.connect(self.export_approved)

        export_row.addWidget(QLabel("Target:"))
        export_row.addWidget(self.target_dir_input, stretch=1)
        export_row.addWidget(self.browse_btn)
        export_row.addWidget(QLabel("Contract:"))
        export_row.addWidget(self.format_combo)
        export_row.addWidget(self.export_btn)
        outer.addWidget(export_group)

        self.statusBar().showMessage(f"Staging dir: {self.pipeline.staging.staging_dir}")

    def refresh_queue(self) -> None:
        selected_id = self._current_item.id if self._current_item else None
        status_text = self.status_filter.currentText()
        status_filter: StagingStatus | None = None if status_text == "all" else status_text  # type: ignore[assignment]
        items = self.pipeline.list_staging(status=status_filter)

        self.queue_list.blockSignals(True)
        self.queue_list.clear()
        restore_row = 0
        for idx, item in enumerate(items):
            badge = item.status.upper()
            label = (
                f"[{badge}] {item.id}  "
                f"({item.category} · {item.dsp_metrics.output_lufs:.1f} LUFS · "
                f"{item.dsp_metrics.output_duration_sec:.2f}s)"
            )
            lw_item = QListWidgetItem(label)
            lw_item.setData(Qt.ItemDataRole.UserRole, item.id)
            self.queue_list.addItem(lw_item)
            if item.id == selected_id:
                restore_row = idx
        self.queue_list.blockSignals(False)

        if items:
            self.queue_list.setCurrentRow(restore_row)
            self._load_item(items[restore_row])
        else:
            self._current_item = None
            self.waveform.clear()
            self.lbl_id.setText("-")

    def _on_selection_changed(self, current: QListWidgetItem | None, _previous) -> None:
        if current is None:
            return
        asset_id = current.data(Qt.ItemDataRole.UserRole)
        if not asset_id:
            return
        item = self.pipeline.staging.get_item(asset_id)
        self._load_item(item)

    def _load_item(self, item: StagingItem) -> None:
        self._current_item = item
        self.lbl_id.setText(f"{item.id} — {item.name} [{item.status.upper()}]")
        self.lbl_category.setText(
            f"{item.category} | format=.{item.output_format} | loop={item.loop}"
        )
        self.lbl_provider.setText(f"{item.provider} ({item.model_id})")
        self.lbl_license.setText(f"{item.license} | seed={item.seed}")
        self.lbl_prompt.setText(item.prompt)
        m = item.dsp_metrics
        self.lbl_dsp.setText(
            f"LUFS: {m.input_lufs:.1f} → {m.output_lufs:.1f} LUFS | "
            f"True Peak: {m.true_peak_dbtp:.2f} dBTP | "
            f"Duration: {m.input_duration_sec:.2f}s → {m.output_duration_sec:.2f}s | "
            f"Trim: -{m.trimmed_leading_sec:.3f}s / -{m.trimmed_trailing_sec:.3f}s | "
            f"Crossfade: {m.crossfade_sec:.2f}s"
        )
        self.note_input.setText(item.review_note)
        self.loop_checkbox.setChecked(item.loop)
        self.seam_btn.setEnabled(item.loop)

        audio_path = self.pipeline.staging.resolve_path(item.processed_file)
        if audio_path.exists():
            self.player.load_file(audio_path)
            self.waveform.set_audio(
                self.player.samples,
                self.player.sample_rate,
                crossfade_sec=m.crossfade_sec,
                label=f"{item.id}.{item.output_format} ({m.output_duration_sec:.2f}s)",
            )
        else:
            self.waveform.clear()

    def _on_play(self) -> None:
        self.player.play(loop=self.loop_checkbox.isChecked())

    def _on_play_seam(self) -> None:
        self.player.play_loop_seam(window_sec=2.0)

    def apply_review(self, status: StagingStatus) -> StagingItem | None:
        if self._current_item is None:
            return None
        updated = self.pipeline.review(
            self._current_item.id,
            status,
            note=self.note_input.text().strip(),
        )
        self.statusBar().showMessage(f"Updated '{updated.id}' → {updated.status.upper()}")
        self.refresh_queue()
        return updated

    def _on_browse_target(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Select Target Game Directory")
        if chosen:
            self.target_dir_input.setText(chosen)

    def export_approved(self):
        target_text = self.target_dir_input.text().strip()
        if not target_text:
            if self._interactive_dialogs:
                QMessageBox.warning(self, "Missing Target", "Select a target game directory first.")
            return None
        summary = self.pipeline.export(
            Path(target_text),
            export_format=self.format_combo.currentText(),
        )
        msg = (
            f"Exported {len(summary.exported_ids)} approved asset(s) to {summary.manifest_path} "
            f"(skipped {len(summary.skipped_unapproved_ids)} unapproved)."
        )
        self.statusBar().showMessage(msg)
        if self._interactive_dialogs:
            QMessageBox.information(self, "Export Complete", msg)
        return summary


def run_ui_self_test() -> dict[str, object]:
    """Run an offscreen PySide6 end-to-end verification of the review & export GUI."""

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication(["game-audio-forge", "--self-test"])

    with tempfile.TemporaryDirectory(prefix="gaf_ui_selftest_") as tmp:
        tmp_path = Path(tmp)
        staging_dir = tmp_path / "audio_staging"
        target_dir = tmp_path / "target_game"

        cfg = AppConfig(
            staging_dir=staging_dir,
            default_export_format="jangbaek",
            modal_endpoint_url=None,
            modal_api_token=None,
            modal_timeout_sec=30.0,
        )
        pipeline = AudioPipeline(cfg)

        # Generate deterministic dry_run BGM + SFX into temporary staging
        pipeline.generate(
            AssetRequest(
                id="bgm_selftest_loop",
                name="셀프테스트 메인 테마",
                category="bgm",
                prompt="peaceful mountain flute loop",
                duration_sec=4.0,
                seed=101,
                bpm=90,
            ),
            dry_run=True,
        )
        pipeline.generate(
            AssetRequest(
                id="sfx_selftest_slash",
                name="셀프테스트 검격",
                category="sfx",
                prompt="sharp sword slash",
                duration_sec=1.0,
                seed=202,
            ),
            dry_run=True,
        )

        window = ReviewMainWindow(pipeline, interactive_dialogs=False)
        window.show()
        app.processEvents()

        assert window.queue_list.count() == 2, f"Expected 2 queued items, got {window.queue_list.count()}"

        # Select BGM, verify waveform paint + seam preview buffer, then approve
        window.queue_list.setCurrentRow(0)
        app.processEvents()
        pixmap = window.waveform.grab()
        assert not pixmap.isNull() and pixmap.width() > 0 and pixmap.height() > 0
        seam_buf = window.player.seam_preview_samples(window_sec=1.0)
        assert seam_buf.shape[0] > 0 and seam_buf.shape[1] == 2

        window.note_input.setText("Loop seam verified")
        approved_item = window.apply_review("approved")
        assert approved_item is not None and approved_item.status == "approved"

        # Keep second item unapproved (rejected) to confirm export guard works
        window.queue_list.setCurrentRow(1)
        app.processEvents()
        window.note_input.setText("Needs crisper transient")
        rejected_item = window.apply_review("rejected")
        assert rejected_item is not None and rejected_item.status == "rejected"

        # Export via GUI action and verify Jangbaek contract output
        window.target_dir_input.setText(str(target_dir))
        window.format_combo.setCurrentText("jangbaek")
        summary = window.export_approved()
        assert summary is not None
        assert summary.exported_ids == ["bgm_selftest_loop"]
        assert summary.skipped_unapproved_ids == ["sfx_selftest_slash"]

        manifest_file = target_dir / "data" / "audio.json"
        assert manifest_file.exists()
        exported_doc = json.loads(manifest_file.read_text(encoding="utf-8"))
        assert exported_doc["schema_version"] == "jangbaek_audio_v1"
        assert len(exported_doc["bgm"]) == 1
        assert exported_doc["bgm"][0]["id"] == "bgm_selftest_loop"
        assert (target_dir / exported_doc["bgm"][0]["path"]).exists()

        window.player.stop()
        window.close()
        app.processEvents()

        return {
            "ok": True,
            "self_test": "passed",
            "queued_items": 2,
            "waveform_size": [pixmap.width(), pixmap.height()],
            "exported_ids": summary.exported_ids,
            "skipped_unapproved_ids": summary.skipped_unapproved_ids,
            "schema_version": exported_doc["schema_version"],
        }


def launch_ui(config: AppConfig, *, self_test: bool = False) -> int | dict[str, object]:
    """Launch the interactive PySide6 window or execute offscreen --self-test."""

    if self_test:
        return run_ui_self_test()

    app = QApplication.instance() or QApplication(["game-audio-forge"])
    pipeline = AudioPipeline(config)
    window = ReviewMainWindow(pipeline, interactive_dialogs=True)
    window.show()
    return int(app.exec())
