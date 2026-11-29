"""Sintesi di filtri passa-banda a linee accoppiate (Chebyshev) con solver quasi-statico 2D.

1. Valori g del prototipo Chebyshev, invertitori J, impedenze di modo pari/dispari (Matthaei).
2. Solver alle differenze finite (volumi finiti su griglia non uniforme) per le capacita' della
   coppia di strisce microstrip (lamine a spessore nullo) nei modi pari e dispari.
3. Per ogni sezione si trovano larghezza e fessura che danno Z0e e Z0o.
La geometria ottenuta e' un buon punto di partenza: la risposta reale (spessore del rame,
dispersione, giunzioni) va rifinita con la simulazione, per esempio con OTTIMIZZA.
"""
from __future__ import annotations

import math

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spl

from .model import Boundary, Excitation, Frequency, Material, Port, Primitive, Project
from .templates import PEC, SUB, _base, _rect, msl_eeff, msl_synth

C0 = 299792458.0
ETA0 = 376.730313668


# ---------------------------------------------------------------- prototipo Chebyshev
def cheb_g(n: int, ripple_db: float) -> list[float]:
    """g0..g_{n+1} del passa-basso Chebyshev con ripple in banda `ripple_db`."""
    if n < 1:
        raise ValueError("ordine almeno 1")
    if ripple_db <= 0:
        raise ValueError("ripple positivo")
    beta = math.log(1 / math.tanh(ripple_db / 17.37))
    gamma = math.sinh(beta / (2 * n))
    a = [math.sin((2 * k - 1) * math.pi / (2 * n)) for k in range(1, n + 1)]
    b = [gamma ** 2 + math.sin(k * math.pi / n) ** 2 for k in range(1, n + 1)]
    g = [1.0, 2 * a[0] / gamma]
    for k in range(2, n + 1):
        g.append(4 * a[k - 2] * a[k - 1] / (b[k - 2] * g[k - 1]))
    g.append(1.0 if n % 2 else 1 / math.tanh(beta / 4) ** 2)
    return g


def coupled_impedances(g: list[float], fbw: float, z0: float = 50.0) -> list[tuple[float, float]]:
    """(Z0e, Z0o) delle n+1 sezioni accoppiate di un filtro a linee accoppiate."""
    n = len(g) - 2
    d = math.pi * fbw / 2
    zj = [math.sqrt(d / (g[0] * g[1]))]
    zj += [d / math.sqrt(g[k - 1] * g[k]) for k in range(2, n + 1)]
    zj.append(math.sqrt(d / (g[n] * g[n + 1])))
    return [(z0 * (1 + j + j * j), z0 * (1 - j + j * j)) for j in zj]


# ---------------------------------------------------------------- solver 2D
def _grid1d(crit: list[float], lo: float, hi: float, dmin: float, dmax: float, g: float = 1.25) -> np.ndarray:
    pts = sorted(set([lo, hi] + [c for c in crit if lo <= c <= hi]))

    def size(x: float) -> float:
        return min(dmax, min(dmin + (g - 1) * abs(x - c) for c in crit))
    xs = [lo]
    while xs[-1] < hi - 1e-12:
        xs.append(min(xs[-1] + size(xs[-1] + 0.0), hi))
    xs = np.array(xs)
    # impone le linee critiche (sposta il nodo piu' vicino)
    for c in pts:
        k = int(np.argmin(np.abs(xs - c)))
        xs[k] = c
    xs = np.unique(np.round(xs, 12))
    return xs


