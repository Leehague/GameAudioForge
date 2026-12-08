"""In-memory PCM audio player supporting gapless looping and loop-seam audition."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, Signal
from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices

from game_audio_forge.dsp.processor import load_audio


def samples_to_pcm16_bytes(samples: np.ndarray) -> bytes:
    """Convert stereo float32 samples in [-1, 1] to interleaved 16-bit signed PCM."""

    clipped = np.clip(samples, -1.0, 1.0)
    pcm16 = (clipped * 32767.0).astype("<i2")
    return pcm16.tobytes()


def build_seam_preview_samples(
    samples: np.ndarray,
    sample_rate: int,
    *,
    window_sec: float = 2.0,
) -> np.ndarray:
    """Concatenate the last `window_sec` with the first `window_sec` to audition a loop seam."""

    total = samples.shape[0]
    if total == 0:
        return samples
    half = max(1, total // 2)
    win = min(int(round(window_sec * sample_rate)), half)
    return np.concatenate([samples[total - win :], samples[:win]], axis=0)


class LoopAudioPlayer(QObject):
    """Lightweight PCM audio player with safe headless/offscreen degradation."""

    state_changed = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._samples: np.ndarray = np.zeros((0, 2), dtype=np.float32)
        self._sample_rate: int = 44100
        self._loop: bool = False
        self._sink: QAudioSink | None = None
        self._buffer: QBuffer | None = None
        self._byte_array: QByteArray | None = None
        self._playing_seam: bool = False

    @property
    def samples(self) -> np.ndarray:
        return self._samples

    @property
    def sample_rate(self) -> int:
        return self._sample_rate

    @property
    def duration_sec(self) -> float:
        if self._sample_rate <= 0:
            return 0.0
        return self._samples.shape[0] / float(self._sample_rate)

    def load_file(self, path: Path) -> None:
        self.stop()
        self._samples, self._sample_rate = load_audio(path)

    def seam_preview_samples(self, window_sec: float = 2.0) -> np.ndarray:
        return build_seam_preview_samples(self._samples, self._sample_rate, window_sec=window_sec)

    def play(self, *, loop: bool = False) -> bool:
        if self._samples.size == 0:
            return False
        self._loop = loop
        self._playing_seam = False
        return self._start_pcm(self._samples)

    def play_loop_seam(self, window_sec: float = 2.0) -> bool:
        if self._samples.size == 0:
            return False
        self._loop = False
        self._playing_seam = True
        seam = self.seam_preview_samples(window_sec=window_sec)
        return self._start_pcm(seam)

    def stop(self) -> None:
        if self._sink is not None:
            try:
                self._sink.stop()
            except Exception:
                pass
            self._sink.deleteLater()
            self._sink = None
        if self._buffer is not None:
            self._buffer.close()
            self._buffer.deleteLater()
            self._buffer = None
        self._byte_array = None
        self.state_changed.emit("stopped")

    def _start_pcm(self, pcm_samples: np.ndarray) -> bool:
        self.stop()
        device = QMediaDevices.defaultAudioOutput()
        if device.isNull():
            self.state_changed.emit("no-audio-device")
            return False

        audio_format = QAudioFormat()
        audio_format.setSampleRate(self._sample_rate)
        audio_format.setChannelCount(2)
        audio_format.setSampleFormat(QAudioFormat.SampleFormat.Int16)

        raw_bytes = samples_to_pcm16_bytes(pcm_samples)
        self._byte_array = QByteArray(raw_bytes)
        self._buffer = QBuffer(self)
        self._buffer.setData(self._byte_array)
        self._buffer.open(QIODevice.OpenModeFlag.ReadOnly)

        self._sink = QAudioSink(device, audio_format, self)
        self._sink.stateChanged.connect(self._on_sink_state_changed)
        self._sink.start(self._buffer)
        self.state_changed.emit("playing-seam" if self._playing_seam else "playing")
        return True

    def _on_sink_state_changed(self, state) -> None:
        from PySide6.QtMultimedia import QAudio

        if state == QAudio.State.IdleState:
            if self._loop and self._buffer is not None and self._sink is not None:
                self._buffer.seek(0)
                self._sink.start(self._buffer)
            else:
                self.state_changed.emit("stopped")
