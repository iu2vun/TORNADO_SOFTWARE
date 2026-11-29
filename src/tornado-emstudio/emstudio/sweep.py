"""Sweep parametrici e ottimizzazione: ogni punto e' una simulazione completa.

Una *metrica* riduce (f, S) a un numero (es. il massimo di |S11| in banda, in dB); un
*obiettivo* dice se minimizzarla, massimizzarla o portarla a un valore. Lo sweep scorre una
griglia di valori; l'ottimizzatore (Nelder-Mead con limiti) cerca il minimo del costo.
Il motore e' indipendente dal solutore: lavora su un `evaluator(params) -> (f, S)`.
"""
from __future__ import annotations

import csv
import itertools
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from .model import Project
from .runner import DONE, Run, Runner, prepare_run


class StudyStopped(Exception):
    pass


# ---------------------------------------------------------------- metriche e obiettivo
def _db(x: np.ndarray) -> np.ndarray:
    return 20 * np.log10(np.maximum(np.abs(x), 1e-12))


def _band(f: np.ndarray, f1: float, f2: float) -> np.ndarray:
    m = (f >= min(f1, f2) * (1 - 1e-12)) & (f <= max(f1, f2) * (1 + 1e-12))
    if not m.any():
        raise ValueError(f"nessun punto di frequenza in {f1 / 1e9:g}-{f2 / 1e9:g} GHz")
    return m


def _col(S: np.ndarray, i: int, j: int) -> np.ndarray:
    if S.shape[1] <= max(i, j):
        raise ValueError(f"la metrica richiede S{i + 1}{j + 1}, ma il progetto ha {S.shape[1]} porte")
    v = S[:, i, j]
    if np.isnan(v).any():
        raise ValueError(f"S{i + 1}{j + 1} non calcolato (porta non eccitata)")
    return v


def m_s11max(f, S, f1, f2):
    return float(_db(_col(S, 0, 0))[_band(f, f1, f2)].max())


def m_s11min(f, S, f1, f2):
    return float(_db(_col(S, 0, 0))[_band(f, f1, f2)].min())


def m_s21min(f, S, f1, f2):
    return float(_db(_col(S, 1, 0))[_band(f, f1, f2)].min())


def m_s21max(f, S, f1, f2):
    return float(_db(_col(S, 1, 0))[_band(f, f1, f2)].max())


def m_s11at(f, S, f0):
    return float(np.interp(f0, f, _db(_col(S, 0, 0))))


def m_s21at(f, S, f0):
    return float(np.interp(f0, f, _db(_col(S, 1, 0))))


def m_fres(f, S, f1=None, f2=None):
    """Frequenza (GHz) del minimo di |S11| nella banda indicata (default: tutta)."""
    m = _band(f, f1, f2) if f1 is not None else np.ones(len(f), bool)
    d = _db(_col(S, 0, 0))
    return float(f[m][int(np.argmin(d[m]))] / 1e9)


def m_bw(f, S, thr=-10.0):
    """Larghezza (GHz) della banda contigua attorno al minimo di |S11| con |S11| < thr dB."""
    d = _db(_col(S, 0, 0))
    k = int(np.argmin(d))
    if d[k] >= thr:
        return 0.0
    a = b = k
    while a > 0 and d[a - 1] < thr:
        a -= 1
    while b < len(f) - 1 and d[b + 1] < thr:
        b += 1
    return float((f[b] - f[a]) / 1e9)


def m_combk(f, S, f0):
    """K di due risonatori combline (modello `filtri.geometria.modello_k`); si eccita la sola porta 1 e
    si assume la struttura simmetrica (S22 = S11, S12 = S21)."""
    from .filtri.estrazione import k_da_ammettenze
    s11, s21 = _col(S, 0, 0), _col(S, 1, 0)
    S2 = np.zeros((len(f), 2, 2), complex)
    S2[:, 0, 0] = S2[:, 1, 1] = s11
    S2[:, 0, 1] = S2[:, 1, 0] = s21
    return k_da_ammettenze(np.asarray(f), S2, f0).k


def m_combqex(f, S, f0):
    """Qex del modello `filtri.geometria.modello_qex`: serve eccitare le porte 1 e 2."""
    from .filtri.estrazione import qex_con_accordo
    S2 = np.zeros((len(f), 2, 2), complex)
    S2[:, 0, 0], S2[:, 1, 0], S2[:, 1, 1] = _col(S, 0, 0), _col(S, 1, 0), _col(S, 1, 1)
    S2[:, 0, 1] = S2[:, 1, 0]
    return qex_con_accordo(np.asarray(f), S2, f0)[0]


# porte da eccitare per metrica (default: la sola porta 1)
METRIC_EXCITE: dict[str, list[int]] = {"COMBQEX": [1, 2]}

