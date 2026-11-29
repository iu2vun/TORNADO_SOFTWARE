"""Visualizzatore wireframe della geometria in stile HP 9845C (8 colori puri, niente antialias).

Camera con azimut/elevazione e prospettiva; trascinamento = ruota, rotella = zoom,
doppio clic = ripristina. Mesh opzionale sui tre piani di fondo del dominio.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from emstudio.mesh import domain
from emstudio.model import AXIS_INDEX, Port, Primitive, Project
from tornado_ui.theme import P

AZ0, EL0 = -35.0, 28.0


class GeometryView(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.project: Project | None = None
        self.mesh: dict[str, list[float]] | None = None
        self.show_mesh = False
        self.selected = 0            # primitiva evidenziata (1-based), 0 = nessuna
        self.az, self.el, self.zoom = AZ0, EL0, 1.0
        self._drag: QPointF | None = None
        self.setMinimumSize(320, 240)
        self.setMouseTracking(False)

    # ---- dati ----
    def set_project(self, p: Project | None, mesh: dict[str, list[float]] | None = None) -> None:
        self.project, self.mesh = p, mesh
        self.update()

    def reset_view(self) -> None:
        self.az, self.el, self.zoom = AZ0, EL0, 1.0
        self.update()

    # ---- camera ----
    def _camera(self, lo, hi):
        cx = [(a + b) / 2 for a, b in zip(lo, hi)]
        diag = max(math.dist(lo, hi), 1e-9)
        a, e = math.radians(self.az), math.radians(self.el)
        ca, sa, ce, se = math.cos(a), math.sin(a), math.cos(e), math.sin(e)
        dist = 2.6 * diag

        def raw(pt):
            x, y, z = (pt[i] - cx[i] for i in range(3))
            x1, y1 = ca * x - sa * y, sa * x + ca * y          # azimut attorno a z
            y2, z2 = ce * y1 - se * z, se * y1 + ce * z        # elevazione attorno a x
            k = dist / (dist + y2)                             # prospettiva (y2 = profondita')
            return x1 * k, -z2 * k, y2

        pts = [raw((x, y, z)) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
        w = max(abs(q[0]) for q in pts) or 1.0
        h = max(abs(q[1]) for q in pts) or 1.0
        s = 0.80 * min(self.width() / 2 / w, self.height() / 2 / h) * self.zoom
        ox, oy = self.width() / 2, self.height() / 2

        def proj(pt):
            x, y, d = raw(pt)
            return QPointF(ox + x * s, oy + y * s), d
        return proj

    # ---- disegno ----
    def paintEvent(self, _ev) -> None:
        qp = QPainter(self)
        qp.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        qp.fillRect(self.rect(), QColor(P.canvas))
        f = QFont(self.font())
        f.setPixelSize(17)
        qp.setFont(f)
        p = self.project
        if p is None or not (p.primitives or p.ports):
            qp.setPen(QColor(P.cyan))
            qp.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "NESSUN PROGETTO  -  NUOVO LINEA | NUOVO STUB | APRI")
            return
        lo, hi = domain(p)
        glo, ghi = p.bbox()
        # inquadratura: la geometria; con la mesh visibile, tutto il dominio
        proj = self._camera(lo, hi) if self.show_mesh else self._camera(glo, ghi)

        def line(a, b, color, style=Qt.PenStyle.SolidLine):
            pen = QPen(QColor(color), 1, style)
            pen.setCosmetic(True)
            qp.setPen(pen)
            qp.drawLine(proj(a)[0], proj(b)[0])

        def box_edges(l, h, color, style=Qt.PenStyle.SolidLine):
            c = [(x, y, z) for x in (l[0], h[0]) for y in (l[1], h[1]) for z in (l[2], h[2])]
            for i in range(8):
                for j in range(i + 1, 8):
                    if bin(i ^ j).count("1") == 1:
                        line(c[i], c[j], color, style)

        # dominio e mesh (sullo sfondo)
        if self.show_mesh:
            box_edges(lo, hi, P.blue, Qt.PenStyle.DotLine)
            if self.mesh:
                self._draw_mesh(line, lo, hi)
        # materiali -> colori
        for n, pr in enumerate(p.primitives, 1):
            try:
                m = p.material(pr.material)
            except KeyError:
                continue
            col = P.cyan if m.kind == "dielectric" else (P.yellow if m.kind == "pec" else P.green)
            if n == self.selected:
                col = P.white                                    # selezione = video inverso
            self._draw_primitive(qp, proj, line, box_edges, pr, col, m.kind != "dielectric")
        for pt in p.sorted_ports():
            l, h = pt.bbox()
            box_edges(l, h, P.red)
            a = proj([(l[i] + h[i]) / 2 for i in range(3)])[0]
            qp.setPen(QColor(P.white))
            qp.drawText(a + QPointF(6, -6), f"P{pt.number}")
        self._draw_overlay(qp, glo, ghi, lo, hi)

    def _draw_mesh(self, line, lo, hi) -> None:
        m = self.mesh or {}
        for x in m.get("x", []):
            line((x, lo[1], lo[2]), (x, hi[1], lo[2]), P.blue)      # piano di fondo z=min
            line((x, hi[1], lo[2]), (x, hi[1], hi[2]), P.blue)      # parete y=max
        for y in m.get("y", []):
            line((lo[0], y, lo[2]), (hi[0], y, lo[2]), P.blue)
            line((lo[0], y, lo[2]), (lo[0], y, hi[2]), P.blue)      # parete x=min
        for z in m.get("z", []):
            line((lo[0], hi[1], z), (hi[0], hi[1], z), P.blue)
            line((lo[0], lo[1], z), (lo[0], hi[1], z), P.blue)

    def _draw_primitive(self, qp, proj, line, box_edges, pr: Primitive, col, metal) -> None:
        lo, hi = pr.bbox()
        if pr.kind == "box":
            box_edges(lo, hi, col)
        elif pr.kind == "cylinder":
            ax = max(range(3), key=lambda i: abs(pr.p2[i] - pr.p1[i]))
            u, v = [i for i in range(3) if i != ax]
            n = 28
            for end in (pr.p1, pr.p2):
                prev = None
                for k in range(n + 1):
                    t = 2 * math.pi * k / n
                    q = list(end)
                    q[u] += pr.radius * math.cos(t)
                    q[v] += pr.radius * math.sin(t)
                    if prev:
                        line(prev, q, col)
                    prev = q
            for t in (0, math.pi / 2, math.pi, 3 * math.pi / 2):
                a, b = list(pr.p1), list(pr.p2)
                for q in (a, b):
                    q[u] += pr.radius * math.cos(t)
                    q[v] += pr.radius * math.sin(t)
                line(a, b, col)
        elif pr.kind == "sphere":
            n = 28
            for (u, v) in ((0, 1), (1, 2), (0, 2)):
                prev = None
                for k in range(n + 1):
                    t = 2 * math.pi * k / n
                    q = list(pr.center)
                    q[u] += pr.radius * math.cos(t)
                    q[v] += pr.radius * math.sin(t)
                    if prev:
                        line(prev, q, col)
                    prev = q
        elif pr.kind == "polygon":
            iu, iv = pr.plane_axes()
            n = AXIS_INDEX[pr.axis]

            def pt(q, z):
                r = [0.0] * 3
                r[iu], r[iv], r[n] = q[0], q[1], z
                return r
            levels = [pr.elevation] + ([pr.elevation + pr.height] if pr.height > 0 else [])
            if metal and pr.height == 0:      # lamina: riempimento a tratteggio
                poly = QPolygonF([proj(pt(q, pr.elevation))[0] for q in pr.points])
                qp.setPen(Qt.PenStyle.NoPen)
                qp.setBrush(QBrush(QColor(col), Qt.BrushStyle.BDiagPattern))
                qp.drawPolygon(poly)
                qp.setBrush(Qt.BrushStyle.NoBrush)
            for z in levels:
                for i, q in enumerate(pr.points):
                    line(pt(q, z), pt(pr.points[(i + 1) % len(pr.points)], z), col)
            if len(levels) == 2:
                for q in pr.points:
                    line(pt(q, levels[0]), pt(q, levels[1]), col)

    def _draw_overlay(self, qp, lo, hi, dlo, dhi) -> None:
        p = self.project
        assert p is not None
        qp.setPen(QColor(P.cyan))
        qp.drawText(8, 18, f"AZ {self.az:+.0f}  EL {self.el:+.0f}  ZOOM {self.zoom:.2f}")
        un = {1e-3: "MM", 1e-6: "UM", 1e-2: "CM", 1.0: "M", 25.4e-3: "IN"}.get(p.unit, f"x{p.unit:g} M")
        qp.drawText(8, 36, f"{un}:  {hi[0] - lo[0]:.1f} x {hi[1] - lo[1]:.1f} x {hi[2] - lo[2]:.1f}")
        if self.mesh and self.show_mesh:
            qp.setPen(QColor(P.blue))
            qp.drawText(8, 54, f"MESH {len(self.mesh['x']) - 1} x {len(self.mesh['y']) - 1} x "
                               f"{len(self.mesh['z']) - 1}   DOMINIO {dhi[0] - dlo[0]:.0f} x "
                               f"{dhi[1] - dlo[1]:.0f} x {dhi[2] - dlo[2]:.0f}")
        # legenda colori
        y = self.height() - 8
        for txt, col in (("DIELETTRICO", P.cyan), ("PEC", P.yellow), ("CONDUTTORE", P.green), ("PORTA", P.red)):
            qp.setPen(QColor(col))
            qp.drawText(self.width() - 130, y, txt)
            y -= 16
        # triedro
        o = QPointF(36, self.height() - 36)
        for ax, (dx, dy) in zip("XYZ", self._axes_dirs()):
            qp.setPen(QColor(P.white))
            qp.drawLine(o, o + QPointF(dx * 24, dy * 24))
            qp.drawText(o + QPointF(dx * 30 - 4, dy * 30 + 4), ax)

    def _axes_dirs(self):
        a, e = math.radians(self.az), math.radians(self.el)
        out = []
        for v in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
            x, y, z = v
            x1, y1 = math.cos(a) * x - math.sin(a) * y, math.sin(a) * x + math.cos(a) * y
            z2 = math.sin(e) * y1 + math.cos(e) * z
            out.append((x1, -z2))
        return out

    # ---- mouse ----
    def mousePressEvent(self, ev) -> None:
        self._drag = ev.position()

    def mouseMoveEvent(self, ev) -> None:
        if self._drag is not None:
            d = ev.position() - self._drag
            self._drag = ev.position()
            self.az += d.x() * 0.5
            self.el = max(-89.0, min(89.0, self.el + d.y() * 0.5))
            self.update()

    def mouseReleaseEvent(self, _ev) -> None:
        self._drag = None

    def wheelEvent(self, ev) -> None:
        self.zoom = max(0.2, min(8.0, self.zoom * (1.12 if ev.angleDelta().y() > 0 else 1 / 1.12)))
        self.update()

    def mouseDoubleClickEvent(self, _ev) -> None:
        self.reset_view()
