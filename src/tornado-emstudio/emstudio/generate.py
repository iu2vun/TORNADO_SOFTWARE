"""Generatore dello script di simulazione openEMS a partire da un `Project`.

Lo script prodotto e' autonomo (usa solo CSXCAD/openEMS/numpy), contiene la mesh gia'
calcolata e, per ogni porta, esegue una simulazione eccitandola da sola; alla fine
salva `sparams.npz` (f, S, z0) e `run_info.json` nella cartella di lavoro.
"""
from __future__ import annotations

import textwrap

from . import __version__
from .mesh import generate_mesh, mesh_stats
from .model import AXES, Port, Primitive, Project


def _f(v: float) -> str:
    return repr(float(v))


def _vec(v: list[float]) -> str:
    return "[" + ", ".join(_f(x) for x in v) + "]"


def _lines(vals: list[float], per: int = 6) -> str:
    rows = [", ".join(_f(v) for v in vals[i:i + per]) for i in range(0, len(vals), per)]
    return "[\n        " + ",\n        ".join(rows) + ",\n    ]"


def _prio(p: Project, idx: int, prim: Primitive) -> int:
    if prim.priority is not None:
        return prim.priority
    return (100 if p.material(prim.material).is_metal else 0) + idx


def _ff_directions(p: Project) -> tuple[list[bool], list[int]]:
    """Facce del box NF2FF attive e specchi: PEC/PMC sul lato minimo = piano immagine."""
    dirs, mirror = [True] * 6, [0, 0, 0]
    for ax in range(3):
        t = p.boundary.types[2 * ax]
        if t in ("PEC", "PMC"):
            dirs[2 * ax] = False
            mirror[ax] = 1 if t == "PEC" else 2
    return dirs, mirror


def _pyname(s: str) -> str:
    return "m_" + "".join(c if c.isalnum() else "_" for c in s)


_HEAD = '''\
#!/usr/bin/env python3
# Generato da Tornado EMStudio {ver}: progetto "{name}". Viene rigenerato a ogni
# simulazione: le modifiche a mano vanno fatte nel progetto, non qui.
import argparse
import json
import os
import sys

import numpy as np

_root = os.environ.get("OPENEMS_PATH", r"C:\\opt\\openEMS")
if os.path.isdir(_root):
    os.environ["PATH"] = _root + os.pathsep + os.environ.get("PATH", "")
    if hasattr(os, "add_dll_directory"):
        for _d in (_root, os.path.join(_root, "bin")):
            if os.path.isdir(_d):
                os.add_dll_directory(_d)
    _py = os.path.join(_root, "python")
    if os.path.isdir(os.path.join(_py, "CSXCAD")) and _py not in sys.path:
        sys.path.append(_py)

from CSXCAD import ContinuousStructure
from openEMS import openEMS

UNIT = {unit}
F_START = {f_start}
F_STOP = {f_stop}
N_FREQ = {n_freq}
F0 = {f0}
FC = {fc}
NR_TS = {nrts}
END_CRITERIA = {endc}
THREADS = {threads}
BOUNDARY = {bc}
N_PORTS = {nports}
FF_FREQS = {ff_freqs}
FF_STEPS = {ff_steps}
FF_PORT = {ff_port}
FF_DIRECTIONS = {ff_dir}
FF_MIRROR = {ff_mir}
MONITORS = {mons}

MESH = {{
    'x': {mx},
    'y': {my},
    'z': {mz},
}}


def build(excite):
    """Costruisce struttura e solver; `excite` e' l'indice (0-based) della porta eccitata."""
    CSX = ContinuousStructure()
    FDTD = openEMS(NrTS=NR_TS, EndCriteria=END_CRITERIA)
    FDTD.SetGaussExcite(F0, FC)
    FDTD.SetBoundaryCond(BOUNDARY)
    FDTD.SetCSX(CSX)
    grid = CSX.GetGrid()
    grid.SetDeltaUnit(UNIT)
    for ax in 'xyz':
        grid.AddLine(ax, MESH[ax])
'''