# nome -> (funzione, numero di argomenti, unita' degli argomenti: frequenze in GHz)
METRICS: dict[str, tuple[Callable, tuple[int, int], tuple[bool, ...]]] = {
    "S11MAX": (m_s11max, (2, 2), (True, True)), "S11MIN": (m_s11min, (2, 2), (True, True)),
    "S21MIN": (m_s21min, (2, 2), (True, True)), "S21MAX": (m_s21max, (2, 2), (True, True)),
    "S11AT": (m_s11at, (1, 1), (True,)), "S21AT": (m_s21at, (1, 1), (True,)),
    "FRES": (m_fres, (0, 2), (True, True)), "BW": (m_bw, (0, 1), (False,)),
    "COMBK": (m_combk, (1, 1), (True,)), "COMBQEX": (m_combqex, (1, 1), (True,)),
}


@dataclass
class Goal:
    metric: str
    args: list[float] = field(default_factory=list)   # frequenze in GHz (come scritte dall'utente)
    mode: str = "MIN"                                 # MIN | MAX | TARGET
    target: float = 0.0

    def value(self, f: np.ndarray, S: np.ndarray) -> float:
        fn, _n, is_f = METRICS[self.metric]
        a = [x * 1e9 if fr else x for x, fr in zip(self.args, is_f)]
        return fn(np.asarray(f), np.asarray(S), *a)

    def cost(self, v: float) -> float:
        if self.mode == "MAX":
            return -v
        if self.mode == "TARGET":
            return abs(v - self.target)
        return v

    @property
    def unit(self) -> str:
        if self.metric in ("COMBK", "COMBQEX"):
            return ""
        return "GHZ" if self.metric in ("FRES", "BW") else "DB"

    def describe(self) -> str:
        a = " ".join(f"{x:g}" for x in self.args)
        tail = {"MIN": "MINIMIZZA", "MAX": "MASSIMIZZA", "TARGET": f"OBIETTIVO {self.target:g}"}[self.mode]
        return f"{self.metric} {a} {tail}".replace("  ", " ")


def parse_goal(tokens: list[str]) -> Goal:
    """`S11MAX 2.3 2.5 [MIN|MAX|TARGET x]`. ValueError con la sintassi se non va."""
    if not tokens or tokens[0].upper() not in METRICS:
        raise ValueError("obiettivo: " + " | ".join(sorted(METRICS)) + " [args GHz] [MIN|MAX|TARGET x]")
    name = tokens[0].upper()
    _fn, (lo, hi), _fr = METRICS[name]
    rest = tokens[1:]
    nums: list[float] = []
    while rest and len(nums) < hi:
        try:
            nums.append(float(rest[0].replace(",", ".")))
        except ValueError:
            break
        rest = rest[1:]
    if len(nums) < lo:
        raise ValueError(f"{name} richiede {lo} argomenti")
    g = Goal(name, nums)
    if rest:
        mode = rest[0].upper()
        if mode not in ("MIN", "MAX", "TARGET"):
            raise ValueError(f"modo {rest[0]!r} sconosciuto (MIN, MAX, TARGET x)")
        g.mode = mode
        if mode == "TARGET":
            if len(rest) < 2:
                raise ValueError("TARGET richiede il valore")
            g.target = float(rest[1].replace(",", "."))
    elif name == "S21MIN":
        g.mode = "MAX"                    # S21 minimo in banda passante: lo si vuole il piu' alto
    return g


# ---------------------------------------------------------------- risultati
@dataclass
class Point:
    params: dict[str, float]
    value: float
    cost: float
    run: str = ""
    error: str = ""


@dataclass
class StudyResult:
    kind: str
    goal: Goal
    points: list[Point] = field(default_factory=list)
    best: Point | None = None
    stopped: bool = False
    elapsed: float = 0.0

    def add(self, pt: Point) -> None:
        self.points.append(pt)
        if not pt.error and (self.best is None or pt.cost < self.best.cost):
            self.best = pt

    def save_csv(self, path: str) -> None:
        names = list(self.points[0].params) if self.points else []
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh, delimiter=";")
            w.writerow(names + ["valore", "costo", "run", "errore"])
            for p in self.points:
                w.writerow([f"{p.params[n]:.6g}" for n in names]
                           + [f"{p.value:.6g}", f"{p.cost:.6g}", p.run, p.error])


Evaluator = Callable[[dict[str, float]], tuple[np.ndarray, np.ndarray, str]]


class _Ctl:
    def __init__(self) -> None:
        self.stop = threading.Event()

    def check(self) -> None:
        if self.stop.is_set():
            raise StudyStopped()


def _eval_point(ev: Evaluator, params: dict[str, float], goal: Goal) -> Point:
    try:
        f, S, run = ev(params)
        v = goal.value(f, S)
        return Point(dict(params), v, goal.cost(v), run)
    except StudyStopped:
        raise
    except Exception as e:  # noqa: BLE001  (un punto fallito non ferma lo studio)
        return Point(dict(params), float("nan"), float("inf"), "", str(e) or type(e).__name__)


