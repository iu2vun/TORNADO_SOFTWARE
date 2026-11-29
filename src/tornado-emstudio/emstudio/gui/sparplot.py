"""Grafico dei parametri S in stile HP 9845C: cornice bianca, graticola blu punteggiata,
tracce a colori puri, cursore a croce che segue il mouse con lettura dei valori."""
from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget

from tornado_ui.plot_style import TRACE_COLORS
from tornado_ui.theme import P


class SParPlot(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.f = np.array([])
        self.S = np.zeros((0, 0, 0), complex)
        self.visible: list[tuple[int, int]] = []
        self.mode = "DB"                     # DB | FASE
        self.ymin, self.ymax = -60.0, 0.0
        self.auto = True
        self.cursor_f: float | None = None
        self.title = ""
        self.setMouseTracking(True)
        self.setMinimumSize(320, 240)

    # ---- dati ----
    def set_data(self, f, S, title: str = "") -> None:
        self.f, self.S, self.title = np.asarray(f, float), np.asarray(S, complex), title
        n = self.S.shape[1] if self.S.ndim == 3 else 0
        self.visible = [(0, 0)] + ([(1, 0)] if n > 1 else [])
        self.cursor_f = None
        self._autorange()
        self.update()

    def clear(self) -> None:
        self.set_data([], np.zeros((0, 0, 0), complex))

    def set_visible(self, traces: list[tuple[int, int]]) -> None:
        n = self.S.shape[1] if self.S.ndim == 3 else 0
        self.visible = [(i, j) for i, j in traces if i < n and j < n]
        self._autorange()
        self.update()

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self._autorange()
        self.update()

    def set_range(self, lo: float, hi: float) -> None:
        self.auto, self.ymin, self.ymax = False, lo, hi
        self.update()

    def _trace(self, i: int, j: int) -> np.ndarray:
        s = self.S[:, i, j]
        if self.mode == "DB":
            return 20 * np.log10(np.maximum(np.abs(s), 1e-12))
        return np.degrees(np.angle(s))

    def _autorange(self) -> None:
        if not self.auto and self.mode == "DB":
            return
        if self.mode == "FASE":
            self.ymin, self.ymax = -180.0, 180.0
            return
        vals = [self._trace(i, j) for i, j in self.visible if len(self.f)]
        vals = [v[np.isfinite(v)] for v in vals]
        vals = [v for v in vals if len(v)]
        if not vals:
            self.ymin, self.ymax = -60.0, 0.0
            return
        allv = np.concatenate(vals)
        lo = max(-100.0, math.floor(float(allv.min()) / 10) * 10)
        hi = min(20.0, math.ceil(float(allv.max() + 0.01) / 10) * 10)
        if hi <= lo:
            hi = lo + 10
        self.ymin, self.ymax = lo, max(hi, 0.0) if hi <= 0 else hi

    # ---- geometria del grafico ----
    def _plot_rect(self) -> QRectF:
        return QRectF(70, 34, max(self.width() - 90, 50), max(self.height() - 74, 50))

    def _x(self, f: float, r: QRectF) -> float:
        return r.left() + (f - self.f[0]) / (self.f[-1] - self.f[0]) * r.width()

    def _y(self, v: float, r: QRectF) -> float:
        return r.bottom() - (v - self.ymin) / (self.ymax - self.ymin) * r.height()

    def paintEvent(self, _ev) -> None:
        qp = QPainter(self)
        qp.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        qp.fillRect(self.rect(), QColor(P.canvas))
        font = QFont(self.font())
        font.setPixelSize(17)
        qp.setFont(font)
        r = self._plot_rect()
        if len(self.f) < 2:
            qp.setPen(QColor(P.cyan))
            qp.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "NESSUN RISULTATO  -  RUN, oppure CARICA")
            return
        # graticola: 10 divisioni in frequenza, passi tondi in ampiezza
        span = self.ymax - self.ymin
        step = 60.0 if self.mode == "FASE" else (5.0 if span <= 20 else 10.0 if span <= 60 else 20.0)
        ndiv = max(1, int(round(span / step)))
        grid = QPen(QColor(P.blue), 1, Qt.PenStyle.DotLine)
        grid.setCosmetic(True)
        qp.setPen(grid)
        for k in range(1, 10):
            x = r.left() + r.width() * k / 10
            qp.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
        for k in range(1, ndiv):
            y = r.top() + r.height() * k / ndiv
            qp.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
        qp.setPen(QColor(P.white))
        qp.drawRect(r)
        unit = "DB" if self.mode == "DB" else "GRADI"
        qp.setPen(QColor(P.cyan))
        for k in range(0, ndiv + 1):
            v = self.ymax - span * k / ndiv
            qp.drawText(QRectF(0, r.top() + r.height() * k / ndiv - 9, 64, 18),
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{v:.0f}")
        for k in range(0, 11, 2):
            fx = self.f[0] + (self.f[-1] - self.f[0]) * k / 10
            qp.drawText(QRectF(r.left() + r.width() * k / 10 - 40, r.bottom() + 2, 80, 18),
                        Qt.AlignmentFlag.AlignHCenter, f"{fx / 1e9:.2f}")
        qp.drawText(QRectF(r.left(), r.bottom() + 20, r.width(), 18), Qt.AlignmentFlag.AlignCenter, "FREQUENZA / GHZ")
        qp.setPen(QColor(P.white))
        qp.drawText(8, 22, f"{self.title}   [{unit}]")
        # tracce
        qp.setClipRect(r.adjusted(1, 1, -1, -1))
        for n, (i, j) in enumerate(self.visible):
            col = QColor(TRACE_COLORS[n % len(TRACE_COLORS)])
            pen = QPen(col, 1)
            pen.setCosmetic(True)
            qp.setPen(pen)
            y = self._trace(i, j)
            pts = [QPointF(self._x(fx, r), self._y(v, r)) for fx, v in zip(self.f, y) if np.isfinite(v)]
            qp.drawPolyline(pts)
        qp.setClipping(False)
        # cursore e lettura
        if self.cursor_f is not None:
            k = int(np.argmin(np.abs(self.f - self.cursor_f)))
            x = self._x(self.f[k], r)
            pen = QPen(QColor(P.white), 1)
            pen.setCosmetic(True)
            qp.setPen(pen)
            qp.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
            qp.drawText(QPointF(r.right() - 230, 22), f"F = {self.f[k] / 1e9:8.4f} GHZ")
            for n, (i, j) in enumerate(self.visible):
                v = self._trace(i, j)[k]
                qp.setPen(QColor(TRACE_COLORS[n % len(TRACE_COLORS)]))
                qp.drawLine(QPointF(x - 5, self._y(v, r)), QPointF(x + 5, self._y(v, r)))
                qp.drawText(QPointF(r.left() + 8 + n * 130, r.top() + 18), f"S{i + 1}{j + 1} {v:8.2f}")
        else:
            for n, (i, j) in enumerate(self.visible):
                qp.setPen(QColor(TRACE_COLORS[n % len(TRACE_COLORS)]))
                qp.drawText(QPointF(r.left() + 8 + n * 90, r.top() + 18), f"S{i + 1}{j + 1}")

    def mouseMoveEvent(self, ev) -> None:
        r = self._plot_rect()
        if len(self.f) >= 2 and r.left() <= ev.position().x() <= r.right():
            t = (ev.position().x() - r.left()) / r.width()
            self.cursor_f = float(self.f[0] + t * (self.f[-1] - self.f[0]))
        else:
            self.cursor_f = None
        self.update()

    def leaveEvent(self, _ev) -> None:
        self.cursor_f = None
        self.update()