_TAIL = '''\
    if excite == 0:
        for i, (mname, kind, fr, ax, pos) in enumerate(MONITORS):
            d = CSX.AddDump('mon%d_%s' % (i + 1, kind), dump_type=10 if kind == 'E' else 11,
                            dump_mode=2, file_type=1, frequency=[fr])
            lo = [MESH[a][0] for a in 'xyz']
            hi = [MESH[a][-1] for a in 'xyz']
            if ax != 'vol':
                lo['xyz'.index(ax)] = hi['xyz'.index(ax)] = pos
            d.AddBox(lo, hi)
    nf2ff = None
    if FF_FREQS and excite == FF_PORT:
        kw = {{}}
        if not all(FF_DIRECTIONS):
            kw['directions'] = FF_DIRECTIONS
        if any(FF_MIRROR):
            kw['mirror'] = FF_MIRROR
        nf2ff = FDTD.CreateNF2FFBox(**kw)
    return FDTD, CSX, ports, nf2ff


def farfield(path, port, nf2ff, k):
    """Campo lontano alle frequenze FF_FREQS: salva farfield.npz nella cartella del run."""
    ff = np.array(FF_FREQS)
    port.CalcPort(path, ff)
    p_in = (0.5 * np.real(port.uf_inc * np.conj(port.if_inc))
            - 0.5 * np.real(port.uf_ref * np.conj(port.if_ref)))
    theta = np.arange(0.0, 180.0 + FF_STEPS[0] / 2, FF_STEPS[0])
    phi = np.arange(0.0, 360.0 + FF_STEPS[1] / 2, FF_STEPS[1])
    res = nf2ff.CalcNF2FF(path, ff, theta, phi)
    E = np.array([np.asarray(e) for e in res.E_norm], float)
    np.savez(os.path.join(os.path.dirname(path), 'farfield.npz'), f=ff, theta=theta, phi=phi,
             E=E, Dmax=np.asarray(res.Dmax, float).reshape(-1), Prad=np.asarray(res.Prad, float).reshape(-1),
             P_in=np.asarray(p_in, float).reshape(-1), port=k + 1)


def run_one(k, sim_root, setup_only, verbose):
    path = os.path.join(sim_root, 'exc%d' % (k + 1))
    os.makedirs(path, exist_ok=True)
    FDTD, CSX, ports, nf2ff = build(k)
    CSX.Write2XML(os.path.join(path, 'model.xml'))
    kw = {{'cleanup': True, 'verbose': verbose, 'setup_only': setup_only}}
    if THREADS > 0:
        kw['numThreads'] = THREADS
    FDTD.Run(path, **kw)
    return path, ports, nf2ff


def main():
    ap = argparse.ArgumentParser(description='Simulazione generata da EMStudio')
    ap.add_argument('--sim-path', default='sim')
    ap.add_argument('--excite', type=int, nargs='*', help='porte da eccitare (1-based); default tutte')
    ap.add_argument('--setup-only', action='store_true', help='scrive solo model.xml')
    ap.add_argument('--verbose', type=int, default=3)
    a = ap.parse_args()

    todo = [e - 1 for e in a.excite] if a.excite else list(range(N_PORTS))
    f = np.linspace(F_START, F_STOP, N_FREQ)
    S = np.full((N_FREQ, N_PORTS, N_PORTS), np.nan + 0j)
    z0 = np.full((N_FREQ, N_PORTS), np.nan)
    done = []
    for k in todo:
        print('EMSTUDIO_EXCITE %d/%d' % (k + 1, N_PORTS), flush=True)
        path, ports, nf2ff = run_one(k, a.sim_path, a.setup_only, a.verbose)
        if a.setup_only:
            continue
        for p in ports:
            p.CalcPort(path, f)
        for i in range(N_PORTS):
            S[:, i, k] = ports[i].uf_ref / ports[k].uf_inc
            z0[:, i] = np.real(np.broadcast_to(np.asarray(ports[i].Z_ref), f.shape))
        done.append(k + 1)
        if nf2ff is not None:
            print('EMSTUDIO_FARFIELD', flush=True)
            farfield(path, ports[k], nf2ff, k)
    if not a.setup_only:
        np.savez(os.path.join(a.sim_path, 'sparams.npz'), f=f, S=S, z0=z0)
    with open(os.path.join(a.sim_path, 'run_info.json'), 'w') as fh:
        json.dump({{'excited': done, 'n_ports': N_PORTS, 'setup_only': a.setup_only}}, fh)
    print('EMSTUDIO_DONE', flush=True)


if __name__ == '__main__':
    main()
'''


def _material_code(p: Project) -> list[str]:
    out: list[str] = []
    for m in p.materials:
        v = _pyname(m.name)
        if m.kind == "pec":
            out.append(f"    {v} = CSX.AddMetal({m.name!r})")
        elif m.kind == "sheet":
            f_ref = m.tan_d_freq or p.frequency.center
            out.append(f"    {v} = CSX.AddConductingSheet({m.name!r}, conductivity={_f(m.kappa)}, "
                       f"thickness={_f(m.sheet_thickness(f_ref))})")
        else:
            kap = m.kappa_at(p.frequency.center)
            out.append(f"    {v} = CSX.AddMaterial({m.name!r})")
            out.append(f"    {v}.SetMaterialProperty(epsilon={_f(m.eps_r)}, "
                       f"mue={_f(m.mue_r)}, kappa={_f(kap)})")
    return out


