"""Lightweight QPainter waveform widget with loop crossfade zone indicator."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget


class WaveformWidget(QWidget):
    """Renders stereo-mixed audio peaks and optional loop-seam overlay."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(140)
        self._mono: np.ndarray = np.zeros(0, dtype=np.float32)
        self._sample_rate: int = 44100
        self._crossfade_sec: float = 0.0
        self._label: str = "No audio loaded"

    def set_audio(
        self,
        samples: np.ndarray,
        sample_rate: int,
        *,
        crossfade_sec: float = 0.0,
        label: str = "",
    ) -> None:
        if samples.ndim == 2:
            self._mono = np.mean(samples, axis=1).astype(np.float32)
        else:
            self._mono = samples.astype(np.float32)
        self._sample_rate = max(1, int(sample_rate))
        self._crossfade_sec = max(0.0, float(crossfade_sec))
        self._label = label
        self.update()

    def clear(self) -> None:
        self._mono = np.zeros(0, dtype=np.float32)
        self._crossfade_sec = 0.0
        self._label = "No audio loaded"
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)

        rect = self.rect()
        w = max(1, rect.width())
        h = max(1, rect.height())
        mid_y = h / 2.0

        # Background
        painter.fillRect(rect, QColor("#141821"))

        # Subtle grid & center line
        painter.setPen(QPen(QColor("#242c3c"), 1))
        painter.drawLine(0, int(mid_y), w, int(mid_y))
        painter.drawRect(0, 0, w - 1, h - 1)

        if self._mono.size == 0:
            painter.setPen(QColor("#8a95a8"))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._label)
            return

        duration = self._mono.size / float(self._sample_rate)

        # Highlight loop crossfade region at the start of the seamless loop
        if self._crossfade_sec > 0.0 and duration > 0.0:
            xfade_px = max(2, int((min(self._crossfade_sec, duration) / duration) * w))
            painter.fillRect(1, 1, xfade_px, h - 2, QColor(245, 158, 11, 40))

        # Downsample peaks per horizontal pixel
        n_samples = self._mono.size
        step = max(1, n_samples // w)
        painter.setPen(QPen(QColor("#38bdf8"), 1))
        scale_y = (h * 0.44)

        for x in range(w):
            start = int((x / float(w)) * n_samples)
            end = min(n_samples, max(start + 1, start + step))
            chunk = self._mono[start:end]
            lo = float(np.min(chunk))
            hi = float(np.max(chunk))
            y1 = int(mid_y - hi * scale_y)
            y2 = int(mid_y - lo * scale_y)
            painter.drawLine(x, y1, x, max(y1 + 1, y2))

        if self._label:
            painter.setPen(QColor("#cbd5e1"))
            painter.drawText(10, 20, self._label)
