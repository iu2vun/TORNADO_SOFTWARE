import numpy as np
import pytest

from emstudio.filtri.sintesi import Specifica, progetta, stima_ordine
from emstudio.filtri.verifica import progetta_verificato


def test_tesi_fyp_ordine_e_perdita():
    # Tesi FYP (824-849 MHz, 60 dB a 800/869): la formula da' 5.92 -> N=6, ma la skirt a 869 non basta
    assert stima_ordine(20, 60, 69 / 25) == pytest.approx(5.92, abs=0.01)
    sp = Specifica(824e6, 849e6, 20, 60, 800e6, 869e6, qu=2160, il_max_db=1.0)
    p = progetta(sp)
    assert p.n == 6 and p.f0 == pytest.approx(836.4e6, rel=1e-4)
    assert sum(p.g[1:7]) == pytest.approx(8.396, abs=0.01)     # somma g del prototipo a scala
    r = progetta_verificato(sp, theta0=45)
    assert r.n_formula == 6 and r.progetto.n == 7              # N=6 dava 57.4 dB a 869 MHz
    assert r.verifica.rej_hi_db >= 60 and r.verifica.rej_lo_db >= 60
    assert not r.verifica.ok and r.verifica.qu_necessario > 2160    # la perdita ai bordi chiede Qu > 2160
    assert "N=6" in r.storia[0]


def test_4400_4600_rispetta_tutto():
    sp = Specifica(4400e6, 4600e6, 20, 50, 4300e6, 4700e6, qu=1500)
    r = progetta_verificato(sp)
    assert r.progetto.n == 7 and r.verifica.ok
    assert r.verifica.rl_db >= 20 and min(r.verifica.rej_lo_db, r.verifica.rej_hi_db) >= 50
    assert r.verifica.il_centro_db == pytest.approx(r.progetto.il0_db, rel=0.1)
    assert r.verifica.il_max_banda_db > 1.8 * r.verifica.il_centro_db


def test_n_imposto_non_sale():
    sp = Specifica(4400e6, 4600e6, 20, 50, 4300e6, 4700e6, n=5)
    r = progetta_verificato(sp)
    assert r.progetto.n == 5 and not r.verifica.ok and len(r.storia) == 1
