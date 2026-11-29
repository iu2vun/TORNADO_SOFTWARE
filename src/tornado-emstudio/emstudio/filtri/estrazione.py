"""Estrazione di K, Qex e Qu da S-parametri e curve di progetto (fit del secondo grado).

Formule (Swanson pag. 32, 41, 52, 69):
  K    = (f_hi^2 - f_lo^2) / (f_hi^2 + f_lo^2)     due risonatori uguali, picchi di |S21|
  Qex  = pi f tau / 2                               ritardo di gruppo in riflessione a risonanza
  Qu   = (w tau / 2) A / (A - 1), A = 10^(IL/20)    risonatore debolmente accoppiato, S21
  curva: parametro = a + b y + c y^2                y = K oppure Qex misurato
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field

import numpy as np
from scipy.interpolate import CubicSpline
from scipy.optimize import brentq

from .circuito import gamma_condensatore, riduci_porte, ritardo_gruppo


def _picchi(y: np.ndarray) -> list[int]:
    return [i for i in range(1, len(y) - 1) if y[i] > y[i - 1] and y[i] >= y[i + 1]]


def _parabola(f: np.ndarray, y: np.ndarray, i: int) -> tuple[float, float]:
    """Massimo interpolato (f, y) attorno all'indice i."""
    if i <= 0 or i >= len(y) - 1:
        return float(f[i]), float(y[i])
    y0, y1, y2 = y[i - 1], y[i], y[i + 1]
    d = y0 - 2 * y1 + y2
    if d == 0:
        return float(f[i]), float(y1)
    dx = 0.5 * (y0 - y2) / d
    return float(f[i] + dx * (f[i + 1] - f[i])), float(y1 - 0.25 * (y0 - y2) * dx)


@dataclass
class EsitoK:
    k: float
    f_lo: float
    f_hi: float
    profondita_db: float              # distanza picco-minimo centrale (>= ~30 dB = accoppiamento debole)


def k_da_picchi(f: np.ndarray, s21: np.ndarray) -> EsitoK:
    """K dai due picchi piu' alti di |S21| (due risonatori sincroni debolmente accoppiati alle porte)."""
    f = np.asarray(f, float)
    m = np.abs(s21)
    pk = sorted(_picchi(m), key=lambda i: m[i], reverse=True)[:2]
    if len(pk) < 2:
        raise ValueError("servono due picchi di |S21|: restringere la banda o accoppiare meno le porte")
    (f1, m1), (f2, m2) = sorted(_parabola(f, m, i) for i in pk)
    lo, hi = sorted(pk)
    minimo = float(m[lo:hi + 1].min())
    prof = 20 * math.log10(min(m1, m2) / max(minimo, 1e-12))
    return EsitoK((f2 ** 2 - f1 ** 2) / (f2 ** 2 + f1 ** 2), f1, f2, prof)


def s_a_y(S: np.ndarray, z0: float = 50.0) -> np.ndarray:
    """Matrice di ammettenza (nf, n, n) da S con riferimento z0 uguale su tutte le porte."""
    n = S.shape[1]
    eye = np.eye(n)[None]
    return (eye - S) @ np.linalg.inv(eye + S) / z0


@dataclass
class EsitoKY:
    k: float
    f_pari: float
    f_dispari: float
    c_accordo: float                  # F, uguale sulle due porte (struttura simmetrica)


def _radici(f: np.ndarray, b: np.ndarray) -> list[float]:
    sp = CubicSpline(f, b)
    r = []
    for i in range(len(f) - 1):
        if b[i] == 0:
            r.append(float(f[i]))
        elif b[i] * b[i + 1] < 0:
            r.append(float(brentq(sp, f[i], f[i + 1], xtol=1e-3)))
    return r


