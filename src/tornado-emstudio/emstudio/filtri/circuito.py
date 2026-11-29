"""Modello circuitale a linee distribuite di un filtro combline e port tuning equal-ripple.

Il combline e' un insieme di N linee TEM in aria chiuse in corto a un estremo e caricate da un
condensatore all'altro (vite di accordo). Con dielettrico omogeneo tutti i modi hanno la stessa
velocita': l'ammettenza vista agli estremi liberi e'

    Y(f) = Yc * coth(gamma*l) + j w diag(C) + diag(G_porte)

con Yc la matrice di ammettenza caratteristica (tridiagonale: Yc_ii = yg_i + ym_(i-1) + ym_i,
Yc_i,i+1 = -ym_i; moltiplicata per 1 + j/(2 Qu) con perdite) e gamma*l = theta (1/(2 Qu) + j),
theta = theta0 f/f0. Qu e' il Qc della linea: coincide col Qu del risonatore a qualsiasi lunghezza. Le porte sono prese sul
primo e sull'ultimo risonatore a distanza elettrica `tap` dal corto: il rapporto di tensione e'
sin(theta_tap)/sin(theta), quindi la conduttanza vista in cima e' n^2/Z0.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import numpy as np
from scipy.optimize import brentq, minimize

from .sintesi import Progetto


# ---------------------------------------------------------------- modello
@dataclass
class Combline:
    f0: float
    theta0: float                     # gradi, lunghezza elettrica dei risonatori a f0
    yg: list[float]                   # ammettenza verso massa di ogni risonatore (S)
    ym: list[float]                   # ammettenza mutua tra risonatori adiacenti (S), N-1 valori
    cl: list[float]                   # condensatori di carico (F)
    tap_in: float                     # gradi dal corto
    tap_out: float
    qu: float | None = None
    z0: float = 50.0

    @property
    def n(self) -> int:
        return len(self.cl)

    def yc(self) -> np.ndarray:
        n = self.n
        m = np.zeros((n, n))
        for i in range(n):
            m[i, i] = self.yg[i] + (self.ym[i - 1] if i > 0 else 0.0) + (self.ym[i] if i < n - 1 else 0.0)
        for i in range(n - 1):
            m[i, i + 1] = m[i + 1, i] = -self.ym[i]
        return m

    def _ammettenza(self, f: np.ndarray, carica_uscita: bool) -> tuple[np.ndarray, float, np.ndarray, np.ndarray]:
        f = np.atleast_1d(np.asarray(f, float))
        th = math.radians(self.theta0) * f / self.f0
        d = 1.0 / (2.0 * self.qu) if self.qu else 0.0
        gam = th * (1j + d)
        # linea con perdite: gamma = alpha + j beta e Yc complessa (1 + j alpha/beta);
        # senza il secondo termine il Qu del risonatore dipenderebbe dalla lunghezza elettrica
        coth = (1.0 + 1j * d) / np.tanh(gam)
        w = 2 * np.pi * f
        y = coth[:, None, None] * self.yc()[None]
        idx = np.arange(self.n)
        y[:, idx, idx] += 1j * w[:, None] * np.array(self.cl)[None]
        n1 = np.sin(math.radians(self.tap_in) * f / self.f0) / np.sin(th)
        n2 = np.sin(math.radians(self.tap_out) * f / self.f0) / np.sin(th)
        y[:, 0, 0] += n1 ** 2 / self.z0
        if carica_uscita:
            y[:, -1, -1] += n2 ** 2 / self.z0
        return y, 0.0, n1, n2

    def sparam(self, f) -> tuple[np.ndarray, np.ndarray]:
        """(S11, S21) alle frequenze `f` (Hz), entrambe le porte caricate."""
        f = np.atleast_1d(np.asarray(f, float))
        y, _, n1, n2 = self._ammettenza(f, True)
        e = np.zeros((len(f), self.n, 1), complex)
        e[:, 0, 0] = 1.0
        x = np.linalg.solve(y, e)[:, :, 0]
        s11 = 2 * n1 ** 2 * x[:, 0] / self.z0 - 1
        s21 = 2 * n1 * n2 * x[:, -1] / self.z0
        return s11, s21

    def sparam_nporte(self, f, z0_accordo: float | None = None) -> np.ndarray:
        """Matrice S (nf, N+2, N+2) con porte [ingresso, uscita, accordo_1..accordo_N].

        Le porte di accordo stanno in cima a ogni risonatore (come i gap con porta concentrata del
        modello EM). Serve per provare il port tuning senza un solutore EM."""
        f = np.atleast_1d(np.asarray(f, float))
        n = self.n
        c0 = replace(self, tap_in=self.tap_in, tap_out=self.tap_out)
        y, _, n1, n2 = c0._ammettenza(f, False)
        y[:, 0, 0] -= n1 ** 2 / self.z0           # tolta la conduttanza di ingresso (ora e' una porta)
        a = np.zeros((len(f), n, n + 2), complex)
        a[:, 0, 0] = n1
        a[:, n - 1, 1] = n2
        for k in range(n):
            a[:, k, 2 + k] = 1.0
        z = np.swapaxes(a, 1, 2) @ np.linalg.solve(y, a)
        zr = z0_accordo or self.z0
        zref = np.diag([self.z0, self.z0] + [zr] * n)
        eye = np.eye(n + 2)[None]
        return (z - zref[None]) @ np.linalg.inv(z + zref[None])

    def s11_ingresso(self, f) -> np.ndarray:
        """S11 con la sola porta d'ingresso (uscita aperta): serve per Qex."""
        f = np.atleast_1d(np.asarray(f, float))
        y, _, n1, _ = self._ammettenza(f, False)
        e = np.zeros((len(f), self.n, 1), complex)
        e[:, 0, 0] = 1.0
        x = np.linalg.solve(y, e)[:, :, 0]
        return 2 * n1 ** 2 * x[:, 0] / self.z0 - 1


