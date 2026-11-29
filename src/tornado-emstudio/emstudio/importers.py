"""Importazione di geometria 2D: DXF (ezdxf) e Gerber RS-274X (parser proprio), con shapely.

I contorni chiusi diventano poligoni PEC (lamine) a una quota data. Un poligono con buchi si
spezza in parti semplici (il modello ammette solo poligoni senza buchi).
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box
from shapely.ops import unary_union

from .model import Primitive, Project


@dataclass
class Imported:
    geom: object                                  # geometria shapely (in metri)
    unit_m: float = 1.0                           # metri per unita' del file
    warnings: list[str] = field(default_factory=list)
    source: str = ""


# ---------------------------------------------------------------- poligoni con buchi
def simple_parts(poly: Polygon, depth: int = 0) -> list[list[tuple[float, float]]]:
    """Spezza `poly` in poligoni senza buchi (taglio verticale per un punto di ciascun buco)."""
    if poly.is_empty or poly.area <= 0:
        return []
    if not poly.interiors:
        return [list(poly.exterior.coords)[:-1]]
    if depth > 64:
        raise ValueError("poligono troppo complesso da spezzare")
    hole = Polygon(poly.interiors[0])
    cx = hole.representative_point().x
    x0, y0, x1, y1 = poly.bounds
    out: list[list[tuple[float, float]]] = []
    for part in (box(x0 - 1, y0 - 1, cx, y1 + 1), box(cx, y0 - 1, x1 + 1, y1 + 1)):
        piece = poly.intersection(part)
        for g in getattr(piece, "geoms", [piece]):
            if isinstance(g, Polygon) and g.area > 1e-12 * poly.area:
                out += simple_parts(g, depth + 1)
    return out


def _polys(geom) -> list[Polygon]:
    if isinstance(geom, Polygon):
        return [geom]
    if isinstance(geom, MultiPolygon):
        return list(geom.geoms)
    return [g for g in getattr(geom, "geoms", []) if isinstance(g, Polygon)]


def to_primitives(imp: Imported, project: Project, material: str, elevation: float = 0.0,
                  axis: str = "z", name: str = "importato", origin: bool = False) -> int:
    """Aggiunge al progetto i poligoni di `imp`; ritorna il numero di primitive create."""
    k = imp.unit_m / project.unit
    geom = imp.geom
    ox = oy = 0.0
    if origin and not geom.is_empty:
        ox, oy = geom.bounds[0], geom.bounds[1]
    n = 0
    for poly in _polys(geom):
        for part in simple_parts(poly):
            pts = [[(x - ox) * k, (y - oy) * k] for x, y in part]
            n += 1
            project.primitives.append(Primitive("polygon", material, f"{name} {n}", points=pts,
                                                axis=axis, elevation=elevation))
    return n


# ---------------------------------------------------------------- DXF
_DXF_UNITS = {1: 0.0254, 2: 0.3048, 4: 1e-3, 5: 1e-2, 6: 1.0, 13: 1e-6, 14: 1e-1}   # $INSUNITS -> m


def import_dxf(path: str, layers: list[str] | None = None, unit_m: float | None = None,
               arc_tol: float = 0.01) -> Imported:
    import ezdxf
    from ezdxf import path as ezpath
    doc = ezdxf.readfile(path)
    ins = int(doc.header.get("$INSUNITS", 0) or 0)
    warns: list[str] = []
    if unit_m is None:
        unit_m = _DXF_UNITS.get(ins)
        if unit_m is None:
            unit_m = 1e-3
            warns.append("unita' DXF non dichiarate: assunti millimetri (parametro unita' per cambiare)")
    contours: list[Polygon] = []
    skipped = 0
    for e in doc.modelspace():
        if layers and e.dxf.layer not in layers:
            continue
        t = e.dxftype()
        if t not in ("LWPOLYLINE", "POLYLINE", "CIRCLE", "ELLIPSE", "SPLINE"):
            if t in ("LINE", "ARC", "HATCH", "SOLID"):
                skipped += 1
            continue
        try:
            pth = ezpath.make_path(e)
            pts = [(v.x, v.y) for v in pth.flattening(_tol(e, arc_tol))]
        except Exception as ex:  # noqa: BLE001
            warns.append(f"{t} ignorato: {ex}")
            continue
        closed = t == "CIRCLE" or getattr(e, "closed", False) or pth.is_closed
        if len(pts) < 3 or not closed:
            skipped += 1
            continue
        poly = Polygon(pts)
        if not poly.is_valid:
            poly = poly.buffer(0)
        if poly.is_empty or poly.area <= 0:
            continue
        contours += _polys(poly)
    if skipped:
        warns.append(f"{skipped} entita' non chiuse o non supportate ignorate (servono contorni chiusi)")
    return Imported(_nest(contours), unit_m, warns, path)


def _tol(e, tol: float) -> float:
    """Tolleranza di appiattimento in unita' del disegno (frazione della dimensione)."""
    try:
        r = e.dxf.radius if e.dxftype() == "CIRCLE" else None
    except Exception:  # noqa: BLE001
        r = None
    return max(r * 0.005, 1e-9) if r else max(tol, 1e-9)


