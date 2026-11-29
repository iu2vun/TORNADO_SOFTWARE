import math

import pytest

from emstudio.filtri import qu
from emstudio.filtri.sintesi import (Specifica, cheb_g, kij, perdita_centro_banda, progetta, qex,
                                     qu_da_filtro, ripple_da_rl, stima_ordine)


def test_ripple_da_rl():
    assert ripple_da_rl(20) == pytest.approx(0.0436, abs=1e-4)


def test_swanson_n6_wimax():
    # pag. 36: N=6, BW=2.326%, ripple 0.044 dB
    g = cheb_g(6, 0.044)
    assert qex(g, 0.02326) == pytest.approx(42.81, rel=3e-3)
    k = kij(g, 0.02326)
    assert k[0] == pytest.approx(0.01961, rel=3e-3)
    assert k[1] == pytest.approx(0.01421, rel=3e-3)
    assert k[2] == pytest.approx(0.01357, rel=3e-3)


def test_swanson_ordine_pag28():
    # rejection 30, RL 25, S=2 -> 5.33
    assert stima_ordine(25, 30, 2.0) == pytest.approx(5.33, abs=0.01)


def test_caso_4400_4600():
    p = progetta(Specifica(4400e6, 4600e6, 20, 50, 4300e6, 4700e6, qu=500))
    assert p.f0 == pytest.approx(4499e6, rel=1e-4)
    assert p.bw == pytest.approx(0.04446, rel=1e-3)
    assert p.n_reale == pytest.approx(6.64, abs=0.02)
    assert p.n == 7
    assert p.qex == pytest.approx(22.7, abs=0.05)
    assert p.k[0] == pytest.approx(0.0369, abs=5e-5) and p.k[-1] == pytest.approx(p.k[0])
    assert p.k[1] == pytest.approx(0.0266, abs=5e-5)
    assert p.k[2] == pytest.approx(0.0251, abs=5e-5)
    assert p.il0_db == pytest.approx(1017 / 500, rel=0.01)


def test_margine_porta_a_n8():
    p = progetta(Specifica(4400e6, 4600e6, 20, 50, 4300e6, 4700e6, margine_rl_db=5))
    assert p.n_reale == pytest.approx(7.08, abs=0.02) and p.n == 8


def test_n_imposto_e_errori():
    assert progetta(Specifica(2.4e9, 2.4035e9, 20, n=4)).n == 4
    with pytest.raises(ValueError):
        progetta(Specifica(2.4e9, 2.4035e9, 20))
    with pytest.raises(ValueError):
        stima_ordine(20, 40, 1.0)


def test_qu_filtro_pag69():
    assert qu_da_filtro(3.44, 16.66, 0.31) == pytest.approx(5047, rel=2e-3)


def test_qu_coax():
    assert qu.z0_coax_quadro(35, 10) == pytest.approx(79.9, abs=0.5)      # pag. 30
    q = qu.qu_coax_quadro(3.44e9, 0.035, 0.010, qu.SIGMA["argento_depositato"])
    assert 5000 < q < 12000
    D, d = qu.lato_per_qu(3.44e9, q, qu.SIGMA["argento_depositato"], rapporto=3.5)
    assert D > 0 and d == pytest.approx(D / 3.5)
    assert qu.qu_coax_quadro(3.44e9, D, d, qu.SIGMA["argento_depositato"]) == pytest.approx(q, rel=1e-6)