def ritardo_gruppo(f: np.ndarray, s: np.ndarray) -> np.ndarray:
    """Ritardo di gruppo (s) dalla fase di un parametro S."""
    ph = np.unwrap(np.angle(s))
    return -np.gradient(ph, 2 * np.pi * np.asarray(f, float))


def perdita_ritorno_db(s11: np.ndarray) -> np.ndarray:
    return -20 * np.log10(np.maximum(np.abs(s11), 1e-12))


# ---------------------------------------------------------------- progetto iniziale
def _k_coppia(yt: float, ym: float, theta0: float, f0: float) -> float:
    """K tra due risonatori uguali (ammettenza diagonale yt, mutua ym, stesso condensatore)."""
    th0 = math.radians(theta0)
    w0 = 2 * math.pi * f0
    c = yt / math.tan(th0) / w0

    def modo(y):
        g = lambda f: 2 * math.pi * f * c - y / math.tan(th0 * f / f0)
        return brentq(g, 0.5 * f0, 1.5 * f0 if th0 * 1.5 < math.pi / 2 else f0 * (math.pi / 2 / th0) * 0.999)

    fe, fo = modo(yt - ym), modo(yt + ym)
    return (fo ** 2 - fe ** 2) / (fo ** 2 + fe ** 2)


def ym_da_k(k: float, yt: float, theta0: float, f0: float) -> float:
    """Ammettenza mutua che da' il coefficiente K con risonatori di ammettenza totale yt."""
    return brentq(lambda ym: _k_coppia(yt, ym, theta0, f0) - k, 1e-6 * yt, 0.6 * yt)


def qex_numerico(c: Combline, df_rel: float = 2e-4) -> tuple[float, float]:
    """(Qex, f_ris) dal ritardo di gruppo di S11 in ingresso: Qex = pi f tau / 2."""
    f = np.linspace(c.f0 * (1 - 0.05), c.f0 * (1 + 0.05), 4001)
    s = c.s11_ingresso(f)
    tau = ritardo_gruppo(f, s)
    i = int(np.argmax(tau))
    return math.pi * f[i] * tau[i] / 2.0, float(f[i])


def tap_da_qex(qex_obiettivo: float, yt: float, theta0: float, f0: float) -> float:
    """Posizione della presa (gradi dal corto) per un singolo risonatore con Qex dato.
    Qex e' definito senza perdite: si risolve sul modello ideale."""
    th0 = math.radians(theta0)
    cl = yt / math.tan(th0) / (2 * math.pi * f0)

    def q(tap):
        c = Combline(f0, theta0, [yt], [], [cl], tap, tap, None)
        return qex_numerico(c)[0] - qex_obiettivo
    return brentq(q, 0.2, theta0 * 0.98, xtol=1e-6)


