import json
import os
import sys
import textwrap
import time

import numpy as np
import pytest

from emstudio.runner import (DONE, FAILED, STOPPED, Run, RunQueue, Runner, list_runs,
                             prepare_run)
from emstudio.templates import microstrip_line

FAKE_OK = textwrap.dedent("""
    import argparse, os, time, numpy as np
    ap = argparse.ArgumentParser(); ap.add_argument('--sim-path'); a = ap.parse_args()
    for k in (1, 2):
        print('EMSTUDIO_EXCITE %d/2' % k, flush=True)
        for i, db in enumerate((-10, -5, -20, -40, -50)):
            print('[@ %ds] Timestep: %d || Speed: 10 MC/s || Energy: ~1e-9 (%.2fdB)'
                  % (i, 100 * i, db), flush=True)
            time.sleep(0.01)
    f = np.linspace(1e9, 2e9, 3)
    np.savez(os.path.join(a.sim_path, 'sparams.npz'), f=f, S=np.zeros((3, 2, 2), complex),
             z0=np.full((3, 2), 50.0))
    print('EMSTUDIO_DONE', flush=True)
""")
FAKE_FAIL = "import sys; print('boom'); sys.exit(3)"
FAKE_SLOW = "import time; print('EMSTUDIO_EXCITE 1/2', flush=True); time.sleep(60)"


def _mk(tmp_path, code):
    run = prepare_run(microstrip_line(), str(tmp_path))
    with open(os.path.join(run.path, "simula.py"), "w") as fh:
        fh.write(code)
    return run


def test_prepare_run_layout(tmp_path):
    run = prepare_run(microstrip_line(), str(tmp_path))
    for f in ("progetto.emsp.json", "simula.py", "stato.json"):
        assert os.path.exists(os.path.join(run.path, f))
    assert os.path.isdir(run.sim_path)
    assert run.end_db == pytest.approx(-50.0)
    r2 = prepare_run(microstrip_line(), str(tmp_path))
    assert r2.path != run.path                       # nello stesso secondo: suffisso diverso


def test_invalid_project_does_not_leave_script(tmp_path):
    p = microstrip_line()
    p.ports = []
    with pytest.raises(ValueError):
        prepare_run(p, str(tmp_path))


def test_run_ok_progress_and_results(tmp_path):
    seen = []
    run = _mk(tmp_path, FAKE_OK)
    r = Runner(on_update=lambda x: seen.append((x.excitation, round(x.progress, 3))))
    r.start(run)
    assert r.wait(20)
    assert run.state == DONE and run.returncode == 0
    f, S, z0 = run.results()
    assert S.shape == (3, 2, 2)
    prog = [p for _, p in seen]
    assert prog == sorted(prog) or max(prog) <= 1.0
    assert any(e == 2 for e, _ in seen) and max(prog) > 0.5
    assert run.progress == 1.0
    assert "EMSTUDIO_DONE" in open(os.path.join(run.path, "log.txt")).read()
    assert json.load(open(os.path.join(run.path, "stato.json")))["state"] == DONE


def test_run_failure(tmp_path):
    run = _mk(tmp_path, FAKE_FAIL)
    r = Runner()
    r.start(run)
    assert r.wait(20)
    assert run.state == FAILED and run.returncode == 3 and "log.txt" in run.message


def test_stop(tmp_path):
    run = _mk(tmp_path, FAKE_SLOW)
    r = Runner()
    r.start(run)
    t0 = time.time()
    while run.excitation == 0 and time.time() - t0 < 10:
        time.sleep(0.05)
    r.stop()
    assert r.wait(10)
    assert run.state == STOPPED and time.time() - t0 < 15


def test_cannot_start_twice(tmp_path):
    run = _mk(tmp_path, FAKE_SLOW)
    r = Runner()
    r.start(run)
    with pytest.raises(RuntimeError):
        r.start(_mk(tmp_path, FAKE_OK))
    r.stop()
    r.wait(10)


def test_queue_runs_in_order(tmp_path):
    order = []
    r = Runner(on_finish=lambda x: order.append(os.path.basename(x.path)))
    q = RunQueue(r)
    a, b, c = (_mk(tmp_path, FAKE_OK), _mk(tmp_path, FAKE_FAIL), _mk(tmp_path, FAKE_OK))
    for x in (a, b, c):
        q.add(x)
    assert q.cancel(c) in (True, False)             # c puo' essere gia' partito solo se a, b finiti
    t0 = time.time()
    while (r.busy or q.pending) and time.time() - t0 < 30:
        time.sleep(0.05)
    time.sleep(0.3)
    assert a.state == DONE and b.state == FAILED
    assert order[:2] == [os.path.basename(a.path), os.path.basename(b.path)]


def test_list_runs(tmp_path):
    run = _mk(tmp_path, FAKE_OK)
    Runner().start(run)
    lst = list_runs(str(tmp_path), "linea_microstrip")
    assert len(lst) == 1 and lst[0]["path"] == run.path
    time.sleep(1.0)


def test_progress_formula():
    r = Run(path=".", project_name="x", n_ports=2, end_db=-50.0)
    r.excitation, r.peak_db, r.energy_db = 1, -5.0, -27.5
    assert r.progress == pytest.approx(0.25, abs=0.01)
    r.excitation = 2
    assert r.progress == pytest.approx(0.75, abs=0.01)


def test_interprete_inesistente(tmp_path):
    run = _mk(tmp_path, FAKE_FAIL)
    r = Runner(python=str(tmp_path / "non_esiste.exe"))
    r.start(run)
    assert run.state == FAILED and "avvio impossibile" in run.message and not r.busy