def _nest(polys: list[Polygon]):
    """Contorni annidati: profondita' pari = materiale, dispari = buco (regola pari/dispari)."""
    polys = sorted(polys, key=lambda p: -p.area)
    if not polys:
        return Polygon()
    depth = []
    for i, p in enumerate(polys):
        depth.append(sum(1 for q in polys[:i] if q.contains(p.representative_point())))
    solid = unary_union([p for p, d in zip(polys, depth) if d % 2 == 0])
    holes = [p for p, d in zip(polys, depth) if d % 2 == 1]
    return solid.difference(unary_union(holes)) if holes else solid


# ---------------------------------------------------------------- Gerber
_RX_FS = re.compile(r"FSL?A?X(\d)(\d)Y(\d)(\d)")


class _Ap:
    def __init__(self, kind: str, p: list[float]) -> None:
        self.kind, self.p = kind, p

    def shape(self, x: float, y: float):
        k, p = self.kind, self.p
        if k == "C":
            return Point(x, y).buffer(p[0] / 2, 16)
        if k == "R":
            return box(x - p[0] / 2, y - p[1] / 2, x + p[0] / 2, y + p[1] / 2)
        if k == "O":
            w, h = p[0], p[1]
            r = min(w, h) / 2
            core = box(x - w / 2 + r, y - h / 2 + r, x + w / 2 - r, y + h / 2 - r)
            return core.buffer(r, 16) if not core.is_empty else Point(x, y).buffer(r, 16)
        if k == "P":
            n = int(p[1]) if len(p) > 1 else 3
            rot = math.radians(p[2]) if len(p) > 2 else 0.0
            return Polygon([(x + p[0] / 2 * math.cos(rot + 2 * math.pi * i / n),
                             y + p[0] / 2 * math.sin(rot + 2 * math.pi * i / n)) for i in range(n)])
        raise ValueError(f"apertura {k}")

    @property
    def width(self) -> float:
        return self.p[0] if self.kind in ("C", "R", "O") else self.p[0]


def _arc_points(x0, y0, x1, y1, i, j, cw: bool, multi: bool, n_seg: int = 48):
    """Punti di un arco Gerber. Quadrante singolo (G74): centro con segni da provare."""
    cands = [(x0 + i, y0 + j)] if multi else [(x0 + sx * abs(i), y0 + sy * abs(j))
                                               for sx in (1, -1) for sy in (1, -1)]
    best = None
    for cx, cy in cands:
        r0, r1 = math.hypot(x0 - cx, y0 - cy), math.hypot(x1 - cx, y1 - cy)
        err = abs(r0 - r1)
        if best is None or err < best[0]:
            best = (err, cx, cy)
    _e, cx, cy = best
    a0, a1 = math.atan2(y0 - cy, x0 - cx), math.atan2(y1 - cy, x1 - cx)
    if cw:
        while a1 >= a0:
            a1 -= 2 * math.pi
    else:
        while a1 <= a0:
            a1 += 2 * math.pi
    if abs(x0 - x1) < 1e-12 and abs(y0 - y1) < 1e-12:
        pass                                          # cerchio completo
    r = math.hypot(x0 - cx, y0 - cy)
    return [(cx + r * math.cos(a0 + (a1 - a0) * k / n_seg), cy + r * math.sin(a0 + (a1 - a0) * k / n_seg))
            for k in range(n_seg + 1)]


