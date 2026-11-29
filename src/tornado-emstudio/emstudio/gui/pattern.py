"""Diagramma di irradiazione in stile HP 9845C: vista 3D a fili (colore per livello) e tagli polari.

Dati: file farfield.npz del run (f, theta, phi, E, Dmax, Prad, P_in). La direttivita' in dBi si
ricava da |E| normalizzato e Dmax; il raggio del 3D e' lineare sulla dinamica DR (dB).
"""
from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget

from tornado_ui.theme import P

DR = 30.0   # dinamica mostrata (dB sotto il massimo)


class PatternView(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.data: dict | None = None
        self.fi = 0
        self.mode = "3D"                   # 3D | POLARE
        self.az, self.el, self.zoom = -35.0, 25.0, 1.0
        self.cut_phi = 0.0
        self._drag: QPointF | None = None
        self.setMinimumSize(320, 240)

    # ---- dati ----
    def set_data(self, d: dict | None) -> None:
        self.data, self.fi = d, 0
        self.update()

    def set_freq_index(self, i: int) -> None:
        if self.data is not None:
            self.fi = max(0, min(i, len(self.data["f"]) - 1))
            self.update()

    def set_mode(self, m: str) -> None:
        self.mode = m
        self.update()

    def dbi(self) -> np.ndarray:
        """Direttivita' in dBi, forma (ntheta, nphi)."""
        d = self.data
        assert d is not None
        E = np.abs(d["E"][self.fi])
        emax = float(E.max()) or 1.0
        return 20 * np.log10(np.maximum(E / emax, 1e-6)) + 10 * math.log10(float(d["Dmax"][self.fi]))

    def summary(self) -> str:
        d = self.data
        if d is None:
            return "NESSUN CAMPO LONTANO"
        i = self.fi
        dm = float(d["Dmax"][i])
        out = f"F {d['f'][i] / 1e9:.4f} GHZ   DMAX {10 * math.log10(dm):.2f} DBI"
        pin = float(d["P_in"][i]) if len(d["P_in"]) > i else 0.0
        if pin > 0:
            eff = float(d["Prad"][i]) / pin
            out += f"   EFFICIENZA {eff * 100:.0f}%   GUADAGNO {10 * math.log10(max(eff * dm, 1e-9)):.2f} DBI"
        E = np.abs(d["E"][i])
        k = np.unravel_index(int(np.argmax(E)), E.shape)
        out += f"   MAX A TH {d['theta'][k[0]]:.0f} PH {d['phi'][k[1]]:.0f}"
        return out

    # ---- colore per livello (solo gli 8 colori puri) ----
    @staticmethod
    def level_color(db_below_max: float) -> str:
        if db_below_max < 3:
            return P.red
        if db_below_max < 10:
            return P.yellow
        if db_below_max < 20:
            return P.green
        return P.cyan

    def paintEvent(self, _ev) -> None:
        qp = QPainter(self)
        qp.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        qp.fillRect(self.rect(), QColor(P.canvas))
        f = QFont(self.font())
        f.setPixelSize(17)
        qp.setFont(f)
        if self.data is None:
            qp.setPen(QColor(P.cyan))
            qp.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "NESSUN CAMPO LONTANO  -  FARFIELD f_GHz, poi RUN")
            return
        qp.setPen(QColor(P.white))
        qp.drawText(8, 20, self.summary())
        if self.mode == "3D":
            self._paint3d(qp)
        else:
            self._paint_polar(qp)

    # ---- 3D ----
    def _paint3d(self, qp: QPainter) -> None:
        d = self.data
        assert d is not None
        db = self.dbi()
        top = float(db.max())
        rad = np.clip((db - (top - DR)) / DR, 0.0, 1.0)
        th, ph = np.radians(d["theta"]), np.radians(d["phi"])
        a, e = math.radians(self.az), math.radians(self.el)
        ca, sa, ce, se = math.cos(a), math.sin(a), math.cos(e), math.sin(e)
        s = 0.52 * min(self.width(), self.height()) * self.zoom
        ox, oy = self.width() / 2, self.height() / 2 + 8

        def pt(t: int, p: int) -> QPointF:
            r = rad[t, p]
            x, y, z = r * math.sin(th[t]) * math.cos(ph[p]), r * math.sin(th[t]) * math.sin(ph[p]), r * math.cos(th[t])
            x1, y1 = ca * x - sa * y, sa * x + ca * y
            z2 = se * y1 + ce * z
            return QPointF(ox + x1 * s, oy - z2 * s)

        nt, npp = len(th), len(ph)
        dth = float(d["theta"][1] - d["theta"][0]) if nt > 1 else 5.0
        dph = float(d["phi"][1] - d["phi"][0]) if npp > 1 else 5.0
        kt = max(1, int(round(15 / dth)))      # un anello ogni ~15 gradi
        kp = max(1, int(round(15 / dph)))      # un meridiano ogni ~15 gradi

        def seg(p0: QPointF, p1: QPointF, level: float) -> None:
            pen = QPen(QColor(self.level_color(top - level)), 1)
            pen.setCosmetic(True)
            qp.setPen(pen)
            qp.drawLine(p0, p1)

        for p in range(0, npp, kp):                      # meridiani (phi costante)
            for t in range(nt - 1):
                seg(pt(t, p), pt(t + 1, p), float(db[t, p]))
        for t in range(0, nt, kt):                       # anelli (theta costante)
            for p in range(npp - 1):
                seg(pt(t, p), pt(t, p + 1), float(db[t, p]))
        # triedro e scala colori
        o = QPointF(36, self.height() - 36)
        for ax, v in zip("XYZ", ((1, 0, 0), (0, 1, 0), (0, 0, 1))):
            x1, y1 = ca * v[0] - sa * v[1], sa * v[0] + ca * v[1]
            q = QPointF(x1, -(se * y1 + ce * v[2]))
            qp.setPen(QColor(P.white))
            qp.drawLine(o, o + q * 24)
            qp.drawText(o + q * 30 + QPointF(-4, 4), ax)
        y = self.height() - 8
        for txt, col in ((f"< -20 DB", P.cyan), ("-20..-10", P.green), ("-10..-3", P.yellow), ("0..-3 DB", P.red)):
            qp.setPen(QColor(col))
            qp.drawText(self.width() - 110, y, txt)
            y -= 16

    # ---- polare ----
    def _paint_polar(self, qp: QPainter) -> None:
        d = self.data
        assert d is not None
        db = self.dbi()
        top = float(db.max())
        cx, cy = self.width() / 2, self.height() / 2 + 8
        R = 0.42 * min(self.width(), self.height()) * self.zoom
        grid = QPen(QColor(P.blue), 1, Qt.PenStyle.DotLine)
        grid.setCosmetic(True)
        qp.setPen(grid)
        for k in range(1, 4):                            # cerchi a -10, -20, -30 dB
            r = R * k / 3
            qp.drawEllipse(QPointF(cx, cy), r, r)
        for ang in range(0, 180, 30):                    # raggi ogni 30 gradi
            t = math.radians(ang)
            qp.drawLine(QPointF(cx - R * math.sin(t), cy + R * math.cos(t)),
                        QPointF(cx + R * math.sin(t), cy - R * math.cos(t)))
        qp.setPen(QColor(P.white))
        qp.drawEllipse(QPointF(cx, cy), R, R)
        qp.setPen(QColor(P.cyan))
        for k in range(0, 4):
            qp.drawText(QPointF(cx + 4, cy - R * k / 3 - 2), f"{top - DR * k / 3:.0f}")
        # tagli: phi e phi+180 formano il piano completo, 0 gradi in alto
        phis = d["phi"]
        for n, (p0, col) in enumerate(((self.cut_phi, P.yellow), (self.cut_phi + 90.0, P.green))):
            ip = int(np.argmin(np.abs(phis - (p0 % 360))))
            ip2 = int(np.argmin(np.abs(phis - ((p0 + 180) % 360))))
            ths = np.concatenate([-d["theta"][::-1][:-1], d["theta"]])
            vals = np.concatenate([db[::-1, ip2][:-1], db[:, ip]])
            r = np.clip((vals - (top - DR)) / DR, 0, 1) * R
            pts = [QPointF(cx + rr * math.sin(math.radians(t)), cy - rr * math.cos(math.radians(t)))
                   for rr, t in zip(r, ths)]
            pen = QPen(QColor(col), 1)
            pen.setCosmetic(True)
            qp.setPen(pen)
            qp.drawPolyline(pts)
            qp.setPen(QColor(col))
            qp.drawText(QPointF(8 + n * 120, 40), f"PHI {p0 % 360:.0f}/{(p0 + 180) % 360:.0f}")

    # ---- mouse ----
    def mousePressEvent(self, ev) -> None:
        self._drag = ev.position()

    def mouseMoveEvent(self, ev) -> None:
        if self._drag is not None and self.mode == "3D":
            dlt = ev.position() - self._drag
            self._drag = ev.position()
            self.az += dlt.x() * 0.5
            self.el = max(-89.0, min(89.0, self.el + dlt.y() * 0.5))
            self.update()

    def mouseReleaseEvent(self, _ev) -> None:
        self._drag = None

    def wheelEvent(self, ev) -> None:
        self.zoom = max(0.3, min(5.0, self.zoom * (1.12 if ev.angleDelta().y() > 0 else 1 / 1.12)))
        self.update()
