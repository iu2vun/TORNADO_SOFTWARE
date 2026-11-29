"""Mesh automatica: lambda/N, bordi dei metalli con regola 1/3-2/3, graduazione dolce.

Lavora asse per asse su numpy puro (nessuna dipendenza da openEMS) e restituisce le
linee di mesh nell'unita' del progetto.

Regole (da EM_NOTE di FilterLab):
  * risoluzione di base = lambda(f_stop) / N in aria, divisa per sqrt(eps_r) dentro e
    attorno ai dielettrici;
  * i confini dei dielettrici e le lamine metalliche cadono esattamente su una linea;
  * sui bordi dei metalli (in piano) due linee a 1/3 fuori e 2/3 dentro la cella di
    risoluzione r: il picco del campo sul bordo cade a 1/3 di cella dalla linea;
  * almeno `min_cells_thin` celle nello spessore dei dielettrici sottili;
  * rapporto tra celle adiacenti <= `grading` (approssimato).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .model import AXES, AXIS_INDEX, C0, Primitive, Project


@dataclass
class _Line:
    pos: float
    h: float            # risoluzione richiesta in questo punto
    exact: bool = True  # False = linea "regola 1/3-2/3" (cede a una linea esatta vicina)


def base_resolution(p: Project) -> float:
    """Cella massima in aria alla frequenza piu' alta (unita' del progetto)."""
    p = p.resolved()
    r = p.wavelength(p.frequency.stop) / p.mesh.cells_per_wavelength
    if p.mesh.max_res:
        r = min(r, p.mesh.max_res)
    return r


def padding(p: Project) -> list[float]:
    """Margine di aria oltre l'ingombro, per ciascuna faccia (xmin, xmax, ymin, ...)."""
    p = p.resolved()
    res = base_resolution(p)
    lam4 = p.wavelength(p.frequency.center) / 4.0
    out: list[float] = []
    for t, user in zip(p.boundary.types, p.boundary.padding):
        if user is not None:
            out.append(float(user))
        elif t.startswith("PML_"):
            out.append(lam4 + int(t[4:]) * res)
        elif t == "MUR":
            out.append(lam4)
        else:
            out.append(0.0)
    return out


def domain(p: Project) -> tuple[list[float], list[float]]:
    p = p.resolved()
    lo, hi = p.bbox()
    pad = padding(p)
    return ([lo[i] - pad[2 * i] for i in range(3)],
            [hi[i] + pad[2 * i + 1] for i in range(3)])


# ---------------------------------------------------------------- helper di geometria
def _overlap(a: tuple[list[float], list[float]], b: tuple[list[float], list[float]],
             tol: float) -> bool:
    return all(a[0][i] - tol <= b[1][i] and b[0][i] - tol <= a[1][i] for i in range(3))


def _eps_near(p: Project, prim: Primitive, tol: float) -> float:
    """eps_r massimo dei dielettrici a contatto con la primitiva (1 = solo aria)."""
    bb = prim.bbox()
    e = 1.0
    for q in p.primitives:
        m = p.material(q.material)
        if m.kind == "dielectric" and q is not prim and _overlap(bb, q.bbox(), tol):
            e = max(e, m.eps_r)
    return e


def _poly_edges(prim: Primitive, axis: int, delta: float) -> list[tuple[float, int]]:
    """Coordinate (lungo `axis`) dei vertici di un poligono, con il lato interno:
    +1 = materiale verso coordinate maggiori (bordo minimo), -1 = verso minori,
    0 = vertice di un lato obliquo."""
    from shapely.geometry import Point, Polygon
    from shapely.validation import make_valid

    iu, iv = prim.plane_axes()
    k = 0 if axis == iu else 1
    pts = [tuple(q) for q in prim.points]
    poly = make_valid(Polygon(pts))
    out: list[tuple[float, int]] = []
    n = len(pts)
    seen_slanted: set[float] = set()
    slanted: list[float] = []
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        if abs(a[k] - b[k]) < 1e-12 * (1 + abs(a[k])):
            c = a[k]
            m = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]
            mp = list(m)
            mm = list(m)
            mp[k] += delta
            mm[k] -= delta
            ip, im = poly.contains(Point(mp)), poly.contains(Point(mm))
            out.append((c, 1 if ip and not im else -1 if im and not ip else 0))
        elif abs(a[1 - k] - b[1 - k]) >= 1e-12 * (1 + abs(a[1 - k])):   # lato obliquo
            for v in (a[k], b[k]):
                if v not in seen_slanted:
                    seen_slanted.add(v)
                    slanted.append(v)
    for v in slanted:                       # vertici obliqui, se non gia' bordi retti
        if not any(abs(v - c) < 1e-9 * (1 + abs(v)) for c, _ in out):
            out.append((v, 0))
    return out


