import math

import pytest
from shapely.geometry import Polygon

from emstudio import synth as sy
from emstudio.generate import generate_script
from emstudio.templates import msl_eeff, msl_z0, msl_synth


def test_cheb_g_tables():
    g = sy.cheb_g(3, 0.1)
    assert g == pytest.approx([1.0, 1.0316, 1.1474, 1.0316, 1.0], abs=2e-4)
    g2 = sy.cheb_g(2, 0.5)
    assert g2[1] == pytest.approx(1.4029, abs=2e-3) and g2[2] == pytest.approx(0.7071, abs=2e-3)
    assert g2[3] == pytest.approx(1.9841, abs=3e-3)        # n pari: carico diverso da 1
    with pytest.raises(ValueError):
        sy.cheb_g(0, 0.1)


def test_coupled_impedances_symmetric_and_ordered():
    z = sy.coupled_impedances(sy.cheb_g(3, 0.1), 0.1)
    assert len(z) == 4
    assert z[0] == pytest.approx(z[3]) and z[1] == pytest.approx(z[2])
    assert all(ze > 50 > zo > 0 for ze, zo in z)
    assert z[0][0] - z[0][1] > z[1][0] - z[1][1]            # accoppiamento piu' forte agli estremi


@pytest.mark.parametrize("w,h,er", [(3.0, 1.55, 4.3), (1.0, 1.0, 9.8), (0.5, 1.0, 2.2)])
def test_single_line_vs_hammerstad(w, h, er):
    z, ee = sy.single_z(w, h, er)
    assert z == pytest.approx(msl_z0(w, h, er), rel=0.04)
    assert ee == pytest.approx(msl_eeff(w, h, er), rel=0.02)


def test_coupled_modes():
    ze, zo, ee, eo = sy.coupled_z(2.0, 0.5, 1.55, 4.3)
    assert ze > zo and ee > eo
    ze2, zo2, *_ = sy.coupled_z(2.0, 4.0, 1.55, 4.3)
    assert ze2 - zo2 < ze - zo                               # fessura piu' larga, meno accoppiamento
    assert ze * zo < 60 ** 2 * 2                             # sanita'


def test_solve_section_roundtrip():
    w, s, err = sy.solve_section(*sy.coupled_z(2.2, 0.6, 1.55, 4.3)[:2], 1.55, 4.3)
    assert err < 0.01
    assert w == pytest.approx(2.2, rel=0.08) and s == pytest.approx(0.6, rel=0.1)


def test_chebyshev_filter_project():
    p = sy.chebyshev_filter(f0=2.4e9, fbw=0.15, n=2, ripple=0.1)
    assert p.validate() == []
    assert len(p.ports) == 2 and len(p.primitives) == 2 + 4
    compile(generate_script(p), "s", "exec")
    els = [Polygon(pr.points) for pr in p.primitives[2:]]
    assert all(e.is_valid for e in els)
    # elementi consecutivi: si sovrappongono in x (accoppiamento) ma non si toccano (fessura)
    for a, b in zip(els, els[1:]):
        ax, bx = a.bounds, b.bounds
        assert min(ax[2], bx[2]) - max(ax[0], bx[0]) > 1.0
        assert a.distance(b) > 0.05
    # le porte stanno sulle linee di accesso e dentro il substrato
    sub = p.primitives[0]
    for pt in p.ports:
        assert sub.p1[1] < pt.start[1] < pt.stop[1] < sub.p2[1]
    lq = float(p.notes.split("lambda_g/4 = ")[1].split(" ")[0])
    assert 15 < lq < 22


def test_chebyshev_errors():
    with pytest.raises(ValueError):
        sy.chebyshev_filter(fbw=0.9)