def run_sweep(ev: Evaluator, axes: dict[str, list[float]], goal: Goal,
              on_point: Callable[[int, int, Point], None] | None = None,
              ctl: _Ctl | None = None) -> StudyResult:
    """Prodotto cartesiano dei valori di `axes`."""
    ctl = ctl or _Ctl()
    res = StudyResult("SWEEP", goal)
    names = list(axes)
    combos = list(itertools.product(*[axes[n] for n in names]))
    t0 = time.time()
    try:
        for i, c in enumerate(combos, 1):
            ctl.check()
            pt = _eval_point(ev, dict(zip(names, c)), goal)
            res.add(pt)
            if on_point:
                on_point(i, len(combos), pt)
    except StudyStopped:
        res.stopped = True
    res.elapsed = time.time() - t0
    return res


def run_optimize(ev: Evaluator, names: list[str], x0: list[float], bounds: list[tuple[float, float]],
                 goal: Goal, max_evals: int = 20, on_point: Callable[[int, int, Point], None] | None = None,
                 ctl: _Ctl | None = None) -> StudyResult:
    """Nelder-Mead con limiti sui parametri (lavora in coordinate normalizzate 0..1)."""
    from scipy.optimize import minimize

    ctl = ctl or _Ctl()
    res = StudyResult("OTTIMIZZA", goal)
    lo = np.array([b[0] for b in bounds], float)
    hi = np.array([b[1] for b in bounds], float)
    span = np.where(hi > lo, hi - lo, 1.0)
    cache: dict[tuple, float] = {}
    n = [0]

    def f_cost(u: np.ndarray) -> float:
        x = lo + np.clip(u, 0, 1) * span
        key = tuple(np.round(x, 9))
        if key in cache:
            return cache[key]
        ctl.check()
        n[0] += 1
        pt = _eval_point(ev, dict(zip(names, map(float, x))), goal)
        res.add(pt)
        if on_point:
            on_point(n[0], max_evals, pt)
        cache[key] = pt.cost
        return pt.cost

    u0 = np.clip((np.array(x0, float) - lo) / span, 0.0, 1.0)
    t0 = time.time()
    try:
        minimize(f_cost, u0, method="Nelder-Mead",
                 bounds=[(0.0, 1.0)] * len(names),
                 options={"maxfev": max_evals, "xatol": 1e-3, "fatol": 1e-4, "initial_simplex":
                          _simplex(u0, 0.15)})
    except StudyStopped:
        res.stopped = True
    res.elapsed = time.time() - t0
    return res


def _simplex(u0: np.ndarray, step: float) -> np.ndarray:
    """Simplesso iniziale: il punto di partenza piu' un passo per parametro (verso l'interno)."""
    pts = [u0.copy()]
    for i in range(len(u0)):
        p = u0.copy()
        p[i] = p[i] + step if p[i] + step <= 1.0 else p[i] - step
        pts.append(p)
    return np.array(pts)


# ---------------------------------------------------------------- valutatore con il Runner
class RunEvaluator:
    """Esegue una simulazione completa per ogni punto (cartella run propria)."""

    def __init__(self, project: Project, runs_root: str, python: str | None = None,
                 script_override: str | None = None, ctl: _Ctl | None = None) -> None:
        self.project, self.runs_root, self.python = project, runs_root, python
        self.script_override = script_override
        self.ctl = ctl or _Ctl()
        self.excite = [1]            # S11 e S21 si ottengono eccitando solo la porta 1
        self.runner: Runner | None = None

    def stop(self) -> None:
        self.ctl.stop.set()
        if self.runner is not None:
            self.runner.stop()

    def __call__(self, params: dict[str, float]):
        self.ctl.check()
        proj = self.project.resolved(params)
        run: Run = prepare_run(proj, self.runs_root)
        if self.script_override is not None:
            with open(os.path.join(run.path, "simula.py"), "w", encoding="utf-8") as fh:
                fh.write(self.script_override)
        extra = ["--excite"] + [str(e) for e in self.excite] if self.excite else []
        self.runner = Runner(python=self.python, extra_args=extra if self.script_override is None else [])
        self.runner.start(run)
        self.runner.wait()
        self.ctl.check()
        if run.state != DONE:
            raise RuntimeError(f"run {os.path.basename(run.path)}: {run.message or run.state}")
        r = run.results()
        if r is None:
            raise RuntimeError("il run non ha prodotto risultati")
        return r[0], r[1], run.path


class StudyThread:
    """Esegue sweep o ottimizzazione in un thread, con arresto e callback."""

    def __init__(self, target: Callable[[_Ctl], StudyResult], on_done: Callable[[StudyResult | Exception], None],
                 evaluator: RunEvaluator | None = None) -> None:
        self.ctl = evaluator.ctl if evaluator is not None else _Ctl()
        self.evaluator = evaluator
        self._target, self._on_done = target, on_done
        self._t = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._t.start()

    def stop(self) -> None:
        self.ctl.stop.set()
        if self.evaluator is not None:
            self.evaluator.stop()

    @property
    def alive(self) -> bool:
        return self._t.is_alive()

    def join(self, timeout: float | None = None) -> None:
        self._t.join(timeout)

    def _run(self) -> None:
        try:
            self._on_done(self._target(self.ctl))
        except Exception as e:  # noqa: BLE001
            self._on_done(e)