def import_gerber(path: str) -> Imported:
    with open(path, "r", encoding="latin-1") as fh:
        text = fh.read()
    warns: list[str] = []
    unit_m = 1e-3
    xi = xd = yi = yd = None
    aps: dict[int, _Ap] = {}
    # blocchi estesi %...% e istruzioni *
    toks: list[str] = []
    for m in re.finditer(r"%([^%]*)%|([^%*]*)\*", text):
        if m.group(1) is not None:
            for sub in m.group(1).split("*"):
                if sub.strip():
                    toks.append("%" + sub.strip())
        elif m.group(2) is not None and m.group(2).strip():
            toks.append(m.group(2).strip())
    pieces: list[tuple[bool, object]] = []          # (dark, geom)
    dark = True
    x = y = 0.0
    cur: _Ap | None = None
    interp, multi = "G01", True
    region: list[tuple[float, float]] | None = None
    regions_open = False
    scale_unit = 1.0

    def coord(tok: str, key: str, last: float) -> float:
        m = re.search(key + r"([+-]?\d+)", tok)
        if not m:
            return last
        s = m.group(1)
        ndec = xd if key == "X" else yd
        sign = -1 if s.startswith("-") else 1
        digits = s.lstrip("+-")
        return sign * int(digits) / (10 ** ndec)

    for t in toks:
        if t.startswith("%"):
            t = t[1:]
            m = _RX_FS.match(t)
            if m:
                xi, xd, yi, yd = (int(v) for v in m.groups())
            elif t.startswith("MOMM"):
                unit_m = 1e-3
            elif t.startswith("MOIN"):
                unit_m = 0.0254
            elif t.startswith("ADD"):
                mm = re.match(r"ADD(\d+)([A-Za-z_]\w*),?(.*)", t)
                if mm:
                    n, kind, par = int(mm.group(1)), mm.group(2), mm.group(3)
                    vals = [float(v) for v in par.split("X")] if par else []
                    if kind in ("C", "R", "O", "P"):
                        aps[n] = _Ap(kind, vals)
                    else:
                        warns.append(f"apertura macro {kind!r} non supportata (D{n})")
            elif t.startswith("LPC"):
                dark = False
            elif t.startswith("LPD"):
                dark = True
            elif t.startswith("AM"):
                warns.append("macro di apertura (AM) non supportate")
            continue
        if xi is None:
            xi, xd, yi, yd = 2, 4, 2, 4
        mg = re.fullmatch(r"G0?(\d+)", t)
        if mg:
            g = int(mg.group(1))
            if g in (1, 2, 3):
                interp = f"G0{g}"
            elif g == 74:
                multi = False
            elif g == 75:
                multi = True
            elif g == 36:
                region, regions_open = [], True
            elif g == 37:
                if region and len(region) >= 3:
                    pieces.append((dark, Polygon(region).buffer(0)))
                region, regions_open = None, False
            continue
        md = re.fullmatch(r"D(\d+)", t)
        if md and int(md.group(1)) >= 10:
            n = int(md.group(1))
            cur = aps.get(n)
            if cur is None:
                warns.append(f"apertura D{n} non definita")
            continue
        if t.startswith("M0"):
            continue
        # operazione con coordinate
        d = re.search(r"D0?([123])$", t)
        nx, ny = coord(t, "X", x), coord(t, "Y", y)
        ii = coord(t, "I", 0.0) if "I" in t else 0.0
        jj = coord(t, "J", 0.0) if "J" in t else 0.0
        op = int(d.group(1)) if d else 1
        if op == 2:
            if regions_open and region is not None and region:
                if len(region) >= 3:
                    pieces.append((dark, Polygon(region).buffer(0)))
                region = []
            x, y = nx, ny
            if regions_open and region is not None:
                region = [(x, y)]
        elif op == 1:
            if interp == "G01":
                seg = [(x, y), (nx, ny)]
            else:
                seg = _arc_points(x, y, nx, ny, ii, jj, interp == "G02", multi)
            if regions_open and region is not None:
                region += seg if region else seg
            elif cur is not None:
                w = cur.width if cur.kind == "C" else (cur.p[0] + cur.p[1]) / 2 if len(cur.p) > 1 else cur.p[0]
                pieces.append((dark, LineString(seg).buffer(w / 2, 8)))
            x, y = nx, ny
        elif op == 3:
            x, y = nx, ny
            if cur is not None:
                try:
                    pieces.append((dark, cur.shape(x, y)))
                except ValueError as e:
                    warns.append(str(e))
    solid = Polygon()
    for is_dark, g in pieces:
        if g.is_empty:
            continue
        solid = solid.union(g) if is_dark else solid.difference(g)
    return Imported(solid, unit_m, warns, path)


def import_file(path: str, **kw) -> Imported:
    low = path.lower()
    if low.endswith(".dxf"):
        return import_dxf(path, **kw)
    if re.search(r"\.(gbr|ger|gtl|gbl|gts|gbs|gto|gbo|gko|gm1|art|pho)$", low):
        return import_gerber(path)
    raise ValueError("formato non supportato (DXF, Gerber .gbr/.gtl/.gbl/...)")