def progetta_circuito(pr: Progetto, theta0: float = 50.0, z_ris: float = 77.0,
                      qu: float | None = None) -> Combline:
    """Circuito iniziale dal progetto K&Q: risonatori di impedenza `z_ris`, lunghezza `theta0`."""
    yt = 1.0 / z_ris
    th0 = math.radians(theta0)
    f0, n = pr.f0, pr.n
    ym = [ym_da_k(k, yt, theta0, f0) for k in pr.k]
    yg = []
    for i in range(n):
        s = (ym[i - 1] if i > 0 else 0.0) + (ym[i] if i < n - 1 else 0.0)
        yg.append(yt - s)
    if min(yg) <= 0:
        raise ValueError("accoppiamenti troppo forti per l'impedenza scelta: aumentare z_ris o ridurre N")
    cl0 = yt / math.tan(th0) / (2 * math.pi * f0)
    tap = tap_da_qex(pr.qex, yt, theta0, f0)
    return Combline(f0, theta0, yg, ym, [cl0] * n, tap, tap, qu)


# ---------------------------------------------------------------- equal-ripple
def _simmetrico(n: int) -> tuple[list[int], list[int]]:
    """Indici (risonatori, accoppiamenti) indipendenti con simmetria speculare."""
    return list(range((n + 1) // 2)), list(range(n // 2))


def _impacchetta(c: Combline) -> np.ndarray:
    ir, ik = _simmetrico(c.n)
    cl0 = c.cl[0]
    return np.array([c.cl[i] / cl0 for i in ir] + [c.ym[i] / c.ym[0] for i in ik] + [c.tap_in])


def _scompatta(c: Combline, x: np.ndarray, cl_ref: float, ym_ref: float, yt_diag: list[float]) -> Combline:
    n = c.n
    ir, ik = _simmetrico(n)
    clv = [0.0] * n
    for j, i in enumerate(ir):
        clv[i] = clv[n - 1 - i] = x[j] * cl_ref
    ymv = [0.0] * (n - 1)
    for j, i in enumerate(ik):
        ymv[i] = ymv[n - 2 - i] = x[len(ir) + j] * ym_ref
    tap = x[-1]
    # yg si adegua per mantenere costante l'ammettenza diagonale totale di ogni risonatore
    ygv = []
    for i in range(n):
        s = (ymv[i - 1] if i > 0 else 0.0) + (ymv[i] if i < n - 1 else 0.0)
        ygv.append(yt_diag[i] - s)
    return replace(c, cl=clv, ym=ymv, yg=ygv, tap_in=tap, tap_out=tap)


@dataclass
class EsitoEqr:
    circuito: Combline
    rl_db: float                      # RL minima in banda ottenuta
    ripple_picchi: int
    iterazioni: int


def _punti_stop(n: int, f1: float, f2: float, ripple_db: float, margine_db: float = 4.0,
                omega=(1.3, 2.0, 3.0)) -> tuple[np.ndarray, np.ndarray]:
    """Frequenze fuori banda e attenuazione minima: quella del prototipo Chebyshev meno un margine."""
    f0 = math.sqrt(f1 * f2)
    bw = (f2 - f1) / f0
    eps2 = 10 ** (ripple_db / 10) - 1
    fs, at = [], []
    for o in omega:
        for sgn in (-1, 1):
            u = sgn * o * bw
            fs.append(f0 * (u + math.sqrt(u * u + 4)) / 2)
            at.append(10 * math.log10(1 + eps2 * math.cosh(n * math.acosh(o)) ** 2) - margine_db)
    return np.array(fs), np.array(at)


def equiripple(c: Combline, f1: float, f2: float, ripple_db: float = 0.0436, punti: int = 241,
               ordini=(8, 24, 64), peso_stop: float = 1.0,
               reiezioni: list[tuple[float, float]] | None = None) -> EsitoEqr:
    """Ottimizza condensatori, accoppiamenti e presa (simmetrici) per minimizzare il massimo di
    |S11| in banda mantenendo la reiezione del prototipo Chebyshev fuori banda: la soluzione e'
    equal-ripple. Parte da `c` (progetto iniziale); lavora sul circuito senza perdite."""
    n = c.n
    c = replace(c, qu=None)
    f = np.linspace(f1, f2, punti)
    fs, at = _punti_stop(n, f1, f2, ripple_db)
    if reiezioni:                       # richieste esplicite (f, dB): si aggiungono ai punti del prototipo
        fs = np.concatenate([fs, [r[0] for r in reiezioni]])
        at = np.concatenate([at, [r[1] + 0.3 for r in reiezioni]])
    yt = [c.yg[i] + (c.ym[i - 1] if i > 0 else 0.0) + (c.ym[i] if i < n - 1 else 0.0) for i in range(n)]
    cl_ref, ym_ref = c.cl[0], c.ym[0] if c.ym else 1.0
    x0 = _impacchetta(c)
    it = 0

    def costo(x, p):
        cc = _scompatta(c, x, cl_ref, ym_ref, yt)
        if min(cc.yg) <= 0 or min(cc.ym) < 0 or cc.tap_in <= 0 or cc.tap_in >= cc.theta0:
            return 1e3
        s11, _ = cc.sparam(f)
        _, s21 = cc.sparam(fs)
        a = -20 * np.log10(np.maximum(np.abs(s21), 1e-9))
        pen = np.mean(np.maximum(0.0, at - a) ** 2) / 100.0
        return float(np.mean(np.abs(s11) ** p) ** (1.0 / p)) + peso_stop * pen

    x = x0
    for p in ordini:
        r = minimize(costo, x, args=(p,), method="Nelder-Mead",
                     options=dict(xatol=1e-7, fatol=1e-10, maxiter=6000, maxfev=9000, adaptive=True))
        x = r.x
        it += r.nit
    best = _scompatta(c, x, cl_ref, ym_ref, yt)
    s11, _ = best.sparam(f)
    mag = np.abs(s11)
    picchi = int(np.sum((mag[1:-1] > mag[:-2]) & (mag[1:-1] >= mag[2:])) + 2)
    return EsitoEqr(best, float(-20 * np.log10(mag.max())), picchi, it)


def qu_necessario(c: Combline, f1: float, f2: float, il_max_db: float, qu_rif: float = 2000.0) -> float:
    """Qu che porta la perdita massima in banda a `il_max_db` (IL e' inversamente proporzionale a Qu)."""
    f = np.linspace(f1, f2, 201)
    _, s21 = replace(c, qu=qu_rif).sparam(f)
    il = float((-20 * np.log10(np.abs(s21))).max())
    return qu_rif * il / il_max_db


# ---------------------------------------------------------------- port tuning su dati S (EM)
def riduci_porte(S: np.ndarray, tieni: list[int], gamma_carichi: dict[int, np.ndarray]) -> np.ndarray:
    """Riduce una matrice S (nf, n, n) chiudendo le porte in `gamma_carichi` (porta -> Gamma(f))."""
    n = S.shape[1]
    b = [k for k in range(n) if k not in tieni]
    if set(b) != set(gamma_carichi):
        raise ValueError("serve un carico per ogni porta non mantenuta")
    saa = S[:, tieni][:, :, tieni]
    if not b:
        return saa
    sab = S[:, tieni][:, :, b]
    sba = S[:, b][:, :, tieni]
    sbb = S[:, b][:, :, b]
    gam = np.zeros((S.shape[0], len(b), len(b)), complex)
    for j, k in enumerate(b):
        gam[:, j, j] = gamma_carichi[k]
    eye = np.eye(len(b))[None]
    return saa + sab @ gam @ np.linalg.solve(eye - sbb @ gam, sba)


def proietta_unitaria(S: np.ndarray) -> np.ndarray:
    """Rende S (nf, n, n) reciproca e unitaria a ogni frequenza (struttura senza perdite).

    Le porte di tipo diverso (presa/gap) non sono mai perfettamente reciproche in FDTD (qualche % in
    modulo): chiudendo le porte con reattanze l'errore viene amplificato dalle risonanze e S21 ridotta
    esce con IL negativi. Media con la trasposta e proiezione U*Vh (SVD) ripristinano la conservazione
    dell'energia. Da non usare con materiali a perdite."""
    out = np.empty_like(S)
    for k in range(S.shape[0]):
        m = (S[k] + S[k].T) / 2
        u, _, vh = np.linalg.svd(m)
        m = u @ vh
        m = (m + m.T) / 2
        u, _, vh = np.linalg.svd(m)
        out[k] = u @ vh
    return out


def completa_s_simmetrica(colonne: np.ndarray, eccitate: list[int], specchio: list[int],
                          unitaria: bool = False) -> np.ndarray:
    """Ricostruisce la matrice S (nf, n, n) da alcune colonne `colonne` (nf, n, len(eccitate)) usando la
    reciprocita' (S_ij = S_ji) e la simmetria speculare (S_m(i)m(j) = S_ij). `eccitate` sono indici
    0-based delle porte eccitate, `specchio` la permutazione speculare delle porte. Ogni elemento e' la
    media delle misure della sua orbita {ij, ji, m(i)m(j), m(j)m(i)}. Con `unitaria` il risultato e'
    proiettato su una matrice unitaria (vedi proietta_unitaria)."""
    nf, n, _ = colonne.shape
    nota = np.zeros((n, n), bool)
    acc = np.zeros((nf, n, n), complex)
    cnt = np.zeros((n, n))
    for k, j in enumerate(eccitate):
        for i in range(n):
            nota[i, j] = True
            for a, b in {(i, j), (j, i), (specchio[i], specchio[j]), (specchio[j], specchio[i])}:
                acc[:, a, b] += colonne[:, i, k]
                cnt[a, b] += 1
    if not (cnt > 0).all():
        raise ValueError("le porte eccitate non bastano a ricostruire S con reciprocita' e simmetria")
    S = acc / cnt[None]
    return proietta_unitaria(S) if unitaria else S


@dataclass
class EsitoFitAccoppiamenti:
    f0: float                 # Hz
    qex: float
    k: list[float]            # N-1 coefficienti di accoppiamento (simmetrici)
    scarto: float             # rms sul modulo di S11 e S21


def modello_accoppiamenti(f: np.ndarray, f0: float, qex: float, k: list[float]) -> np.ndarray:
    """S11, S21 (nf, 2) di una catena di N risonatori sincroni con accoppiamenti `k` e Qex uguale ai due
    estremi (Hong-Lancaster: A = q + j(x I - M), x = f/f0 - f0/f)."""
    n = len(k) + 1
    m = np.zeros((n, n))
    for i, kk in enumerate(k):
        m[i, i + 1] = m[i + 1, i] = kk
    q = np.zeros((n, n))
    q[0, 0] = q[-1, -1] = 1.0 / qex
    x = np.asarray(f, float) / f0 - f0 / np.asarray(f, float)
    a = q[None] + 1j * (x[:, None, None] * np.eye(n)[None] - m[None])
    ai = np.linalg.inv(a)
    out = np.empty((len(x), 2), complex)
    out[:, 0] = 1 - 2 / qex * ai[:, 0, 0]
    out[:, 1] = 2 / qex * ai[:, -1, 0]
    return out


def adatta_accoppiamenti(f: np.ndarray, s2: np.ndarray, f0: float, qex: float, k: list[float],
                         f_lo: float, f_hi: float) -> EsitoFitAccoppiamenti:
    """Estrae K_i e Qex dal modulo di S11/S21 (2x2 ridotta, tarata) fra f_lo e f_hi, partendo dal progetto.
    Vincolo di simmetria: k[i] = k[N-2-i], Qex uguale ai due estremi. Serve per correggere iridi e presa."""
    from scipy.optimize import least_squares
    f = np.asarray(f, float)
    m = (f >= f_lo) & (f <= f_hi)
    if m.sum() < 20:
        raise ValueError("pochi punti per il fit: allargare la banda o infittire lo sweep")
    nk = len(k)
    mezzo = (nk + 1) // 2

    def espandi(q):
        mez = list(q[2:2 + mezzo])
        return mez + mez[::-1][nk % 2:]

    def res(q):
        mod = modello_accoppiamenti(f[m], q[0] * f0, q[1], espandi(q))
        return np.r_[np.abs(mod[:, 0]) - np.abs(s2[m, 0, 0]), np.abs(mod[:, 1]) - np.abs(s2[m, 1, 0])]

    from scipy.optimize import differential_evolution
    q0 = np.r_[1.0, qex, k[:mezzo]]
    lim = [(0.99, 1.01), (qex * 0.5, qex * 2.0)] + [(kk * 0.5, kk * 2.0) for kk in k[:mezzo]]
    de = differential_evolution(lambda q: float(np.sum(res(q) ** 2)), lim, seed=1, maxiter=120, popsize=25,
                                tol=1e-10, init="sobol", x0=q0)
    o = least_squares(res, de.x, x_scale=np.r_[0.002, 1.0, 0.002 * np.ones(mezzo)])
    return EsitoFitAccoppiamenti(float(o.x[0] * f0), float(o.x[1]), [float(v) for v in espandi(o.x)],
                                 float(np.sqrt(np.mean(o.fun ** 2))))


def gamma_condensatore(f: np.ndarray, c_f: float, z0: float = 50.0) -> np.ndarray:
    """Coefficiente di riflessione di un condensatore verso massa visto da una porta z0."""
    y = 1j * 2 * np.pi * np.asarray(f, float) * c_f * z0
    return (1 - y) / (1 + y)


@dataclass
class EsitoPortTuning:
    capacita: list[float]             # F, una per porta di accordo
    rl_db: float
    s: np.ndarray                     # S 2x2 ridotta alla soluzione


def port_tuning(f: np.ndarray, S: np.ndarray, porte_accordo: list[int], f1: float, f2: float,
                tieni: tuple[int, int] = (0, 1), c_max: float = 5e-12, ordini=(8, 24, 64)) -> EsitoPortTuning:
    """Trova i condensatori sulle porte di accordo che rendono equal-ripple la risposta in f1..f2.

    Le capacita' (pF) dicono di quanto la vite di ogni risonatore deve cambiare rispetto al modello
    EM (positiva = piu' capacita' = vite piu' lunga o gap minore). Serve un modello EM con una porta
    concentrata sul gap in cima a ogni risonatore."""
    f = np.asarray(f, float)
    m = (f >= f1) & (f <= f2)
    if m.sum() < 5:
        raise ValueError("pochi punti in banda: infittire lo sweep EM")
    fb, Sb = f[m], S[m]
    nt = len(porte_accordo)

    def ridotta(cs):
        return riduci_porte(Sb, list(tieni), {k: gamma_condensatore(fb, c) for k, c in zip(porte_accordo, cs)})

    def costo(x, p):
        cs = np.clip(x * 1e-12, -c_max, c_max)
        s = ridotta(cs)
        return float(np.mean(np.abs(s[:, 0, 0]) ** p) ** (1.0 / p))

    # ricerca globale (evoluzione differenziale) entro +-lim: la funzione ha molti minimi locali (risonatori
    # molto selettivi) e da zero Nelder-Mead diverge; poi rifinitura locale con norma p crescente
    from scipy.optimize import differential_evolution
    lim = min(c_max, 0.3e-12) * 1e12
    g = differential_evolution(costo, [(-lim, lim)] * nt, args=(8,), maxiter=250, popsize=20, tol=1e-9,
                               seed=1, polish=False)
    x = g.x
    for p, passo in zip((16, 32, 64), (0.004, 0.002, 0.001)):
        sim0 = np.vstack([x] + [x + passo * np.eye(nt)[i] for i in range(nt)])
        r = minimize(costo, x, args=(p,), method="Nelder-Mead",
                     options=dict(initial_simplex=sim0, xatol=1e-6, fatol=1e-10, maxiter=3000 * max(1, nt),
                                  adaptive=True))
        if r.fun <= costo(x, p):
            x = r.x
    cs = list(np.clip(x * 1e-12, -c_max, c_max))
    s_red = riduci_porte(S, list(tieni), {k: gamma_condensatore(f, c) for k, c in zip(porte_accordo, cs)})
    rl = float(-20 * np.log10(np.abs(s_red[m][:, 0, 0]).max()))
    return EsitoPortTuning(cs, rl, s_red)
