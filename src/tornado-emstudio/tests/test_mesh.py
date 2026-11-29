import numpy as np
import pytest

from emstudio.mesh import base_resolution, domain, generate_mesh, mesh_stats
from emstudio.model import Primitive
from emstudio.templates import microstrip_line, microstrip_stub


def _has(lines, v, tol=1e-9):
    return bool(np.min(np.abs(np.asarray(lines) - v)) < tol)


@pytest.fixture(scope="module")
def line():
    p = microstrip_line()
    return p, generate_mesh(p)


def test_monotonic_and_domain(line):
    p, m = line
    lo, hi = domain(p)
    for i, a in enumerate("xyz"):
        d = np.diff(m[a])
        assert (d > 0).all()
        assert m[a][0] == pytest.approx(lo[i]) and m[a][-1] == pytest.approx(hi[i])


def test_max_cell_and_grading(line):
    p, m = line
    base = base_resolution(p)
    for a in "xyz":
        d = np.diff(m[a])
        assert d.max() <= base * 1.0001
        r = d[1:] / d[:-1]
        assert max(r.max(), (1 / r).max()) <= p.mesh.grading * 1.6


def test_sheet_and_substrate_on_lines(line):
    p, m = line
    h = p.primitives[0].p2[2]
    assert _has(m["z"], 0.0) and _has(m["z"], h)
    assert np.sum((np.asarray(m["z"]) > 0) & (np.asarray(m["z"]) < h)) >= 3   # >= 4 celle


def test_edge_rule_one_third(line):
    p, m = line
    w = p.ports[0].stop[1] * 2
    y = np.asarray(m["y"])
    e = w / 2                               # bordo destro della traccia
    above = y[y > e].min() - e              # linea fuori
    below = e - y[y < e].max()              # linea dentro
    assert above == pytest.approx(below / 2, rel=0.02)   # r/3 fuori, 2r/3 dentro


def test_edge_rule_disabled():
    p = microstrip_line()
    p.mesh.edge_refinement = False
    m = generate_mesh(p)
    w = p.ports[0].stop[1] * 2
    assert _has(m["y"], w / 2) and _has(m["y"], -w / 2)


def test_stub_polygon_edges():
    p = microstrip_stub()
    m = generate_mesh(p)
    assert len(m["x"]) > 20
    # la punta dello stub (bordo orizzontale) ha le sue due linee 1/3-2/3
    top = max(q[1] for q in p.primitives[2].points)
    y = np.asarray(m["y"])
    assert y[y > top].min() - top < top - y[y < top].max()


def test_finer_at_higher_frequency():
    a, b = microstrip_line(f2=3e9), microstrip_line(f2=6e9)
    assert mesh_stats(b, generate_mesh(b))["cells"] > mesh_stats(a, generate_mesh(a))["cells"]


def test_fixed_lines_and_stats():
    p = microstrip_line()
    p.mesh.fixed["x"] = [7.123]
    m = generate_mesh(p)
    assert _has(m["x"], 7.123)
    s = mesh_stats(p, m)
    assert s["cells"] == s["nx"] * s["ny"] * s["nz"] and s["dt_courant"] > 0


def test_sphere_and_cylinder_dielectric_and_metal():
    p = microstrip_line()
    p.materials.append(type(p.materials[1])("aria2", "dielectric", eps_r=2.0))
    p.primitives.append(Primitive("cylinder", "aria2", "cil", p1=[10, 0, 2], p2=[10, 0, 6], radius=2))
    p.primitives.append(Primitive("sphere", "PEC", "sfera", center=[20, 0, 8], radius=1.5))
    assert p.validate() == []
    m = generate_mesh(p)
    assert _has(m["z"], 6.0) and _has(m["x"], 8.0)
