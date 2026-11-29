import os
import textwrap

import numpy as np
import pytest

from emstudio import sweep as sw
from emstudio.templates import microstrip_line


def _S(f, s11_db, s21_db=-1.0):
    S = np.zeros((len(f), 2, 2), complex)
    S[:, 0, 0] = 10 ** (np.asarray(s11_db) / 20)
    S[:, 1, 0] = 10 ** (np.asarray(s21_db) / 20)
    return S


F = np.linspace(1e9, 3e9, 201)


def test_metrics_basic():
    d = -30 + 20 * ((F - 2e9) / 1e9) ** 2 * 5          # minimo a 2 GHz
    S = _S(F, d)
    assert sw.m_fres(F, S) == pytest.approx(2.0, abs=0.02)
    assert sw.m_s11at(F, S, 2e9) == pytest.approx(-30, abs=0.1)
    assert sw.m_s11max(F, S, 1.9e9, 2.1e9) > sw.m_s11min(F, S, 1.9e9, 2.1e9)
    assert sw.m_bw(F, S, -10) > 0
    assert sw.m_bw(F, _S(F, np.full(len(F), -3.0))) == 0.0


def test_metric_errors():
    S = _S(F, np.full(len(F), -5.0))
    with pytest.raises(ValueError):
        sw.m_s11max(F, S, 5e9, 6e9)
    with pytest.raises(ValueError):
        sw.m_s21min(F, S[:, :1, :1], 1e9, 2e9)


def test_parse_goal():
    g = sw.parse_goal("S11MAX 2.3 2.5".split())
    assert g.metric == "S11MAX" and g.args == [2.3, 2.5] and g.mode == "MIN"
    g = sw.parse_goal("FRES TARGET 2.4".split())
    assert g.mode == "TARGET" and g.target == 2.4 and g.args == []
    assert sw.parse_goal(["S21MIN", "1", "2"]).mode == "MAX"
    for bad in ([], ["XX"], ["S11MAX", "1"], ["FRES", "BOH"], ["FRES", "TARGET"]):
        with pytest.raises(ValueError):
            sw.parse_goal(bad)


def test_goal_cost():
    g = sw.Goal("FRES", [], "TARGET", 2.0)
    assert g.cost(2.3) == pytest.approx(0.3)
    assert sw.Goal("BW", [], "MAX").cost(0.5) == -0.5


def _ev_quadratic(params):
    """Risonanza a f0 = 2 + (x-1.5)^2 GHz: FRES target 2.0 -> x = 1.5."""
    f0 = 2e9 + (params["x"] - 1.5) ** 2 * 1e9
    d = -30 + 40 * ((F - f0) / 1e9) ** 2
    return F, _S(F, d), "run"


def test_sweep_grid_and_best():
    g = sw.Goal("FRES", [], "TARGET", 2.0)
    res = sw.run_sweep(_ev_quadratic, {"x": [0.0, 1.0, 1.5, 2.0]}, g)
    assert len(res.points) == 4 and res.best.params["x"] == 1.5
    two = sw.run_sweep(_ev_quadratic, {"x": [1.0, 2.0], "y": [1, 2, 3]}, g)
    assert len(two.points) == 6


def test_sweep_failed_point_does_not_stop():
    def ev(p):
        if p["x"] == 1:
            raise RuntimeError("boom")
        return _ev_quadratic(p)
    res = sw.run_sweep(ev, {"x": [0, 1, 1.5]}, sw.Goal("FRES", [], "TARGET", 2.0))
    assert [bool(p.error) for p in res.points] == [False, True, False]
    assert res.best.params["x"] == 1.5


def test_sweep_stop_and_callback():
    ctl = sw._Ctl()
    seen = []

    def cb(k, n, p):
        seen.append(k)
        if k == 2:
            ctl.stop.set()
    res = sw.run_sweep(_ev_quadratic, {"x": [0, 1, 2, 3]}, sw.Goal("FRES", [], "MIN"), on_point=cb, ctl=ctl)
    assert res.stopped and len(res.points) == 2 and seen == [1, 2]


def test_optimize_finds_minimum():
    g = sw.Goal("FRES", [], "TARGET", 2.0)
    res = sw.run_optimize(_ev_quadratic, ["x"], [0.5], [(0.0, 3.0)], g, max_evals=40)
    assert res.best.params["x"] == pytest.approx(1.5, abs=0.1)
    assert all(0.0 <= p.params["x"] <= 3.0 for p in res.points)
    assert len(res.points) <= 40


def test_optimize_respects_bounds_and_start_outside():
    g = sw.Goal("FRES", [], "TARGET", 2.0)
    res = sw.run_optimize(_ev_quadratic, ["x"], [10.0], [(0.0, 1.0)], g, max_evals=15)
    assert all(0.0 <= p.params["x"] <= 1.0 for p in res.points)


def test_save_csv(tmp_path):
    res = sw.run_sweep(_ev_quadratic, {"x": [1.0, 1.5]}, sw.Goal("FRES", [], "MIN"))
    p = str(tmp_path / "s.csv")
    res.save_csv(p)
    rows = open(p, encoding="utf-8").read().splitlines()
    assert rows[0].startswith("x;valore") and len(rows) == 3


FAKE = textwrap.dedent("""
    import argparse, os, numpy as np
    ap = argparse.ArgumentParser(); ap.add_argument('--sim-path'); ap.add_argument('--excite', nargs='*')
    a = ap.parse_args()
    f = np.linspace(1e9, 3e9, 21)
    S = np.zeros((21, 2, 2), complex); S[:, 0, 0] = 0.1
    np.savez(os.path.join(a.sim_path, 'sparams.npz'), f=f, S=S, z0=np.full((21, 2), 50.0))
    print('EMSTUDIO_DONE', flush=True)
""")


def test_run_evaluator_with_fake_script(tmp_path):
    p = microstrip_line()
    p.params = {"w": 3.0}
    ev = sw.RunEvaluator(p, str(tmp_path), script_override=FAKE)
    f, S, run = ev({"w": 4.0})
    assert len(f) == 21 and os.path.isdir(run)
    g = sw.Goal("S11AT", [2.0])
    assert g.value(f, S) == pytest.approx(-20.0, abs=0.1)


def test_run_evaluator_failure(tmp_path):
    ev = sw.RunEvaluator(microstrip_line(), str(tmp_path), script_override="import sys; sys.exit(2)")
    with pytest.raises(RuntimeError):
        ev({})


def test_study_thread(tmp_path):
    out = []
    t = sw.StudyThread(lambda ctl: sw.run_sweep(_ev_quadratic, {"x": [1, 2]}, sw.Goal("FRES", [], "MIN"), ctl=ctl),
                       out.append)
    t.start()
    t.join(5)
    assert len(out) == 1 and isinstance(out[0], sw.StudyResult)
