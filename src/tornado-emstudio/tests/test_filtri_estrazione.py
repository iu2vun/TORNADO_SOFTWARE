import math
from dataclasses import replace

import numpy as np
import pytest

from emstudio.filtri.circuito import Combline, tap_da_qex, ym_da_k, _k_coppia
from emstudio.filtri.estrazione import (CurvaProgetto, k_da_picchi, qex_con_accordo, qex_da_ritardo,
                                        qu_da_s21)

F0 = 4.499e9
YT = 1 / 77


def _due_risonatori(k, tap=0.6, qu=None):
    ym = ym_da_k(k, YT, 50, F0)
    cl = YT / math.tan(math.radians(50)) / (2 * math.pi * F0)
    return Combline(F0, 50, [YT - ym] * 2, [ym], [cl] * 2, tap, tap, qu)


@pytest.mark.parametrize("k", [0.01, 0.0369])
def test_k_da_picchi(k):
    c = _due_risonatori(k)
    f = np.linspace(F0 * 0.93, F0 * 1.07, 40001)
    _, s21 = c.sparam(f)
    e = k_da_picchi(f, s21)
    assert e.k == pytest.approx(_k_coppia(YT, c.ym[0], 50, F0) * 1.0, rel=0.02)
    assert e.k == pytest.approx(k, rel=0.03)
    assert e.profondita_db > 20


def test_k_un_solo_picco():
    f = np.linspace(1e9, 2e9, 500)
    s = 1 / (1 + 1j * (f - 1.5e9) / 1e7)
    with pytest.raises(ValueError):
        k_da_picchi(f, s)


def test_qex_da_ritardo():
    q = 22.7
    tap = tap_da_qex(q, YT, 50, F0)
    cl = YT / math.tan(math.radians(50)) / (2 * math.pi * F0)
    c = Combline(F0, 50, [YT], [], [cl], tap, tap, None)
    f = np.linspace(F0 * 0.95, F0 * 1.05, 20001)
    qe, fr = qex_da_ritardo(f, c.s11_ingresso(f))
    assert qe == pytest.approx(q, rel=5e-3)
    assert fr == pytest.approx(F0, rel=3e-3)


def test_qex_con_accordo_su_risonatore_disaccordato():
    q = 43.5
    tap = tap_da_qex(q, YT, 50, F0)
    cl = YT / math.tan(math.radians(50)) / (2 * math.pi * F0)
    c = Combline(F0, 50, [YT], [], [cl * 1.02], tap, tap, None)      # vite sbagliata del 2%
    f = np.linspace(F0 * 0.95, F0 * 1.05, 6001)
    from emstudio.filtri.circuito import riduci_porte
    sn = c.sparam_nporte(f)                      # porte: presa, uscita, accordo
    s3 = riduci_porte(sn, [0, 2], {1: np.ones(len(f), complex)})    # uscita aperta
    qe, cacc = qex_con_accordo(f, s3, F0)
    assert qe == pytest.approx(q, rel=0.01)
    assert cacc == pytest.approx(-cl * 0.02, rel=0.05)


def test_qu_da_s21():
    c = Combline(F0, 50, [YT], [], [YT / math.tan(math.radians(50)) / (2 * math.pi * F0)], 0.05, 0.05, 1500)
    f = np.linspace(F0 * 0.9995, F0 * 1.0005, 20001)
    _, s21 = c.sparam(f)
    qu, fp = qu_da_s21(f, s21)
    assert qu == pytest.approx(1500, rel=0.01)
    assert fp == pytest.approx(F0, rel=1e-4)


def test_curva_progetto_fit_e_inversione():
    cur = CurvaProgetto("K(iris)", "iris_w", "K")
    for w in (9, 11, 13, 15, 17):
        cur.aggiungi(w, 0.002 * w ** 1.5)             # K cresce con l'iris
    cur.adatta()
    k_obiettivo = 0.002 * 12 ** 1.5
    assert cur.valore(k_obiettivo) == pytest.approx(12.0, abs=0.05)
    assert cur.residuo_max() < 0.1
    with pytest.raises(ValueError):
        cur.valore(0.5)
    assert cur.valore(0.5, estrapola=True) is not None
    c2 = CurvaProgetto.from_json(cur.to_json())
    assert c2.valore(k_obiettivo) == pytest.approx(cur.valore(k_obiettivo))
    with pytest.raises(ValueError):
        CurvaProgetto("x", "p", "K", [1, 2], [1, 2]).adatta()


@pytest.mark.parametrize("k,errore", [(0.0369, 0.0), (0.0369, 0.03), (0.0125, -0.02)])
def test_k_da_ammettenze_con_porte_sul_gap(k, errore):
    from emstudio.filtri.circuito import riduci_porte
    from emstudio.filtri.estrazione import k_da_ammettenze, s_a_y
    c = _due_risonatori(k)
    c = replace(c, cl=[x * (1 + errore) for x in c.cl])           # risonatori fuori accordo
    f = np.linspace(F0 * 0.90, F0 * 1.10, 2001)
    sn = c.sparam_nporte(f)                                        # [in, out, T1, T2]
    s2 = riduci_porte(sn, [2, 3], {0: np.ones(len(f), complex), 1: np.ones(len(f), complex)})
    e = k_da_ammettenze(f, s2, F0)
    assert e.k == pytest.approx(k, rel=0.03)
    assert math.sqrt(e.f_pari * e.f_dispari) == pytest.approx(F0, rel=1e-5)
    assert e.f_pari < e.f_dispari
    if errore:
        assert np.sign(e.c_accordo) == -np.sign(errore)             # serve meno C se i carichi sono troppo grandi
    y = s_a_y(s2)
    assert np.allclose(y[:, 0, 1], y[:, 1, 0])