def k_da_ammettenze(f: np.ndarray, S2: np.ndarray, f0: float, z0: float = 50.0,
                    c_max: float = 10e-12) -> EsitoKY:
    """K di due risonatori uguali da S 2x2 misurata (o simulata) con porte concentrate sul gap.

    Si passa a Y; con condensatori C uguali sulle due porte i modi sono le radici di
    Im(Y11 +- Y12) + w C = 0 (pari / dispari). C si sceglie perche' la media geometrica dei due
    modi sia f0 (accordo sincrono, come nel metodo di Swanson); K = (fo^2 - fe^2)/(fo^2 + fe^2).
    Struttura simmetrica ma non per forza la mesh: si usa la media di Y11 e Y22."""
    f = np.asarray(f, float)
    y = s_a_y(S2, z0)
    ym = 0.5 * (y[:, 0, 0] + y[:, 1, 1])
    be = np.imag(ym + y[:, 0, 1])
    bo = np.imag(ym - y[:, 0, 1])
    w = 2 * np.pi * f

    def modi(c):
        re = _radici(f, be + w * c)
        ro = _radici(f, bo + w * c)
        if not re or not ro:
            raise ValueError("modo non trovato nella banda simulata")
        fe = min(re, key=lambda x: abs(x - f0))
        fo = min(ro, key=lambda x: abs(x - f0))
        return fe, fo

    def err(c):
        fe, fo = modi(c)
        return math.sqrt(fe * fo) - f0

    # la media dei due modi scende al crescere di C: cerca un intervallo con cambio di segno
    pos = c_max * np.logspace(-5, 0, 31)
    cs = np.concatenate([-pos[::-1], [0.0], pos])
    vals = []
    for c in cs:
        try:
            vals.append(err(c))
        except ValueError:
            vals.append(np.nan)
    c_ok = None
    ordine = sorted(range(len(cs) - 1), key=lambda i: abs(0.5 * (cs[i] + cs[i + 1])))   # prima i C piccoli
    for i in ordine:
        if np.isfinite(vals[i]) and np.isfinite(vals[i + 1]) and vals[i] * vals[i + 1] <= 0:
            c_ok = brentq(err, cs[i], cs[i + 1], xtol=1e-17)
            break
    if c_ok is None:
        raise ValueError("impossibile accordare i risonatori a f0 con i condensatori ammessi")
    fe, fo = modi(c_ok)
    return EsitoKY((fo ** 2 - fe ** 2) / (fo ** 2 + fe ** 2), fe, fo, float(c_ok))


def qex_da_ritardo(f: np.ndarray, s11: np.ndarray, f_min: float | None = None,
                   f_max: float | None = None) -> tuple[float, float]:
    """(Qex, f_ris): massimo del ritardo di gruppo di S11 (eventualmente in una finestra)."""
    f = np.asarray(f, float)
    tau = ritardo_gruppo(f, s11)
    ok = np.ones(len(f), bool)
    if f_min is not None:
        ok &= f >= f_min
    if f_max is not None:
        ok &= f <= f_max
    idx = np.where(ok)[0]
    if len(idx) < 3:
        raise ValueError("finestra di frequenza troppo stretta")
    i = idx[int(np.argmax(tau[idx]))]
    fr, tm = _parabola(f, tau, i)
    return math.pi * fr * tm / 2.0, fr


def qex_con_accordo(f: np.ndarray, S: np.ndarray, f0: float, porta_accordo: int = 1,
                    porta_presa: int = 0, c_max: float = 10e-12) -> tuple[float, float]:
    """Qex di un risonatore con presa, dopo aver accordato la risonanza a f0 con un condensatore
    sulla porta di accordo (come la vite). Ritorna (Qex, C_accordo in F)."""
    f = np.asarray(f, float)

    def ridotta(c):
        return riduci_porte(S, [porta_presa], {porta_accordo: gamma_condensatore(f, c)})[:, 0, 0]

    def err(c):
        try:
            q, fr = qex_da_ritardo(f, ridotta(c))
        except Exception:                                  # noqa: BLE001
            return float("nan")
        if fr <= f[0] + 0.01 * (f[-1] - f[0]) or fr >= f[-1] - 0.01 * (f[-1] - f[0]):
            return float("nan")                            # picco sul bordo della banda: non e' una risonanza
        return fr - f0

    # la risonanza scende al crescere di C: scansione logaritmica dei due segni, poi bisezione
    pos = c_max * np.logspace(-5, 0, 41)
    cs = np.concatenate([-pos[::-1], [0.0], pos])
    es = [err(c) for c in cs]
    for (c1, e1), (c2, e2) in zip(zip(cs[:-1], es[:-1]), zip(cs[1:], es[1:])):
        if np.isfinite(e1) and np.isfinite(e2) and e1 * e2 <= 0:
            c = brentq(err, c1, c2, xtol=1e-17) if e1 * e2 < 0 else (c1 if e1 == 0 else c2)
            return qex_da_ritardo(f, ridotta(c))[0], c
    raise ValueError("risonanza non portabile a f0 con i condensatori ammessi")


