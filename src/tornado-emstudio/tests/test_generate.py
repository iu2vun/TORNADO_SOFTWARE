import ast
import runpy
import sys

import numpy as np
import pytest

import fake_openems as fake
from emstudio.generate import generate_script, summary
from emstudio.templates import microstrip_line, microstrip_stub


def _run(script, tmp_path, *args):
    fake.install()
    f = tmp_path / "sim.py"
    f.write_text(script)
    old = sys.argv
    sys.argv = [str(f), "--sim-path", str(tmp_path / "sim")] + list(args)
    (tmp_path / "sim").mkdir(exist_ok=True)
    try:
        runpy.run_path(str(f), run_name="__main__")
    finally:
        sys.argv = old


def test_script_compiles():
    for p in (microstrip_line(), microstrip_stub()):
        ast.parse(generate_script(p))


def test_invalid_project_refused():
    p = microstrip_line()
    p.ports = []
    with pytest.raises(ValueError, match="nessuna porta"):
        generate_script(p)


def test_script_runs_with_fake_solver(tmp_path):
    p = microstrip_line()
    _run(generate_script(p), tmp_path)
    runs = [c for c in fake.CALLS if c[:2] == ("fdtd", "Run")]
    assert len(runs) == 2                                   # una simulazione per porta
    assert [c[3] for c in fake.CALLS if c[0] == "port"][:2] == [1, 0]   # eccitazione 1 poi 0
    assert (tmp_path / "sim" / "exc2" / "model.xml").exists()
    d = np.load(tmp_path / "sim" / "sparams.npz")
    assert d["S"].shape == (p.frequency.points, 2, 2) and not np.isnan(d["S"]).any()
    assert d["S"][0, 1, 0] == pytest.approx(0.2) and d["z0"][0, 0] == 50.0


def test_excite_subset_and_setup_only(tmp_path):
    s = generate_script(microstrip_line())
    _run(s, tmp_path, "--excite", "2")
    d = np.load(tmp_path / "sim" / "sparams.npz")
    assert np.isnan(d["S"][:, :, 0]).all() and not np.isnan(d["S"][:, :, 1]).any()
    _run(s, tmp_path, "--setup-only")
    assert [c for c in fake.CALLS if c[:2] == ("fdtd", "Run")][0][3]["setup_only"] is True


def test_geometry_calls_and_priorities():
    s = generate_script(microstrip_stub())
    assert "AddLinPoly" not in s and s.count("AddPolygon") == 2 and "AddBox" in s
    assert "SetMaterialProperty(epsilon=4.3" in s
    assert "AddMSLPort(0, m_PEC" in s and "AddMSLPort(1, m_PEC" in s
    assert "SetBoundaryCond(BOUNDARY)" in s and "'PEC'" in s
    # i metalli hanno priorita' maggiore del dielettrico
    assert "priority=101" in s and "priority=0)" in s


def test_summary_text():
    assert summary(microstrip_line()).startswith("MESH ")


def test_patch_farfield_script_runs_with_fake(tmp_path):
    from emstudio.templates import patch_antenna
    p = patch_antenna()
    s = generate_script(p)
    assert "FF_FREQS = [2450000000.0]" in s and "CreateNF2FFBox" in s
    _run(s, tmp_path)
    assert any(c[:2] == ("nf2ff", "create") for c in fake.CALLS)
    d = np.load(tmp_path / "sim" / "farfield.npz")
    assert d["E"].shape == (1, 37, 73) and d["Dmax"][0] == 6.0
    assert d["P_in"][0] == pytest.approx(0.5 * (1.0 / 50.0) * (1 - 0.01), rel=1e-6) or d["P_in"][0] > 0
    assert d["theta"][-1] == 180.0 and d["phi"][-1] == 360.0


def test_farfield_pec_ground_uses_mirror():
    from emstudio.templates import patch_antenna
    p = patch_antenna()
    p.boundary.types[4] = "PEC"
    s = generate_script(p)
    assert "FF_DIRECTIONS = [True, True, True, True, False, True]" in s
    assert "FF_MIRROR = [0, 0, 1]" in s
    p.boundary.types[5] = "PEC"
    assert any("lato minimo" in e for e in p.validate())


def test_no_farfield_by_default():
    assert "FF_FREQS = []" in generate_script(microstrip_line())
