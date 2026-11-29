import numpy as np
import pytest

h5py = pytest.importorskip("h5py")
from emstudio import fields as fl
from emstudio.generate import generate_script
from emstudio.model import Monitor, Project
from emstudio.templates import microstrip_line


def _write(path, shape_fn, nx=4, ny=3, nz=1):
    rng = np.random.default_rng(1)
    A = rng.normal(size=(nx, ny, nz, 3))
    B = rng.normal(size=(nx, ny, nz, 3))
    with h5py.File(path, "w") as h:
        m = h.create_group("Mesh")
        m["x"], m["y"], m["z"] = np.arange(nx) * 1.0, np.arange(ny) * 2.0, np.array([5.0])[:nz] if nz == 1 else np.arange(nz)
        fd = h.create_group("FieldData/FD")
        fd["f0_real"], fd["f0_imag"] = shape_fn(A), shape_fn(B)
    return A + 1j * B


@pytest.mark.parametrize("fn", [lambda a: a, lambda a: np.transpose(a, (3, 2, 1, 0)),
                                lambda a: np.transpose(a, (3, 0, 1, 2)), lambda a: np.transpose(a, (2, 1, 0, 3))])
def test_read_layouts(tmp_path, fn):
    p = str(tmp_path / "mon1_E.h5")
    F = _write(p, fn)
    d = fl.read_dump(p, kind="E")
    assert d.F.shape == (4, 3, 1, 3) and np.allclose(d.F, F)
    assert d.plane_axis() == 2


def test_read_bad(tmp_path):
    p = str(tmp_path / "x.h5")
    with h5py.File(p, "w") as h:
        h["Mesh/x"], h["Mesh/y"], h["Mesh/z"] = np.arange(2.0), np.arange(2.0), np.arange(2.0)
        h["FieldData/FD/f0_real"] = np.zeros((5, 5))
        h["FieldData/FD/f0_imag"] = np.zeros((5, 5))
    with pytest.raises(ValueError):
        fl.read_dump(p)


def test_slice_and_scalar(tmp_path):
    p = str(tmp_path / "v.h5")
    F = _write(p, lambda a: a, 4, 3, 2)
    d = fl.read_dump(p)
    assert d.plane_axis() is None
    u, v, F2, ax, rest = fl.slice2d(d, 2, 1)
    assert F2.shape == (4, 3, 3) and np.allclose(F2, F[:, :, 1, :])
    s = fl.scalar(F2, 0.0)
    assert s.shape == (4, 3)
    assert np.allclose(fl.scalar(F2, np.pi), -s)
    with pytest.raises(ValueError):
        fl.slice2d(d)


def test_find_dumps(tmp_path):
    import os
    os.makedirs(tmp_path / "exc1")
    for n in ("mon1_E.h5", "mon2_H.h5", "other.h5"):
        (tmp_path / "exc1" / n).write_bytes(b"")
    assert sorted(fl.find_dumps(str(tmp_path))) == [1, 2]


def test_monitor_in_project_and_script():
    p = microstrip_line()
    p.monitors.append(Monitor("campoE", "E", 2e9, "z", 0.5))
    q = Project.from_dict(p.to_dict())
    assert q.monitors[0].name == "campoE"
    s = generate_script(q)
    assert "MONITORS = [('campoE', 'E', 2000000000.0, 'z', 0.5)]" in s and "AddDump" in s
    compile(s, "s", "exec")


def test_monitor_validation():
    p = microstrip_line()
    p.monitors = [Monitor("a b", "X", 99e9, "q")]
    assert len(p.validate()) >= 3
    p.monitors = [Monitor("a", "E", 2e9, "vol"), Monitor("a", "H", 2e9, "x")]
    assert any("duplicato" in e for e in p.validate())