# ---------------------------------------------------------------- mesh per asse
def _axis_data(p: Project, ax: int) -> tuple[list[tuple[float, float, float]], list[_Line]]:
    """Ritorna (tappi di risoluzione [(lo, hi, cap)], linee) per l'asse `ax`."""
    base = base_resolution(p)
    tol = base * 1e-3
    mesh = p.mesh
    caps: list[tuple[float, float, float]] = []
    prelim: list[tuple[float, bool, int, float, str]] = []  # (pos, exact, side, res, kind)

    for prim in p.primitives:
        m = p.material(prim.material)
        lo, hi = prim.bbox()
        l, h = lo[ax], hi[ax]
        ext = h - l
        if m.kind == "dielectric":
            r = base / math.sqrt(m.eps_r)
            cap = min(r, ext / mesh.min_cells_thin) if ext > 0 else r
            caps.append((l, h, cap))
            prelim.append((l, True, 0, cap, "diel"))
            prelim.append((h, True, 0, cap, "diel"))
            continue
        # metallo (pec / conduttore)
        r_edge = base / math.sqrt(_eps_near(p, prim, tol))
        if ext <= tol:                       # lamina: linea esatta alla quota
            prelim.append((l, True, 0, r_edge, "sheet"))
            continue
        thin = ext < 3.0 * r_edge
        if prim.kind == "polygon" and prim.height == 0 and ax == AXIS_INDEX[prim.axis]:
            prelim.append((l, True, 0, r_edge, "sheet"))
            continue
        if prim.kind == "polygon" and ax != AXIS_INDEX[prim.axis]:
            edges = _poly_edges(prim, ax, delta=max(r_edge * 1e-3, 1e-9))
            mins = sorted(c for c, s_ in edges if s_ == +1)
            maxs = sorted(c for c, s_ in edges if s_ == -1)
            for c, side in edges:
                r_loc = r_edge
                if side == +1:      # larghezza locale: fino al primo bordo massimo successivo
                    w = next((m_ - c for m_ in maxs if m_ > c + tol), None)
                elif side == -1:
                    w = next((c - m_ for m_ in reversed(mins) if m_ < c - tol), None)
                else:
                    w = None
                if w is not None:   # almeno ~3 celle nella larghezza di una traccia stretta
                    r_loc = min(r_edge, w / 3.0)
                prelim.append((c, side == 0 or not mesh.edge_refinement, side, r_loc, "edge"))
            continue
        # box / cilindro / sfera / estrusione: estremi dell'ingombro
        if thin or not mesh.edge_refinement:
            prelim.append((l, True, 0, r_edge, "edge"))
            prelim.append((h, True, 0, r_edge, "edge"))
        else:
            prelim.append((l, False, +1, r_edge, "edge"))
            prelim.append((h, False, -1, r_edge, "edge"))

    for port in p.ports:
        lo, hi = port.bbox()
        if (port.kind == "msl" and mesh.edge_refinement
                and AXES[ax] not in (port.direction, port.exc_dir)):
            continue        # larghezza della porta = traccia: ci pensa la regola 1/3-2/3
        for v in {lo[ax], hi[ax]}:
            prelim.append((v, True, 0, base, "port"))
    for v in mesh.fixed.get(AXES[ax], []):
        prelim.append((float(v), True, 0, base, "fixed"))

    dlo, dhi = domain(p)
    prelim.append((dlo[ax], True, 0, base, "domain"))
    prelim.append((dhi[ax], True, 0, base, "domain"))

    def cap_at(x: float) -> float:
        c = base
        for lo_, hi_, cp in caps:
            if lo_ - tol <= x <= hi_ + tol:
                c = min(c, cp)
        return c

    lines: list[_Line] = []
    for pos, exact, side, r, _kind in prelim:
        r = min(r, cap_at(pos))
        if exact or side == 0:
            lines.append(_Line(pos, r, True))
        else:                                  # regola 1/3-2/3: fuori r/3, dentro 2r/3
            out_pos = pos - side * r / 3.0
            in_pos = pos + side * 2.0 * r / 3.0
            lines.append(_Line(out_pos, r, False))
            lines.append(_Line(in_pos, r, False))
    return caps, lines