def strip_charge(w: float, s: float, h: float, er: float, mode: str, er_top: float = 1.0,
                 res: float = 2.0) -> float:
    """Carica (in unita' di eps0, per V=1) su una striscia della coppia, mezza struttura.

    Strisce larghe w, fessura s tra i bordi interni, altezza h sul piano di massa. Il piano di
    simmetria (x=0, a meta' fessura) e' un muro magnetico (modo 'e') o elettrico ('o').
    `res` scala la finezza della griglia (1 = standard)."""
    xs_edge = [s / 2, s / 2 + w]
    xmax = s / 2 + w + 25 * h
    ymax = 25 * h
    dmin = min(w, s, h) / (14 * res)
    dmax = h / (3 * res)
    xs = _grid1d(xs_edge + [0.0], 0.0, xmax, dmin, dmax)
    ys = _grid1d([0.0, h], 0.0, ymax, dmin, dmax * 1.2)
    nx, ny = len(xs), len(ys)
    dx, dy = np.diff(xs), np.diff(ys)
    xc = 0.5 * (xs[:-1] + xs[1:])
    yc = 0.5 * (ys[:-1] + ys[1:])
    eps = np.where(yc[None, :] < h, er, er_top) * np.ones((nx - 1, 1))      # (nx-1, ny-1)
    idx = np.arange(nx * ny).reshape(nx, ny)
    rows, cols, vals = [], [], []

    def add(a, b, gcond):
        rows.extend([a, b, a, b])
        cols.extend([a, b, b, a])
        vals.extend([gcond, gcond, -gcond, -gcond])
    # collegamenti orizzontali (i,j)-(i+1,j): celle (i,j-1) e (i,j)
    ee = np.zeros((nx - 1, ny))
    ee[:, :-1] += eps * dy[None, :] / 2
    ee[:, 1:] += eps * dy[None, :] / 2
    gx = ee / dx[:, None]
    a = idx[:-1, :].ravel(); b = idx[1:, :].ravel()
    add(a, b, gx.ravel())
    # collegamenti verticali (i,j)-(i,j+1): celle (i-1,j) e (i,j)
    ev = np.zeros((nx, ny - 1))
    ev[:-1, :] += eps * dx[:, None] / 2
    ev[1:, :] += eps * dx[:, None] / 2
    gy = ev / dy[None, :]
    a = idx[:, :-1].ravel(); b = idx[:, 1:].ravel()
    add(a, b, gy.ravel())
    K = sp.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
                      shape=(nx * ny, nx * ny))
    # nodi a potenziale imposto
    jh = int(np.argmin(np.abs(ys - h)))
    fixed = np.zeros(nx * ny, bool)
    V = np.zeros(nx * ny)
    strip = (xs >= xs_edge[0] - 1e-9) & (xs <= xs_edge[1] + 1e-9)
    strip_nodes = idx[strip, jh]
    fixed[strip_nodes] = True
    V[strip_nodes] = 1.0
    fixed[idx[:, 0]] = True                  # massa
    fixed[idx[:, -1]] = True                 # bordo alto
    fixed[idx[-1, :]] = True                 # bordo laterale
    if mode == "o":
        fixed[idx[0, :]] = True              # muro elettrico a x=0
    free = ~fixed
    rhs = -K[free][:, fixed] @ V[fixed]
    sol = spl.spsolve(K[free][:, free].tocsc(), rhs)
    V[free] = sol
    q = (K @ V)[strip_nodes].sum()
    return float(q)


def _zq(w, s, h, er, mode, res=2.0):
    q = strip_charge(w, s, h, er, mode, res=res)
    q0 = strip_charge(w, s, h, 1.0, mode, res=res)
    return ETA0 / math.sqrt(q * q0), q / q0


def coupled_z(w: float, s: float, h: float, er: float, res: float = 2.0) -> tuple[float, float, float, float]:
    """(Z0e, Z0o, eeff_e, eeff_o) della coppia accoppiata (strisce sottili)."""
    ze, ee = _zq(w, s, h, er, "e", res)
    zo, eo = _zq(w, s, h, er, "o", res)
    return ze, zo, ee, eo


def single_z(w: float, h: float, er: float, res: float = 2.0) -> tuple[float, float]:
    """Linea singola: fessura molto larga (modo pari)."""
    z, e = _zq(w, 40 * h, h, er, "e", res)
    return z, e


def solve_section(ze: float, zo: float, h: float, er: float, w0: float | None = None) -> tuple[float, float, float]:
    """(w, s, errore relativo massimo) per Z0e,Z0o richieste."""
    from scipy.optimize import least_squares
    w0 = w0 or msl_synth(50.0, h, er)

    def res(x):
        w, s = math.exp(x[0]) * h, math.exp(x[1]) * h
        a, b, _e, _o = coupled_z(w, s, h, er, 1.2)
        return [(a - ze) / ze, (b - zo) / zo]
    x0 = [math.log(w0 / h), math.log(0.5)]
    r = least_squares(res, x0, bounds=([math.log(0.05), math.log(0.02)], [math.log(6.0), math.log(8.0)]),
                      xtol=1e-4, ftol=1e-5, max_nfev=40)
    w, s = math.exp(r.x[0]) * h, math.exp(r.x[1]) * h
    return w, s, float(np.max(np.abs(r.fun)))


# ---------------------------------------------------------------- progetto del filtro
def _stepped(xa: float, xb: float, segs: list[tuple[float, float, float]], yc: float) -> list[list[float]]:
    """Barra a larghezza variabile: segs = (x0, x1, larghezza) contigui, centro yc."""
    top = []
    bot = []
    for x0, x1, w in segs:
        top += [[x0, yc + w / 2], [x1, yc + w / 2]]
        bot += [[x0, yc - w / 2], [x1, yc - w / 2]]
    pts = top + bot[::-1]
    out = []
    for pt in pts:
        if not out or abs(out[-1][0] - pt[0]) > 1e-9 or abs(out[-1][1] - pt[1]) > 1e-9:
            out.append(pt)
    return out


