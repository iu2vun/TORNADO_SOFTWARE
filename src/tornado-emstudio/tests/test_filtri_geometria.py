import math
import sys

import numpy as np
import pytest

from emstudio.filtri import qu as _qu
from emstudio.filtri.circuito import completa_s_simmetrica, riduci_porte
from emstudio.filtri.geometria import (Geo, cap_disco, filtro_completo, gap_per_capacita, geo_da_verificato,
                                       geo_iniziale, modello_k, modello_qex, porte_da_eccitare, specchio_porte)
from emstudio.filtri.sintesi import Specifica
from emstudio.filtri.verifica import progetta_verificato
from emstudio.generate import generate_script


@pytest.fixture(scope="module")
def geo():
    return geo_iniziale(4.499e9, 7, 20.0, 5.5, 50.0)


def test_geo_iniziale_coerente(geo):
    assert geo.theta0() == pytest.approx(50.0, rel=1e-3)
    assert geo.L == pytest.approx(9.25, abs=0.05)
    z0 = _qu.z0_coax_quadro(geo.W, geo.d)
    c = 1 / (math.tan(math.radians(50)) * 2 * math.pi * 4.499e9 * z0)
    assert cap_disco(geo.d / 2, geo.gap) == pytest.approx(c, rel=1e-6)
    assert geo.H == pytest.approx(geo.L + geo.gap)


def test_gap_diminuisce_con_la_capacita():
    assert gap_per_capacita(1e-12, 3) < gap_per_capacita(0.3e-12, 3)
    with pytest.raises(Exception):
        gap_per_capacita(1e-18, 3)


def test_modelli_validi_e_script(geo):
    for p in (modello_k(geo), modello_qex(geo), filtro_completo(geo), filtro_completo(geo, True)):
        assert p.validate() == []
        compile(generate_script(p), "simula.py", "exec")


def test_modello_k_parametrico(geo):
    p = modello_k(geo, iris=8.0)
    assert p.params["iris"] == 8.0 and len(p.ports) == 2
    r = p.resolved({"iris": 12.0})
    setti = [q for q in r.primitives if q.name.startswith("setto")]
    assert setti[0].p2[1] == pytest.approx((geo.B - 12.0) / 2)
    assert setti[1].p1[1] == pytest.approx((geo.B + 12.0) / 2)
    assert [q for q in p.primitives if q.name.startswith("risonatore")].__len__() == 2


def test_modello_qex_parametrico(geo):
    p = modello_qex(geo, tap_h=3.0)
    assert p.params["tap_h"] == 3.0
    r = p.resolved({"tap_h": 5.0})
    filo = [q for q in r.primitives if q.name.startswith("filo")][0]
    assert (filo.p1[2] + filo.p2[2]) / 2 == pytest.approx(5.0)
    assert [pt.kind for pt in p.ports] == ["lumped", "lumped"]
    assert p.ports[0].direction == "x" and p.ports[1].direction == "z"


def test_filtro_completo_struttura(geo):
    p = filtro_completo(geo, porte_accordo=True)
    assert [pt.number for pt in p.ports] == list(range(1, 10))
    assert sum(1 for q in p.primitives if q.name.startswith("risonatore")) == 7
    assert sum(1 for q in p.primitives if q.name.startswith("setto")) == 12
    assert all(f"iris{j}" in p.params for j in range(1, 7))
    lo, hi = p.resolved().bbox()
    assert hi[0] == pytest.approx(geo.lung_tot)
    # porte di accordo nel gap di ogni risonatore
    for i, pt in enumerate(p.ports[2:]):
        assert pt.start[2] == pytest.approx(geo.L) and pt.stop[2] == pytest.approx(geo.H)
        assert (pt.start[0] + pt.stop[0]) / 2 == pytest.approx(geo.xc(i))
    with pytest.raises(ValueError):
        filtro_completo(Geo(4.5e9, 3, 20, 20, 5, 9, 3, iris=[5]))


def test_porte_da_eccitare_e_specchio():
    assert porte_da_eccitare(7) == [1, 3, 4, 5, 6]
    assert porte_da_eccitare(6) == [1, 3, 4, 5]
    assert specchio_porte(3) == [1, 0, 4, 3, 2]


def test_ricostruzione_s_da_meta_porte():
    from dataclasses import replace
    from emstudio.filtri.circuito import equiripple, progetta_circuito
    from emstudio.filtri.sintesi import progetta
    pr = progetta(Specifica(4400e6, 4600e6, 20, n=5))
    c = replace(equiripple(progetta_circuito(pr, 50, 77, None), 4.4e9, 4.6e9, ripple_db=pr.ripple_db).circuito, qu=None)
    f = np.linspace(4.3e9, 4.7e9, 51)
    S = c.sparam_nporte(f)
    ecc = [p - 1 for p in porte_da_eccitare(c.n)]
    S2 = completa_s_simmetrica(S[:, :, ecc], ecc, specchio_porte(c.n))
    assert np.abs(S2 - S).max() < 1e-9
    with pytest.raises(ValueError):
        completa_s_simmetrica(S[:, :, [0]], [0], specchio_porte(c.n))


def test_geo_da_verificato():
    sp = Specifica(4400e6, 4600e6, 20, 50, 4300e6, 4700e6, qu=1500)
    pv = progetta_verificato(sp)
    g = geo_da_verificato(pv, 1500, _qu.SIGMA["argento_depositato"])
    assert g.n == 7 and len(g.iris) == 6
    assert g.W / g.d == pytest.approx(3.6, rel=1e-6)
    assert 0 < g.tap_h < g.L
    q = _qu.qu_coax_quadro(4.499e9, g.W * 1e-3, g.d * 1e-3, _qu.SIGMA["argento_depositato"])
    assert q == pytest.approx(1500, rel=1e-3)
