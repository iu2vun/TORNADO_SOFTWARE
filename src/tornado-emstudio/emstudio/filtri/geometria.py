"""Template geometrici combline per openEMS: scatola chiusa PEC, risonatori cilindrici in fila
separati da setti con iride, prese di ingresso/uscita e porte concentrate sul gap di accordo.

Unita' del progetto: mm. Assi: x lungo la fila di cavita', y profondita', z lungo i risonatori
(z=0 e' il fondo, in corto; z=H e' il coperchio). Il gap tra la testa del risonatore e il coperchio
realizza il condensatore di carico; la porta concentrata nel gap sostituisce la vite di accordo
(il "port tuning" di Swanson) e serve ad accordare e ad estrarre K.

Parametri del progetto (espressioni, quindi usabili da SWEEP/OTTIMIZZA): iris (modello K) oppure
iris1..iris{n-1} (filtro), tap_h = altezza della presa dal fondo.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from scipy.optimize import brentq

from ..model import (Boundary, Excitation, Frequency, Material, Port, Primitive, Project)
from . import qu as _qu

C0 = 299792458.0
EPS0 = 8.8541878128e-12
PEC = "PEC"
ARIA = "aria"


@dataclass
class Geo:
    """Dimensioni del filtro in mm."""
    f0: float
    n: int
    W: float                           # larghezza interna di ogni cavita' (x)
    B: float                           # profondita' interna (y)
    d: float                           # diametro dei risonatori
    L: float                           # lunghezza dei risonatori (dal fondo alla testa)
    gap: float                         # distanza testa-coperchio
    t_setto: float = 3.0               # spessore dei setti tra cavita'
    iris: list[float] = field(default_factory=list)    # n-1 larghezze (mm), centrate in y
    tap_h: float = 5.0                 # altezza della presa dal fondo
    tap_s: float = 1.5                 # lato (quadro) del filo di presa
    port_gap: float = 1.5              # lunghezza del tratto con porta concentrata sulla presa
    vite_d: float = 0.0                # diametro della vite di accordo (0 = nessuna)
    vite_prof: float = 0.0             # quanto entra nel gap dal coperchio
    port_s: float = 1.5                # lato della porta nel gap di accordo
    gaps: list[float] = field(default_factory=list)    # gap per risonatore dopo il port tuning (vuoto = tutti `gap`)

    @property
    def H(self) -> float:
        return self.L + self.gap

    def gap_di(self, i: int) -> float:
        return self.gaps[i] if 0 <= i < len(self.gaps) else self.gap

    @property
    def passo(self) -> float:
        return self.W + self.t_setto

    def x0(self, i: int) -> float:
        return i * self.passo

    def xc(self, i: int) -> float:
        return self.x0(i) + self.W / 2

    @property
    def lung_tot(self) -> float:
        return self.n * self.W + (self.n - 1) * self.t_setto

    def theta0(self) -> float:
        """Lunghezza elettrica dei risonatori a f0 (gradi), senza tener conto del carico del gap."""
        return 360.0 * self.L * 1e-3 * self.f0 / C0


def cap_disco(r_mm: float, g_mm: float) -> float:
    """Capacita' (F) tra un disco di raggio r e un piano a distanza g (formula di Kirchhoff/Palmer,
    include la frangia di bordo)."""
    r, g = r_mm * 1e-3, g_mm * 1e-3
    return EPS0 * math.pi * r * r / g * (1.0 + g / (math.pi * r) * (math.log(16 * math.pi * r / g) - 1.0))


def gap_per_capacita(c_f: float, r_mm: float) -> float:
    """Gap (mm) che da' la capacita' `c_f` con un disco di raggio r."""
    return brentq(lambda g: cap_disco(r_mm, g) - c_f, 0.02, 50.0)


def geo_iniziale(f0: float, n: int, D: float, d: float, theta0: float = 50.0,
                 t_setto: float = 3.0, profondita: float | None = None) -> Geo:
    """Dimensioni di partenza: cavita' quadrata di lato D (mm), risonatori di diametro d (mm) lunghi
    theta0 gradi a f0; il gap viene dal condensatore che li porta in risonanza (C = cot(theta)/(w Z0)).
    Il gap non include la frangia laterale: e' un punto di partenza, poi si accorda con la vite o
    col port tuning."""
    z0 = _qu.z0_coax_quadro(D, d)
    th = math.radians(theta0)
    c = 1.0 / (math.tan(th) * 2 * math.pi * f0 * z0)
    L = theta0 / 360.0 * C0 / f0 * 1e3
    g = gap_per_capacita(c, d / 2)
    return Geo(f0=f0, n=n, W=D, B=profondita or D, d=d, L=L, gap=g, t_setto=t_setto,
               iris=[0.5 * D] * (n - 1), tap_h=0.1 * L)


def geo_da_verificato(pv, qu_obiettivo: float, sigma: float, theta0: float | None = None,
                      rapporto: float = 3.6, t_setto: float = 3.0, rugosita: float = 1.0) -> Geo:
    """Dimensioni di partenza da un `ProgettoVerificato`: la cavita' (lato D) si sceglie per ottenere il
    Qu richiesto con conducibilita' `sigma` (rapporto D/d = 3.6 massimizza Qu) e la presa viene dal
    circuito ottimizzato. Iride iniziale = 0.4 D: sono da correggere con le curve K(iris)."""
    pr, c = pv.progetto, pv.circuito
    th0 = theta0 or c.theta0
    D_m, d_m = _qu.lato_per_qu(pr.f0, qu_obiettivo, sigma, rapporto, rugosita)
    g = geo_iniziale(pr.f0, pr.n, D_m * 1e3, d_m * 1e3, th0, t_setto)
    g.tap_h = g.L * c.tap_in / c.theta0
    g.iris = [0.4 * g.W] * (pr.n - 1)
    return g


# ---------------------------------------------------------------- costruzione del Project
def _base(nome: str, geo: Geo, f1: float, f2: float, npts: int) -> Project:
    p = Project(name=nome, unit=1e-3)
    p.materials = [Material(PEC, "pec"), Material(ARIA, "dielectric", eps_r=1.0)]
    p.frequency = Frequency(f1, f2, npts)
    p.excitation = Excitation()
    p.boundary = Boundary(types=["PEC"] * 6, padding=[0.0] * 6)
    p.sim.end_criteria = 1e-4
    p.primitives.append(Primitive("box", ARIA, "interno", p1=[0, 0, 0], p2=[geo.lung_tot, geo.B, geo.H]))
    return p


def _risonatori(p: Project, geo: Geo, indici: list[int], posizioni: dict[int, int]) -> None:
    for k, i in enumerate(indici):
        x = geo.xc(posizioni[i])
        p.primitives.append(Primitive("cylinder", PEC, f"risonatore {k + 1}",
                                      p1=[x, geo.B / 2, 0.0], p2=[x, geo.B / 2, geo.H - geo.gap_di(i)], radius=geo.d / 2))
        if geo.vite_d > 0 and geo.vite_prof > 0:
            p.primitives.append(Primitive("cylinder", PEC, f"vite {k + 1}",
                                          p1=[x, geo.B / 2, geo.H], p2=[x, geo.B / 2, geo.H - geo.vite_prof],
                                          radius=geo.vite_d / 2))


def _setti(p: Project, geo: Geo, nomi_iris: list[str]) -> None:
    """Un setto tra cavita' adiacenti con fessura centrata larga quanto l'iride (espressione)."""
    for j, nome in enumerate(nomi_iris):
        xa = geo.x0(j) + geo.W
        xb = xa + geo.t_setto
        p.primitives.append(Primitive("box", PEC, f"setto {j + 1} basso", p1=[xa, 0.0, 0.0],
                                      p2=[xb, f"({geo.B}-{nome})/2", geo.H]))
        p.primitives.append(Primitive("box", PEC, f"setto {j + 1} alto", p1=[xa, f"({geo.B}+{nome})/2", 0.0],
                                      p2=[xb, geo.B, geo.H]))


def _porta_gap(p: Project, geo: Geo, numero: int, i_cav: int, etichetta: str) -> None:
    x, y, s = geo.xc(i_cav), geo.B / 2, geo.port_s
    p.ports.append(Port(number=numero, kind="lumped", start=[x - s / 2, y - s / 2, geo.H - geo.gap_di(i_cav)],
                        stop=[x + s / 2, y + s / 2, geo.H], direction="z", impedance=50.0, label=etichetta))


def _presa(p: Project, geo: Geo, numero: int, i_cav: int, lato: str, etichetta: str) -> None:
    """Filo di presa dal muro esterno al risonatore, con porta concentrata nel tratto vicino al muro."""
    s, gp = geo.tap_s, geo.port_gap
    y0, y1 = geo.B / 2 - s / 2, geo.B / 2 + s / 2
    zt = "tap_h"
    z0, z1 = f"{zt}-{s / 2}", f"{zt}+{s / 2}"
    xr = geo.xc(i_cav)
    if lato == "sx":
        xm = 0.0
        xa, xb = xm + gp, xr - geo.d / 2 + 0.5
        p.primitives.append(Primitive("box", PEC, f"filo {etichetta}", p1=[xa, y0, z0], p2=[xb, y1, z1]))
        p.ports.append(Port(number=numero, kind="lumped", start=[xm, y0, z0], stop=[xa, y1, z1],
                            direction="x", impedance=50.0, label=etichetta))
    else:
        xm = geo.lung_tot
        xa, xb = xm - gp, xr + geo.d / 2 - 0.5
        p.primitives.append(Primitive("box", PEC, f"filo {etichetta}", p1=[xb, y0, z0], p2=[xa, y1, z1]))
        p.ports.append(Port(number=numero, kind="lumped", start=[xa, y0, z0], stop=[xm, y1, z1],
                            direction="x", impedance=50.0, label=etichetta))


def modello_k(geo: Geo, iris: float | None = None, larghezza_rel: float = 0.15, npts: int = 801) -> Project:
    """Due cavita' con iride e una porta nel gap di ogni risonatore (porte 1 e 2).

    Si simula (porta 1 eccitata) e si estrae K con `estrazione`/`k_da_ammettenze` accordando i due
    risonatori con condensatori sulle porte. Parametro: `iris` (mm)."""
    g = Geo(**{**geo.__dict__, "n": 2, "gaps": [], "iris": [iris if iris is not None else geo.iris[0]]})
    f1, f2 = g.f0 * (1 - larghezza_rel), g.f0 * (1 + larghezza_rel)
    p = _base("combline_k", g, f1, f2, npts)
    p.params["iris"] = g.iris[0]
    _risonatori(p, g, [0, 1], {0: 0, 1: 1})
    _setti(p, g, ["iris"])
    _porta_gap(p, g, 1, 0, "T1")
    _porta_gap(p, g, 2, 1, "T2")
    p.notes = ("Modello K: due cavita' con iride. Porte sul gap di accordo: accordare con condensatori e "
               "ricavare K dai due modi (pari/dispari). Curva K(iris): 4-5 valori di `iris`.")
    return p


def modello_qex(geo: Geo, tap_h: float | None = None, larghezza_rel: float = 0.10, npts: int = 801) -> Project:
    """Una cavita' con la presa sul muro sinistro (porta 1) e la porta di accordo nel gap (porta 2).
    Parametro: `tap_h` (mm dal fondo)."""
    g = Geo(**{**geo.__dict__, "n": 1, "gaps": [], "iris": []})
    f1, f2 = g.f0 * (1 - larghezza_rel), g.f0 * (1 + larghezza_rel)
    p = _base("combline_qex", g, f1, f2, npts)
    p.params["tap_h"] = tap_h if tap_h is not None else g.tap_h
    _risonatori(p, g, [0], {0: 0})
    _presa(p, g, 1, 0, "sx", "P1")
    _porta_gap(p, g, 2, 0, "T1")
    p.notes = ("Modello Qex: accordare con un condensatore sulla porta 2 a f0 e leggere il ritardo di gruppo "
               "in riflessione sulla porta 1: Qex = pi f tau / 2. Parametro: tap_h.")
    return p


def filtro_completo(geo: Geo, porte_accordo: bool = False, larghezza_rel: float = 0.12,
                    npts: int = 601) -> Project:
    """Filtro intero: n cavita', iride tra ciascuna coppia, presa a sinistra (porta 1) e a destra (porta 2).
    Con `porte_accordo` aggiunge una porta nel gap di ogni risonatore (porte 3..n+2) per il port tuning:
    richiede una simulazione per porta eccitata (con la simmetria bastano le porte della meta' sinistra)."""
    g = geo
    if len(g.iris) != g.n - 1:
        raise ValueError("servono n-1 larghezze di iride")
    f1, f2 = g.f0 * (1 - larghezza_rel), g.f0 * (1 + larghezza_rel)
    p = _base("combline_filtro", g, f1, f2, npts)
    nomi = []
    for j, w in enumerate(g.iris):
        p.params[f"iris{j + 1}"] = w
        nomi.append(f"iris{j + 1}")
    p.params["tap_h"] = g.tap_h
    _risonatori(p, g, list(range(g.n)), {i: i for i in range(g.n)})
    _setti(p, g, nomi)
    _presa(p, g, 1, 0, "sx", "IN")
    _presa(p, g, 2, g.n - 1, "dx", "OUT")
    if porte_accordo:
        for i in range(g.n):
            _porta_gap(p, g, 3 + i, i, f"T{i + 1}")
    p.notes = (f"Filtro combline N={g.n}, f0 {g.f0 / 1e6:.1f} MHz. Parametri: iris1..iris{g.n - 1}, tap_h.")
    return p


def porte_da_eccitare(n_risonatori: int) -> list[int]:
    """Porte da eccitare (numeri 1-based) per ricostruire tutta la matrice S di `filtro_completo`
    con porte di accordo sfruttando reciprocita' e simmetria speculare: ingresso e le porte di
    accordo della meta' sinistra (la centrale inclusa)."""
    return [1] + [3 + i for i in range((n_risonatori + 1) // 2)]


def specchio_porte(n_risonatori: int) -> list[int]:
    """Permutazione speculare (indici 0-based) delle porte [IN, OUT, T1..Tn]."""
    n = n_risonatori
    return [1, 0] + [2 + (n - 1 - i) for i in range(n)]
