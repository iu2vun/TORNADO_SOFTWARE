"""Vista dei monitor di campo in stile HP 9845C: mappa 2D con soli gli 8 colori puri.

MAG: modulo in dB sotto il massimo, a bande. ANIM: campo istantaneo con segno Re(F e^{j phi}),
fase animata (positivo rosso/giallo, negativo ciano/blu, vicino a zero nero).
"""
from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QRectF, QTimer, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen
from PySide6.QtWidgets import QWidget

from emstudio import fields as fl
from tornado_ui.theme import P

# (soglia dB sotto il massimo, colore) per MAG; sotto l'ultima soglia: nero
_MAG_BANDS = [(3, "red"), (6, "yellow"), (12, "green"), (20, "cyan"), (30, "blue")]


def _rgb(c: str) -> int:
    q = QColor(c)
    return 0xFF000000 | (q.red() << 16) | (q.green() << 8) | q.blue()


def mag_levels(A: np.ndarray) -> np.ndarray:
    """Indice di banda 0..len(bands) per ogni cella (len = nero)."""
    m = float(A.max()) or 1.0
    db = -20 * np.log10(np.maximum(A / m, 1e-9))
    idx = np.full(A.shape, len(_MAG_BANDS), int)
    for k in range(len(_MAG_BANDS) - 1, -1, -1):
        idx[db < _MAG_BANDS[k][0]] = k
    return idx


def signed_levels(S: np.ndarray, ref: float) -> np.ndarray:
    """Codice colore -2..2 da campo con segno normalizzato a `ref`."""
    r = S / (ref or 1.0)
    lv = np.zeros(S.shape, int)
    for t, v in ((0.3, 1), (0.65, 2)):
        lv[r > t] = v
        lv[r < -t] = -v
    return lv


class FieldView(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.dump: fl.Dump | None = None
        self.mode = "MAG"            # MAG | ANIM
        self.comp = -1
        self.axis: int | None = None  # asse di taglio per i volumi
        self.index = 0
        self.phase = 0.0
        self.title = ""
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self.setMinimumSize(320, 240)

    def set_dump(self, d: fl.Dump | None, title: str = "") -> None:
        self.dump, self.title = d, title
        self.axis, self.index = None, 0
        if d is not None and d.plane_axis() is None:
            self.axis = 2
            self.index = len(d.z) // 2
        self.update()

    def set_mode(self, m: str) -> None:
        self.mode = m
        if m == "ANIM":
            self._timer.start(70)
        else:
            self._timer.stop()
        self.update()

    def stop_anim(self) -> None:
        self._timer.stop()

    def _tick(self) -> None:
        self.phase = (self.phase + math.pi / 12) % (2 * math.pi)
        self.update()

    def _grid(self):
        d = self.dump
        assert d is not None
        u, v, F2, ax, rest = fl.slice2d(d, self.axis, self.index)
        return u, v, F2, ax, rest

    def summary(self) -> str:
        d = self.dump
        if d is None:
            return "NESSUN MONITOR DI CAMPO"
        _u, _v, F2, ax, _r = self._grid()
        A = fl.magnitude(F2)
        pk = float(A.max())
        s = f"{self.title}  {d.kind}  F {d.freq / 1e9:.4f} GHZ  PICCO {pk:.4g}  TAGLIO {'XYZ'[ax]}={d.axes[ax][min(self.index, len(d.axes[ax]) - 1) if d.plane_axis() is None else 0]:.4g}"
        return s + f"  {self.mode}"

    def pixel_levels(self):
        """(indici colore, tavolozza) per le celle del taglio, forma (nv, nu) con v verso l'alto."""
        _u, _v, F2, _ax, _r = self._grid()
        if self.mode == "ANIM":
            ref = float(np.abs(F2).max())
            S = fl.scalar(F2, self.phase, self.comp)
            lv = signed_levels(S, ref) + 2                    # 0..4
            pal = [P.blue, P.cyan, P.black, P.yellow, P.red]
        else:
            lv = mag_levels(fl.magnitude(F2))
            pal = [getattr(P, c) for _, c in _MAG_BANDS] + [P.black]
        return np.flipud(lv.T), pal

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, False)
        p.fillRect(self.rect(), QColor(P.black))
        p.setFont(QFont("VT323", 14))
        p.setPen(QColor(P.yellow))
        if self.dump is None:
            p.drawText(12, 24, "NESSUN MONITOR DI CAMPO  (MONITOR ..., RUN)")
            return
        p.drawText(12, 22, self.summary())
        lv, pal = self.pixel_levels()
        nv, nu = lv.shape
        rgb = np.array([_rgb(c) for c in pal], dtype=np.uint32)
        img = np.ascontiguousarray(rgb[lv])
        qi = QImage(img.data, nu, nv, nu * 4, QImage.Format_RGB32)
        area = QRectF(12, 34, self.width() - 24 - 70, self.height() - 46)
        sc = min(area.width() / nu, area.height() / nv)
        # rapporto fisico degli assi
        u, v, _F, _ax, _r = self._grid()
        du = float(u[-1] - u[0]) if len(u) > 1 else 1.0
        dv = float(v[-1] - v[0]) if len(v) > 1 else 1.0
        if du > 0 and dv > 0:
            k = min(area.width() / du, area.height() / dv)
            w, h = du * k, dv * k
        else:
            w, h = nu * sc, nv * sc
        r = QRectF(area.left(), area.top(), w, h)
        p.drawImage(r, qi.copy())                       # senza smoothing: celle nette
        p.setPen(QPen(QColor(P.white), 1))
        p.drawRect(r)
        # legenda a bande
        x0 = self.width() - 64
        if self.mode == "ANIM":
            leg = [(P.red, "++"), (P.yellow, "+"), (P.black, "0"), (P.cyan, "-"), (P.blue, "--")]
        else:
            leg = [(P.red, "<3"), (P.yellow, "<6"), (P.green, "<12"), (P.cyan, "<20"), (P.blue, "<30"), (P.black, ">30")]
        for i, (c, t) in enumerate(leg):
            y = 40 + i * 22
            p.fillRect(int(x0), y, 16, 16, QColor(c))
            p.setPen(QColor(P.white))
            p.drawRect(int(x0), y, 16, 16)
            p.drawText(int(x0) + 22, y + 13, t)
        p.setPen(QColor(P.cyan))
        p.drawText(int(x0), 40 + len(leg) * 22 + 14, "DB" if self.mode == "MAG" else "FASE")
