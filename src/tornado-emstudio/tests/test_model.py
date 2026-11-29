import json

import numpy as np
import pytest

from emstudio.model import Primitive, Project
from emstudio.templates import microstrip_line, microstrip_stub, msl_synth, msl_z0
from emstudio.touchstone import read_touchstone, write_touchstone


def test_roundtrip_json(tmp_path):
    p = microstrip_stub()
    f = tmp_path / "a.emsp"
    p.save(str(f))
    q = Project.load(str(f))
    assert q.to_dict() == p.to_dict()
    assert q.primitives[2].points == p.primitives[2].points
    assert json.load(open(f))["schema"] == 1


def test_unknown_keys_ignored():
    d = microstrip_line().to_dict()
    d["campo_futuro"] = 1
    d["mesh"]["altro"] = 2
    Project.from_dict(d)


def test_newer_schema_rejected():
    d = microstrip_line().to_dict()
    d["schema"] = 99
    with pytest.raises(ValueError):
        Project.from_dict(d)


def test_templates_valid():
    assert microstrip_line().validate() == []
    assert microstrip_stub().validate() == []


def test_validation_errors():
    p = microstrip_line()
    p.primitives[0].material = "boh"
    p.ports[0].number = 5
    p.frequency.start = p.frequency.stop
    e = "\n".join(p.validate())
    assert "inesistente" in e and "numerate" in e and "banda" in e


def test_msl_synthesis():
    for z in (30, 50, 75, 100):
        w = msl_synth(z, 1.55, 4.3)
        assert msl_z0(w, 1.55, 4.3) == pytest.approx(z, rel=0.02)


def test_polygon_plane_axes_cyclic():
    pr = Primitive("polygon", "m", points=[[0, 0], [1, 0], [1, 2]], axis="y", elevation=5)
    assert pr.plane_axes() == (2, 0)
    lo, hi = pr.bbox()
    assert lo == [0, 5, 0] and hi == [2, 5, 1]


@pytest.mark.parametrize("n", [1, 2, 3, 5])
@pytest.mark.parametrize("fmt", ["RI", "MA", "DB"])
def test_touchstone_roundtrip(tmp_path, n, fmt):
    rng = np.random.default_rng(n)
    f = np.linspace(1e9, 2e9, 7)
    S = 0.5 * (rng.normal(size=(7, n, n)) + 1j * rng.normal(size=(7, n, n)))
    path = str(tmp_path / f"x.s{n}p")
    write_touchstone(path, f, S, 50.0, fmt)
    f2, S2, z0 = read_touchstone(path)
    assert z0 == 50.0 and np.allclose(f, f2)
    assert np.allclose(S, S2, atol=1e-6)


def test_touchstone_2port_order(tmp_path):
    S = np.zeros((1, 2, 2), complex)
    S[0, 1, 0] = 0.25  # S21
    path = str(tmp_path / "t.s2p")
    write_touchstone(path, np.array([1e9]), S, 50.0, "RI")
    vals = open(path).read().split("\n")[-2].split()
    assert float(vals[3]) == 0.25   # terzo valore = Re(S21)... dopo f e S11 (2 numeri)


def test_farfield_validation_and_roundtrip():
    p = microstrip_line()
    p.farfield.enabled, p.farfield.freqs = True, [9e9]
    assert any("fuori dalla banda" in e for e in p.validate())
    p.farfield.freqs = [1e9]
    assert p.validate() == []
    q = Project.from_dict(p.to_dict())
    assert q.farfield.enabled and q.farfield.freqs == [1e9]


def test_patch_and_filter_templates():
    from emstudio.mesh import generate_mesh
    from emstudio.templates import coupled_line_filter, patch_antenna, patch_design
    W, L, ee = patch_design(2.45e9, 4.3, 1.55)
    assert 36 < W < 39 and 28 < L < 30 and 3.5 < ee < 4.0
    p = patch_antenna()
    assert p.validate() == [] and p.farfield.enabled
    f = coupled_line_filter(n_res=4)
    assert f.validate() == [] and len(f.primitives) == 2 + 4 + 2
    # i risonatori adiacenti si sovrappongono per lambda/4 e sono separati dalla fessura
    r1, r2 = f.primitives[3].bbox(), f.primitives[4].bbox()
    assert r2[0][0] < r1[1][0] and r2[0][1] > r1[1][1]
    for q in (p, f):
        m = generate_mesh(q)
        assert len(m["x"]) > 10


def test_lamina_conduttiva():
    import pytest
    from emstudio.model import Material, Primitive, Project
    from emstudio.generate import generate_script
    from emstudio.templates import cavity_box
    p = cavity_box()
    p.materials.append(Material("rame", "sheet", kappa=5.8e7))
    p.primitives.append(Primitive("box", "rame", "parete", p1=[0, 0, 0], p2=[30, 0, 25]))
    assert p.validate() == []
    s = generate_script(p)
    assert "AddConductingSheet('rame', conductivity=" in s
    assert Material("m", "sheet", kappa=5.8e7).sheet_thickness(4.5e9) == pytest.approx(0.99e-6, rel=0.02)
    p.primitives.append(Primitive("cylinder", "rame", "tubo", p1=[1, 1, 1], p2=[1, 1, 5], radius=1))
    assert any("lamina conduttiva vale solo" in e for e in p.validate())
    q = Project.from_dict(p.to_dict())
    assert q.material("rame").kind == "sheet"