def qu_da_s21(f: np.ndarray, s21: np.ndarray) -> tuple[float, float]:
    """(Qu, f_picco) di un risonatore debolmente accoppiato a due porte."""
    f = np.asarray(f, float)
    m = np.abs(s21)
    i = int(np.argmax(m))
    fp, mp = _parabola(f, m, i)
    tau = ritardo_gruppo(f, s21)[i]
    a = 1.0 / mp
    if a <= 1.0:
        raise ValueError("|S21| >= 1: dati non fisici")
    return 2 * math.pi * fp * tau / 2.0 * a / (a - 1.0), fp


# ---------------------------------------------------------------- curve di progetto
@dataclass
class CurvaProgetto:
    """Curva `parametro = a + b y + c y^2` costruita da poche simulazioni (4-5 punti bastano)."""
    nome: str                          # es. "K(iris)" o "Qex(presa)"
    parametro: str                     # es. "iris_w" (mm)
    grandezza: str                     # "K" o "Qex"
    xs: list[float] = field(default_factory=list)      # valori del parametro simulati
    ys: list[float] = field(default_factory=list)      # K o Qex misurati
    coef: list[float] = field(default_factory=list)    # a, b, c

    def aggiungi(self, x: float, y: float) -> None:
        self.xs.append(float(x))
        self.ys.append(float(y))
        self.coef = []

    def adatta(self) -> list[float]:
        if len(self.xs) < 3:
            raise ValueError("servono almeno 3 punti per il fit del secondo grado")
        c = np.polyfit(self.ys, self.xs, 2)               # parametro in funzione di y
        self.coef = [float(c[2]), float(c[1]), float(c[0])]
        return self.coef

    def valore(self, y: float, estrapola: bool = False) -> float:
        """Valore del parametro che da' la grandezza `y`. Fuori dai punti simulati e' un'estrapolazione:
        rifiutata se `estrapola` e' falso (oltre il 5% del campo)."""
        if not self.coef:
            self.adatta()
        lo, hi = min(self.ys), max(self.ys)
        marg = 0.05 * (hi - lo)
        if not estrapola and not (lo - marg <= y <= hi + marg):
            raise ValueError(f"{self.nome}: {self.grandezza}={y:.5g} fuori dal campo simulato "
                             f"({lo:.5g} .. {hi:.5g}); aggiungere punti")
        if len(self.xs) >= 4 and min(self.ys) > 0:
            # interpolazione monotona (PCHIP) in ascissa logaritmica sui punti simulati: segue le curve
            # K(iride) e Qex(presa), che sono leggi di potenza, meglio del polinomio di secondo grado
            from scipy.interpolate import PchipInterpolator
            o = np.argsort(self.ys)
            ly, xx = np.log(np.asarray(self.ys)[o]), np.asarray(self.xs)[o]
            if np.all(np.diff(ly) > 0) and (np.all(np.diff(xx) > 0) or np.all(np.diff(xx) < 0)):
                return float(PchipInterpolator(ly, xx)(math.log(y), extrapolate=True))
        a, b, c = self.coef
        return a + b * y + c * y * y

    def residuo_max(self) -> float:
        """Massimo scarto del fit sui punti (unita' del parametro)."""
        if not self.coef:
            self.adatta()
        a, b, c = self.coef
        return max(abs(a + b * y + c * y * y - x) for x, y in zip(self.xs, self.ys))

    def to_json(self) -> str:
        return json.dumps(self.__dict__, indent=1)

    @classmethod
    def from_json(cls, s: str) -> "CurvaProgetto":
        return cls(**json.loads(s))
