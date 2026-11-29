import math
from dataclasses import replace

import numpy as np
import pytest

from emstudio.filtri.circuito import (Combline, equiripple, gamma_condensatore, port_tuning,
                                      progetta_circuito, qex_numerico, riduci_porte, ritardo_gruppo,
                                      tap_da_qex, _k_coppia, ym_da_k)
from emstudio.filtri.sintesi import Specifica, progetta

F0 = 4.499e9
YT = 1 / 77


def _banda(f, a, b):
    return (f >= a) & (f <= b)


@pytest.mark.parametrize("theta", [20, 50, 90])
def test_qu_indipendente_dalla_lunghezza(theta):
    cl = YT / math.tan(math.radians(theta)) / (2 * math.pi * F0) if theta < 90 else 0.0
    c = Combline(F0, theta, [YT], [], [cl], 0.05, 0.05, 1500)
    f = np.linspace(F0 * 0.9995, F0 * 1.0005, 20001)
    _, s21 = c.sparam(f)
    mag = np.abs(s21)
    i = int(np.argmax(mag))
    sel = f[mag >= mag[i] / math.sqrt(2)]
    ql = f[i] / (sel[-1] - sel[0])
    a = 1 / mag[i]
    assert ql * a / (a - 1) == pytest.approx(1500, rel=5e-3)


def test_qex_della_presa():
    for q in (15.0, 22.7, 43.5):
        tap = tap_da_qex(q, YT, 50, F0)
        cl = YT / math.tan(math.radians(50)) / (2 * math.pi * F0)
        c = Combline(F0, 50, [YT], [], [cl], tap, tap, None)
        qn, fr = qex_numerico(c)
        assert qn == pytest.approx(q, rel=2e-3)
        assert fr == pytest.approx(F0, rel=3e-3)   # la presa sposta di poco il picco


def test_qex_cala_con_la_presa():
    assert tap_da_qex(15, YT, 50, F0) > tap_da_qex(45, YT, 50, F0)


def test_k_da_ym():
    for k in (0.01, 0.0369):
        ym = ym_da_k(k, YT, 50, F0)
        assert _k_coppia(YT, ym, 50, F0) == pytest.approx(k, rel=1e-6)
    assert ym_da_k(0.04, YT, 50, F0) > ym_da_k(0.02, YT, 50, F0)


@pytest.fixture(scope="module")
def filtro_4500():
    pr = progetta(Specifica(4400e6, 4600e6, 20, 50, 4300e6, 4700e6, qu=1500))
    c = progetta_circuito(pr, 50, 77, 1500)
    return pr, equiripple(c, 4.4e9, 4.6e9, ripple_db=pr.ripple_db)


def test_equiripple_rispetta_le_specifiche(filtro_4500):
    pr, e = filtro_4500
    assert e.rl_db >= 20.0
    assert e.ripple_picchi >= pr.n
    f = np.linspace(4.0e9, 5.0e9, 4001)
    _, s21 = replace(e.circuito, qu=None).sparam(f)
    a = -20 * np.log10(np.abs(s21))
    assert a[np.argmin(abs(f - 4.3e9))] >= 50.0
    assert a[np.argmin(abs(f - 4.7e9))] >= 50.0
    assert a[np.argmin(abs(f - 4.7e9))] > a[np.argmin(abs(f - 4.3e9))]    # lato alto piu' ripido


def test_perdita_a_centro_banda(filtro_4500):
    pr, e = filtro_4500
    f = np.linspace(4.2e9, 4.8e9, 1201)
    _, s21 = replace(e.circuito, qu=1500).sparam(f)
    il = -20 * np.log10(np.abs(s21))
    assert il[np.argmin(abs(f - pr.f0))] == pytest.approx(pr.il0_db, rel=0.06)
    assert il[_banda(f, 4.4e9, 4.6e9)].max() > 1.8 * pr.il0_db        # ai bordi molto di piu'


def test_nporte_coerente_col_due_porte(filtro_4500):
    _, e = filtro_4500
    c = replace(e.circuito, qu=None)
    f = np.linspace(4.3e9, 4.7e9, 201)
    sn = c.sparam_nporte(f)
    red = riduci_porte(sn, [0, 1], {k: np.ones(len(f), complex) for k in range(2, 2 + c.n)})
    s11, s21 = c.sparam(f)
    assert np.abs(red[:, 0, 0] - s11).max() < 1e-8
    assert np.abs(red[:, 1, 0] - s21).max() < 1e-8


def test_port_tuning_recupera_il_disaccordo(filtro_4500):
    _, e = filtro_4500
    c = replace(e.circuito, qu=None)
    f = np.linspace(4.3e9, 4.7e9, 401)
    rng = np.random.default_rng(1)
    cl0 = np.array(c.cl)
    err = cl0 * (1 + rng.uniform(-0.02, 0.02, c.n))
    sm = replace(c, cl=list(err)).sparam_nporte(f)
    aperte = {k: np.ones(len(f), complex) for k in range(2, 2 + c.n)}
    b = _banda(f, 4.4e9, 4.6e9)
    prima = -20 * np.log10(np.abs(riduci_porte(sm, [0, 1], aperte)[b, 0, 0]).max())
    r = port_tuning(f, sm, list(range(2, 2 + c.n)), 4.4e9, 4.6e9)
    assert prima < 10 and r.rl_db >= 20.0
    assert np.allclose(r.capacita, cl0 - err, atol=2e-15)


def test_gamma_condensatore_e_ritardo():
    f = np.array([1e9, 2e9])
    g = gamma_condensatore(f, 0.0)
    assert np.allclose(g, 1.0)
    g = gamma_condensatore(f, 1e-9)
    assert np.allclose(np.abs(g), 1.0)
    # ritardo di un ritardo puro
    fr = np.linspace(1e9, 2e9, 201)
    s = np.exp(-2j * np.pi * fr * 3e-9)
    assert ritardo_gruppo(fr, s) == pytest.approx(np.full(201, 3e-9), rel=1e-6)


def test_fit_accoppiamenti_recupera_i_valori():
    from emstudio.filtri.circuito import adatta_accoppiamenti, modello_accoppiamenti
    f = np.linspace(4.2e9, 4.8e9, 400)
    k = [0.045, 0.031, 0.027, 0.027, 0.031, 0.045]
    m = modello_accoppiamenti(f, 4.5e9, 20.0, k)
    s2 = np.zeros((len(f), 2, 2), complex)
    s2[:, 0, 0], s2[:, 1, 0] = m[:, 0], m[:, 1]
    e = adatta_accoppiamenti(f, s2, 4.5e9, 22.7, [0.037, 0.0266, 0.025, 0.025, 0.0266, 0.037], 4.3e9, 4.7e9)
    assert abs(e.qex - 20.0) < 0.3 and abs(e.f0 / 4.5e9 - 1) < 1e-3
    assert np.allclose(e.k, k, rtol=0.02)


def test_proietta_unitaria_e_reciproca():
    from emstudio.filtri.circuito import proietta_unitaria
    rng = np.random.default_rng(0)
    S = rng.normal(size=(3, 5, 5)) + 1j * rng.normal(size=(3, 5, 5))
    U = proietta_unitaria(S)
    for k in range(3):
        assert np.allclose(U[k] @ U[k].conj().T, np.eye(5), atol=1e-9)
        assert np.allclose(U[k], U[k].T, atol=1e-9)
