"""Sintesi di un filtro passa-banda a risonatori accoppiati con il metodo K&Q di Dishal.

Dati: bande a ripple costante f1..f2, perdita di ritorno, reiezione richiesta. Risultati:
ordine N, elementi g del prototipo Chebyshev, Qex di ingresso/uscita, Kij tra risonatori
adiacenti e perdita a centro banda da Qu. Le formule valgono per banda stretta (<20%) e Qu infinito
(Swanson pag. 13, 27, 36).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from ..synth import cheb_g

C0 = 299792458.0


def ripple_da_rl(rl_db: float) -> float:
    """Ripple in banda (dB) del prototipo Chebyshev che da' la perdita di ritorno `rl_db`."""
    if rl_db <= 0:
        raise ValueError("perdita di ritorno positiva")
    return -10.0 * math.log10(1.0 - 10.0 ** (-rl_db / 10.0))


def stima_ordine(rl_db: float, rej_db: float, rapporto_bande: float) -> float:
    """N (non arrotondato) = (reiezione + RL + 6) / (20 log10(S + sqrt(S^2 - 1))).

    `rapporto_bande` S = larghezza della banda di reiezione / larghezza del filtro. Presuppone
    risposta simmetrica: nel combline non lo e', va verificato con il modello distribuito."""
    s = rapporto_bande
    if s <= 1.0:
        raise ValueError("la banda di reiezione deve essere piu' larga della banda del filtro")
    return (rej_db + rl_db + 6.0) / (20.0 * math.log10(s + math.sqrt(s * s - 1.0)))


def qex(g: list[float], bw: float) -> float:
    """Q esterno di ingresso: g0 g1 / BW (BW frazionale)."""
    return g[0] * g[1] / bw


def kij(g: list[float], bw: float) -> list[float]:
    """K tra risonatori adiacenti: BW / sqrt(g_i g_{i+1}), i = 1..N-1."""
    n = len(g) - 2
    return [bw / math.sqrt(g[i] * g[i + 1]) for i in range(1, n)]


def perdita_centro_banda(g: list[float], bw: float, qu: float) -> float:
    """Perdita a centro banda (dB) ~ 4.343 sum(g_i) / (BW Qu)."""
    n = len(g) - 2
    return 4.3429448 * sum(g[1:n + 1]) / (bw * qu)


def qu_da_filtro(f_ghz: float, ritardo_ns: float, perdita_db: float) -> float:
    """Qu medio dal ritardo di gruppo e dalla perdita a centro banda (Swanson pag. 69)."""
    return 27.3 * f_ghz * ritardo_ns / perdita_db


@dataclass
class Specifica:
    f1: float                         # Hz, estremo inferiore (ripple costante)
    f2: float                         # Hz, estremo superiore
    rl_db: float = 20.0
    rej_db: float | None = None       # reiezione richiesta
    f_rej_lo: float | None = None     # Hz, dove vale la reiezione (lato basso)
    f_rej_hi: float | None = None     # Hz, lato alto
    n: int | None = None              # ordine imposto (altrimenti calcolato)
    margine_rl_db: float = 0.0        # margine sulla RL usato solo per stimare N
    qu: float | None = None
    il_max_db: float | None = None    # perdita massima ammessa in banda (ai bordi)
    centro: str = "geom"              # geom = media geometrica (default), arit = media aritmetica


@dataclass
class Progetto:
    spec: Specifica
    f0: float
    bw: float                         # frazionale
    n_reale: float | None             # N prima dell'arrotondamento (None se imposto)
    n: int
    ripple_db: float
    g: list[float]
    qex: float
    k: list[float]                    # N-1 valori
    il0_db: float | None              # perdita a centro banda (con Qu)
    note: list[str] = field(default_factory=list)

    def riepilogo(self) -> str:
        r = [f"f0 = {self.f0 / 1e6:.3f} MHz   BW = {self.bw * 100:.3f} %  "
             f"({(self.spec.f2 - self.spec.f1) / 1e6:.3f} MHz)",
             f"RL = {self.spec.rl_db:g} dB (ripple {self.ripple_db:.4f} dB)   N = {self.n}"
             + (f"  (calcolato {self.n_reale:.2f})" if self.n_reale is not None else "  (imposto)"),
             "g = " + "  ".join(f"{x:.4f}" for x in self.g[1:self.n + 1]),
             f"Qex = {self.qex:.2f}",
             "K = " + "  ".join(f"K{i + 1}{i + 2}={v:.5f}" for i, v in enumerate(self.k))]
        if self.il0_db is not None:
            r.append(f"IL centro banda = {self.il0_db:.2f} dB (Qu {self.spec.qu:g}); ai bordi circa il doppio")
        r += self.note
        return "\n".join(r)


def progetta(spec: Specifica) -> Progetto:
    """Calcola ordine, g, Qex, K e perdita per la specifica data."""
    if not (0 < spec.f1 < spec.f2):
        raise ValueError("serve 0 < f1 < f2")
    f0 = math.sqrt(spec.f1 * spec.f2) if spec.centro == "geom" else 0.5 * (spec.f1 + spec.f2)
    bw = (spec.f2 - spec.f1) / f0
    note: list[str] = []
    n_reale: float | None = None
    if spec.n is not None:
        n = int(spec.n)
    else:
        if spec.rej_db is None or spec.f_rej_lo is None or spec.f_rej_hi is None:
            raise ValueError("per calcolare N servono rej_db, f_rej_lo e f_rej_hi (oppure imponi n)")
        s = (spec.f_rej_hi - spec.f_rej_lo) / (spec.f2 - spec.f1)
        n_reale = stima_ordine(spec.rl_db + spec.margine_rl_db, spec.rej_db, s)
        n = max(2, math.ceil(n_reale - 1e-9))
        frac = n_reale - math.floor(n_reale)
        if frac < 0.15 and n_reale > 2:
            note.append(f"N={n_reale:.2f}: al limite, valutare N={math.ceil(n_reale) + 1} con margine")
        note.append("N presuppone risposta simmetrica: verificare la reiezione col modello distribuito")
    ripple = ripple_da_rl(spec.rl_db)
    g = cheb_g(n, ripple)
    il0 = perdita_centro_banda(g, bw, spec.qu) if spec.qu else None
    return Progetto(spec, f0, bw, n_reale, n, ripple, g, qex(g, bw), kij(g, bw), il0, note)
