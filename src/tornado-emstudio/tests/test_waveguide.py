import numpy as np
import pytest

from emstudio import templates as tp
from emstudio.generate import generate_script
from emstudio.mesh import generate_mesh


def test_cutoff_wr90():
    assert tp.wg_cutoff(22.86, 10.16) == pytest.approx(6.557e9, rel=1e-3)
    m = tp.wg_modes(22.86, 10.16, 4)
    assert [x[0] for x in m][:3] == ["TE10", "TE20", "TE01"]


def test_cavity_modes_known():
    # cubo di lato 1 m: primo modo TE101 -> c/(sqrt(2))/ ... = 212.1 MHz
    m = tp.cavity_modes(1000, 1000, 1000, 3)
    assert m[0][1] == pytest.approx(299792458 * np.sqrt(2) / 2, rel=1e-6)
    assert sum(1 for x in m if x[1] == m[0][1]) >= 1


@pytest.mark.parametrize("kw", [dict(), dict(iris=10.0), dict(wr="WR28", length=20)])
def test_waveguide_valid_and_generates(kw):
    p = tp.waveguide_section(**kw)
    assert p.validate() == []
    compile(generate_script(p), "s", "exec")
    m = generate_mesh(p)
    assert abs(m["x"][-1] - p.primitives[0].p2[0]) < 1e-9       # dominio = guida (padding 0)


def test_waveguide_errors():
    with pytest.raises(ValueError):
        tp.waveguide_section("WRXX")
    with pytest.raises(ValueError):
        tp.waveguide_section(iris=50)


def test_cavity_valid():
    p = tp.cavity_box()
    assert p.validate() == []
    assert p.frequency.start < tp.cavity_modes(30, 20, 25, 1)[0][1] < p.frequency.stop
    compile(generate_script(p), "s", "exec")