def chebyshev_filter(f0: float = 2.4e9, fbw: float = 0.1, n: int = 3, ripple: float = 0.1,
                     er: float = 4.3, h: float = 1.55, tan_d: float = 0.02, z0: float = 50.0,
                     npts: int = 301) -> Project:
    """Passa-banda a linee accoppiate con sintesi Chebyshev. Lunghezze in mm."""
    if not (0.01 <= fbw <= 0.5):
        raise ValueError("banda frazionaria tra 0.01 e 0.5")
    g = cheb_g(int(n), ripple)
    zs = coupled_impedances(g, fbw, z0)
    secs = []
    worst = 0.0
    cache: dict[tuple[float, float], tuple] = {}
    for ze, zo in zs:
        key = (round(ze, 6), round(zo, 6))
        if key in cache:
            secs.append(cache[key])
            continue
        if zo <= 0 or ze <= zo:
            raise ValueError("accoppiamento non realizzabile (banda troppo larga per l'ordine)")
        w, s, err = solve_section(ze, zo, h, er)
        a, b, ee, eo = coupled_z(w, s, h, er)
        cache[key] = (w, s, ee, eo)
        secs.append(cache[key])
        worst = max(worst, err)
    w50 = round(msl_synth(z0, h, er), 4)
    lq_list = [C0 / (4 * f0) / ((math.sqrt(ee) + math.sqrt(eo)) / 2) * 1e3 for _w, _s, ee, eo in secs]
    lq = sum(lq_list) / len(lq_list)
    lf = round(max(lq / 2, 6 * h), 2)
    nsec = len(secs)
    # centri: elemento e (0..n+1); sezione j fra e=j e e=j+1 con distanza centri w_j + s_j
    yc = [0.0]
    for w, s, _a, _b in secs:
        yc.append(yc[-1] + w + s)
    mid = 0.5 * (yc[0] + yc[-1])
    yc = [y - mid for y in yc]
    DX = 0.25                           # mm
    dstep = round(0.15 * lf, 3)        # il gradino w50 -> w1 sta prima dell'inizio dell'accoppiamento
    x1 = lf
    total_x = x1 + nsec * lq + lf
    p = _base("filtro_chebyshev", er, tan_d, h, 0.7 * f0, 1.3 * f0, npts)
    ymin = min(yc) - w50 / 2 - 6 * h
    ymax = max(yc) + w50 / 2 + 6 * h
    p.primitives = [Primitive("box", SUB, "substrato", p1=[0, ymin, 0], p2=[total_x, ymax, h]),
                    Primitive("polygon", PEC, "massa", points=_rect(0, total_x, ymin, ymax), axis="z", elevation=0.0)]
    names = ["ingresso"] + [f"risonatore {k}" for k in range(1, n + 1)] + ["uscita"]
    for e, nm in enumerate(names):
        segs: list[tuple[float, float, float]] = []
        if e == 0:
            segs = [(0.0, x1 - dstep, w50), (x1 - dstep, x1 + lq, secs[0][0])]
        elif e == nsec:
            segs = [(x1 + (nsec - 1) * lq, x1 + nsec * lq + dstep, secs[-1][0]), (x1 + nsec * lq + dstep, total_x, w50)]
        else:
            segs = [(x1 + (e - 1) * lq, x1 + e * lq, secs[e - 1][0]), (x1 + e * lq, x1 + (e + 1) * lq, secs[e][0])]
        if e > 0:                                   # sfalsamento di sicurezza: evita contatti d'angolo
            segs[0] = (segs[0][0] + DX, segs[0][1], segs[0][2])
        if e < nsec:
            segs[-1] = (segs[-1][0], segs[-1][1] - DX, segs[-1][2])
        p.primitives.append(Primitive("polygon", PEC, nm, axis="z", elevation=h,
                                      points=_stepped(0, 0, segs, yc[e])))
    plen = lf * 0.8
    res = p.wavelength(p.frequency.stop) / p.mesh.cells_per_wavelength
    for num, (xa, xb, y) in enumerate([(0.0, plen, yc[0]), (total_x, total_x - plen, yc[-1])], 1):
        p.ports.append(Port(number=num, kind="msl", start=[xa, y - w50 / 2, 0.0], stop=[xb, y + w50 / 2, h],
                            direction="x", exc_dir="z", material=PEC,
                            feed_shift=10 * res if num == 1 else 0.0, meas_shift=plen / 3, label=f"P{num}"))
    p.notes = (f"Chebyshev n={n}, ripple {ripple} dB, FBW {fbw:g} a {f0 / 1e9:g} GHz (sintesi quasi-statica 2D). "
               f"Sezioni w/s (mm): " + "; ".join(f"{w:.3f}/{s:.3f}" for w, s, _a, _b in secs)
               + f". lambda_g/4 = {lq:.2f} mm. Errore massimo di impedenza {worst * 100:.1f}%. "
               "Da rifinire con la simulazione (spessore rame, giunzioni, dispersione).")
    return p
