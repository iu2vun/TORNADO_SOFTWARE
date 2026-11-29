"""Verifica di una specifica sul modello distribuito e scelta dell'ordine.

La stima di N (formula di Swanson) presuppone risposta simmetrica; nel combline le due skirt
sono diverse. Qui si costruisce il circuito ottimizzato equal-ripple e si controllano RL, reiezione
nei punti richiesti e perdita in banda; se non basta si sale di ordine.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import numpy as np

from .circuito import Combline, equiripple, progetta_circuito, qu_necessario
from .sintesi import Progetto, Specifica, progetta


@dataclass
class Verifica:
    rl_db: float
    rej_lo_db: float | None
    rej_hi_db: float | None
    il_centro_db: float | None
    il_max_banda_db: float | None
    qu_necessario: float | None
    ok: bool
    problemi: list[str] = field(default_factory=list)

    @property
    def forma_ok(self) -> bool:
        """RL e reiezione rispettate (la perdita dipende da Qu, non dall'ordine)."""
        return all(p.startswith("IL") for p in self.problemi)

    def riepilogo(self) -> str:
        r = [f"RL in banda {self.rl_db:.1f} dB"]
        if self.rej_lo_db is not None:
            r.append(f"reiezione {self.rej_lo_db:.1f} dB (lato basso)  {self.rej_hi_db:.1f} dB (lato alto)")
        if self.il_max_banda_db is not None:
            r.append(f"IL centro {self.il_centro_db:.2f} dB  massimo in banda {self.il_max_banda_db:.2f} dB")
        if self.qu_necessario:
            r.append(f"Qu necessario per IL <= spec ai bordi: {self.qu_necessario:.0f}")
        r.append("SPECIFICA RISPETTATA" if self.ok else "NON RISPETTATA: " + "; ".join(self.problemi))
        return "\n".join(r)


def verifica(c: Combline, spec: Specifica) -> Verifica:
    """Controlla `spec` sul circuito `c` (con il suo Qu, se presente)."""
    f = np.linspace(spec.f1, spec.f2, 401)
    s11, s21 = c.sparam(f)
    rl = float(-20 * np.log10(np.abs(s11).max()))
    prob: list[str] = []
    if rl < spec.rl_db - 0.05:
        prob.append(f"RL {rl:.1f} < {spec.rl_db:g} dB")
    lo = hi = None
    if spec.rej_db is not None and spec.f_rej_lo and spec.f_rej_hi:
        ss = replace(c, qu=None).sparam(np.array([spec.f_rej_lo, spec.f_rej_hi]))[1]
        lo, hi = (float(-20 * np.log10(abs(x))) for x in ss)
        if lo < spec.rej_db:
            prob.append(f"reiezione a {spec.f_rej_lo / 1e6:.0f} MHz {lo:.1f} < {spec.rej_db:g} dB")
        if hi < spec.rej_db:
            prob.append(f"reiezione a {spec.f_rej_hi / 1e6:.0f} MHz {hi:.1f} < {spec.rej_db:g} dB")
    ilc = ilm = qn = None
    if c.qu:
        fc = math.sqrt(spec.f1 * spec.f2)
        ilc = float(-20 * np.log10(abs(c.sparam(np.array([fc]))[1][0])))
        ilm = float((-20 * np.log10(np.abs(s21))).max())
        if spec.il_max_db:
            qn = qu_necessario(c, spec.f1, spec.f2, spec.il_max_db)
            if ilm > spec.il_max_db:
                prob.append(f"IL massimo in banda {ilm:.2f} > {spec.il_max_db:g} dB (serve Qu >= {qn:.0f})")
    return Verifica(rl, lo, hi, ilc, ilm, qn, not prob, prob)


@dataclass
class ProgettoVerificato:
    progetto: Progetto
    circuito: Combline                # equal-ripple, con il Qu della specifica
    verifica: Verifica
    n_formula: int
    storia: list[str]


def progetta_verificato(spec: Specifica, theta0: float = 50.0, z_ris: float = 77.0,
                        n_extra_max: int = 2) -> ProgettoVerificato:
    """Sintesi + circuito ottimizzato; se RL o reiezione non sono rispettate sale di ordine (fino a
    `n_extra_max` oltre la stima analitica). Con `spec.n` imposto non cambia l'ordine."""
    pr = progetta(spec)
    n0 = pr.n
    storia: list[str] = []
    rej = None
    if spec.rej_db and spec.f_rej_lo and spec.f_rej_hi:
        rej = [(spec.f_rej_lo, spec.rej_db), (spec.f_rej_hi, spec.rej_db)]
    tentativi = [n0] if spec.n is not None else list(range(n0, n0 + n_extra_max + 1))
    ultimo = None
    for n in tentativi:
        s_n = replace(spec, n=n)
        pr_n = progetta(s_n)
        c0 = progetta_circuito(pr_n, theta0, z_ris, spec.qu)
        e = equiripple(c0, spec.f1, spec.f2, ripple_db=pr_n.ripple_db, reiezioni=rej)
        c = replace(e.circuito, qu=spec.qu)
        v = verifica(c, spec)
        storia.append(f"N={n}: " + ("ok" if v.ok else "; ".join(v.problemi)))
        ultimo = ProgettoVerificato(pr_n, c, v, n0, storia)
        if v.forma_ok:                    # salire di ordine non riduce la perdita
            break
    return ultimo