def _merge(lines: list[_Line], dlo: float, dhi: float, tol: float) -> list[_Line]:
    """Ordina, taglia fuori dominio e fonde linee piu' vicine di `tol`."""
    ls = sorted((l for l in lines if dlo - tol <= l.pos <= dhi + tol), key=lambda l: l.pos)
    out: list[_Line] = []
    for l in ls:
        if out and l.pos - out[-1].pos < tol:
            prev = out[-1]
            if l.exact and not prev.exact:
                out[-1] = _Line(l.pos, min(l.h, prev.h), True)
            elif prev.exact == l.exact:
                out[-1] = _Line(prev.pos, min(prev.h, l.h), prev.exact)
            else:
                out[-1] = _Line(prev.pos, min(prev.h, l.h), True)
        else:
            out.append(l)
    # estremi del dominio esattamente
    out[0] = _Line(dlo, out[0].h, True)
    out[-1] = _Line(dhi, out[-1].h, True)
    return out


def _fill(lines: list[_Line], cap_mid, ratio: float) -> np.ndarray:
    """Riempie gli intervalli tra le linee fisse con celle graduate che le centrano."""
    pos = np.array([l.pos for l in lines])
    gaps = np.diff(pos)
    h = np.array([l.h for l in lines])
    # una linea non puo' pretendere celle piu' grandi dei buchi adiacenti
    adj = np.full(len(h), np.inf)
    adj[:-1] = np.minimum(adj[:-1], gaps)
    adj[1:] = np.minimum(adj[1:], gaps)
    h = np.minimum(h, adj)
    g1 = ratio - 1.0

    def size(x: float, cap: float) -> float:
        return min(cap, float(np.min(h + g1 * np.abs(x - pos))))

    nodes = [pos[0]]
    for i in range(len(pos) - 1):
        a, b = pos[i], pos[i + 1]
        cap = cap_mid(0.5 * (a + b))
        steps: list[float] = []
        x = a
        while x < b - 1e-12 * max(1.0, abs(b)):
            s = size(x, cap)
            steps.append(s)
            x += s
            if len(steps) > 100000:
                raise RuntimeError("mesh: troppe celle in un intervallo (parametri incoerenti)")
        total = sum(steps)
        if len(steps) > 1 and total - (b - a) > 0.5 * steps[-1]:
            fewer = steps[:-1]
            if max(fewer) * (b - a) / sum(fewer) <= cap * (1 + 1e-9):   # mai oltre il limite
                steps = fewer
                total = sum(steps)
        scale = (b - a) / total
        acc = a
        for s in steps[:-1]:
            acc += s * scale
            nodes.append(acc)
        nodes.append(b)
    return np.array(nodes)


def generate_mesh(p: Project) -> dict[str, list[float]]:
    """Linee di mesh {'x': [...], 'y': [...], 'z': [...]} nell'unita' del progetto."""
    p = p.resolved()
    dlo, dhi = domain(p)
    base = base_resolution(p)
    out: dict[str, list[float]] = {}
    for ax in range(3):
        caps, lines = _axis_data(p, ax)
        merged = _merge(lines, dlo[ax], dhi[ax], tol=base * 1e-3)
        tol = base * 1e-3

        def cap_mid(x: float, caps=caps) -> float:
            c = base
            for lo_, hi_, cp in caps:
                if lo_ - tol <= x <= hi_ + tol:
                    c = min(c, cp)
            return c

        nodes = _fill(merged, cap_mid, p.mesh.grading)
        out[AXES[ax]] = [float(v) for v in nodes]
    return out


def mesh_stats(p: Project, mesh: dict[str, list[float]]) -> dict[str, float]:
    """Numero di celle, cella minima e stima del passo temporale (Courant)."""
    d = [np.diff(mesh[a]) * p.unit for a in AXES]
    n = [len(x) for x in d]
    dmin = [float(x.min()) for x in d]
    dt = 1.0 / (C0 * math.sqrt(sum(1.0 / m ** 2 for m in dmin)))
    return {"nx": n[0], "ny": n[1], "nz": n[2], "cells": float(n[0]) * n[1] * n[2],
            "min_cell": min(dmin) / p.unit, "dt_courant": dt}