def _primitive_code(p: Project) -> list[str]:
    out: list[str] = []
    order = sorted(range(len(p.primitives)), key=lambda i: _prio(p, i, p.primitives[i]))
    for i in order:
        pr = p.primitives[i]
        v = _pyname(pr.material)
        pri = _prio(p, i, pr)
        out.append(f"    # {i + 1}: {pr.name or pr.kind}")
        if pr.kind == "box":
            out.append(f"    {v}.AddBox({_vec(pr.p1)}, {_vec(pr.p2)}, priority={pri})")
        elif pr.kind == "cylinder":
            out.append(f"    {v}.AddCylinder({_vec(pr.p1)}, {_vec(pr.p2)}, "
                       f"radius={_f(pr.radius)}, priority={pri})")
        elif pr.kind == "sphere":
            out.append(f"    {v}.AddSphere({_vec(pr.center)}, {_f(pr.radius)}, priority={pri})")
        else:
            pts = ", ".join(f"[{_f(q[0])}, {_f(q[1])}]" for q in pr.points)
            out.append(f"    pts = np.array([{pts}]).T")
            n = AXES.index(pr.axis)
            if pr.height > 0:
                out.append(f"    {v}.AddLinPoly(pts, {n}, {_f(pr.elevation)}, "
                           f"{_f(pr.height)}, priority={pri})")
            else:
                out.append(f"    {v}.AddPolygon(pts, {n}, {_f(pr.elevation)}, priority={pri})")
    return out


def _port_code(p: Project, pt: Port, idx: int) -> list[str]:
    exc = f"1 if excite == {idx} else 0"
    if pt.kind == "lumped":
        return [f"    ports.append(FDTD.AddLumpedPort({idx}, {_f(pt.impedance)}, "
                f"{_vec(pt.start)}, {_vec(pt.stop)}, {pt.direction!r}, excite={exc}, priority=200))"]
    if pt.kind == "msl":
        extra = f", Feed_R={_f(pt.feed_r)}" if pt.feed_r else ""
        return [f"    ports.append(FDTD.AddMSLPort({idx}, {_pyname(pt.material)}, "
                f"{_vec(pt.start)}, {_vec(pt.stop)}, {pt.direction!r}, {pt.exc_dir!r}, "
                f"excite={exc}, FeedShift={_f(pt.feed_shift)}, "
                f"MeasPlaneShift={_f(pt.meas_shift)}{extra}, priority=200))"]
    return [f"    ports.append(FDTD.AddRectWaveGuidePort({idx}, {_vec(pt.start)}, "
            f"{_vec(pt.stop)}, {pt.direction!r}, {_f(pt.wg_a)}, {_f(pt.wg_b)}, "
            f"{pt.mode!r}, excite={exc}))"]


def generate_script(p: Project) -> str:
    """Testo dello script di simulazione. Solleva ValueError se il progetto non e' valido."""
    errs = p.validate()
    if errs:
        raise ValueError("progetto non valido:\n  - " + "\n  - ".join(errs))
    p = p.resolved()
    mesh = generate_mesh(p)
    f0, fc = p.excitation.resolve(p.frequency)
    head = _HEAD.format(
        ver=__version__, name=p.name.replace('"', "'"), unit=_f(p.unit),
        f_start=_f(p.frequency.start), f_stop=_f(p.frequency.stop),
        n_freq=int(p.frequency.points), f0=_f(f0), fc=_f(fc), nrts=int(p.sim.max_timesteps),
        endc=_f(p.sim.end_criteria), threads=int(p.sim.threads), bc=repr(list(p.boundary.types)),
        nports=len(p.ports), ff_freqs=repr([float(f) for f in p.farfield.freqs]) if p.farfield.enabled else "[]",
        ff_steps=repr([float(p.farfield.theta_step), float(p.farfield.phi_step)]), ff_port=0,
        mons=repr([(m.name, m.kind, float(m.freq), m.axis, float(m.pos)) for m in p.monitors]),
        ff_dir=repr(_ff_directions(p)[0]), ff_mir=repr(_ff_directions(p)[1]),
        mx=_lines(mesh["x"]), my=_lines(mesh["y"]), mz=_lines(mesh["z"]))
    body = _material_code(p)
    body.append("")
    body += _primitive_code(p)
    body.append("")
    body.append("    ports = []")
    for idx, pt in enumerate(p.sorted_ports()):
        body += _port_code(p, pt, idx)
    return head + "\n".join(body) + "\n" + _TAIL.format()


def summary(p: Project) -> str:
    """Riepilogo testuale (celle, cella minima, passo temporale) per la barra di stato/log."""
    m = generate_mesh(p)
    s = mesh_stats(p, m)
    return (f"MESH {int(s['nx'])} x {int(s['ny'])} x {int(s['nz'])} = {s['cells'] / 1e6:.2f} Mcelle"
            f"  CELLA MIN {s['min_cell']:.4g}  DT {s['dt_courant'] * 1e12:.2f} ps")
