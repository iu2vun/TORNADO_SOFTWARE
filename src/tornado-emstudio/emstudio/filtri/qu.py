"""Stima analitica del Qu di un risonatore combline (linea coassiale con esterno quadrato).

Per un risonatore TEM chiuso su un condensatore senza perdite, Qu coincide con il Qc della linea
indipendentemente dalla lunghezza elettrica (l'energia nel condensatore e quella nella linea
crescono insieme). Le perdite di fondo, coperchio, vite e rugosita' extra abbassano il valore:
si tiene conto solo della rugosita' con un fattore. E' una stima per scegliere il risonatore;
il Qu vero si misura sul modello EM con `estrazione.qu_da_s21`.
"""
from __future__ import annotations

import math

C0 = 299792458.0
MU0 = 4e-7 * math.pi

# conducibilita' (S/m); i depositi reali valgono meno del metallo pieno (Swanson: 80% dell'argento)
SIGMA = {
    "argento": 6.3e7,
    "rame": 5.8e7,
    "oro": 4.1e7,
    "alluminio": 3.5e7,
    "ottone": 1.5e7,
    "argento_depositato": 0.8 * 6.3e7,
    "rame_galvanico": 0.8 * 5.8e7,
    "vernice_rame": 2e5,
}


def rs_superficiale(f: float, sigma: float) -> float:
    """Resistenza superficiale (ohm/quadro)."""
    return math.sqrt(math.pi * f * MU0 / sigma)


def profondita_pelle(f: float, sigma: float) -> float:
    """Profondita' di penetrazione (m)."""
    return 1.0 / math.sqrt(math.pi * f * MU0 * sigma)


def z0_coax_quadro(D: float, d: float) -> float:
    """Impedenza di un conduttore tondo (diametro d) in un esterno quadrato di lato D."""
    return 60.0 * math.log(1.0787 * D / d)


def qu_coax_quadro(f0: float, D: float, d: float, sigma: float, rugosita: float = 1.0) -> float:
    """Qu del risonatore. D, d in metri; `rugosita` moltiplica Rs (1 = superficie liscia)."""
    a, b = d / 2.0, 0.5 * 1.0787 * D
    z0 = z0_coax_quadro(D, d)
    rs = rs_superficiale(f0, sigma) * rugosita
    rp = rs / (2.0 * math.pi) * (1.0 / a + 1.0 / b)      # resistenza per metro
    lp = z0 / C0                                          # induttanza per metro
    return 2.0 * math.pi * f0 * lp / rp


def lato_per_qu(f0: float, qu_obiettivo: float, sigma: float, rapporto: float = 3.6,
                rugosita: float = 1.0) -> tuple[float, float]:
    """(D, d) in metri per ottenere `qu_obiettivo` con D/d = rapporto (3.6 = Qu massimo, Z0 ~ 77 ohm).
    Qu e' proporzionale a D a rapporto fissato."""
    q1 = qu_coax_quadro(f0, 0.01, 0.01 / rapporto, sigma, rugosita)
    D = 0.01 * qu_obiettivo / q1
    return D, D / rapporto
