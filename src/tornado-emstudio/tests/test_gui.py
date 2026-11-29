import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest

PySide6 = pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication  # noqa: E402

from emstudio.gui.mainwindow import MainWindow  # noqa: E402
from tornado_ui import apply_theme  # noqa: E402


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or QApplication([])
    apply_theme(a)
    return a


def _pump(app, secs=0.2):
    t = time.time()
    while time.time() - t < secs:
        app.processEvents()
        time.sleep(0.01)


@pytest.fixture
def win(app, tmp_path):
    w = MainWindow(runs_root=str(tmp_path / "runs"))
    w.resize(1100, 700)
    w.show()
    _pump(app, 0.1)
    yield w
    w.close()


def _text(w):
    return w.log.toPlainText()


def test_new_mesh_info_check(win):
    win.exec_command("NUOVO LINEA 40 50 4.3 1.0")
    assert win.project and win.project.name == "linea_microstrip" and win.dirty
    win.exec_command("MESH")
    assert win.mesh and "MCELLE" in _text(win)
    win.exec_command("CHECK")
    assert "PROGETTO VALIDO" in _text(win)
    win.exec_command("INFO")
    assert "P1 msl" in _text(win)


def test_errors_are_reported_not_raised(win):
    win.exec_command("MESH")
    win.exec_command("FOO")
    win.exec_command("NUOVO LINEA abc")
    t = _text(win)
    assert "NESSUN PROGETTO" in t and "SCONOSCIUTO" in t and "numerici" in t


def test_save_open_roundtrip(win, tmp_path):
    win.exec_command("NUOVO STUB")
    f = str(tmp_path / "x.emsp.json")
    win.exec_command(f'SALVA "{f}"')
    assert os.path.exists(f) and not win.dirty
    win.exec_command("FREQ 1 5 101")
    assert win.dirty
    win.exec_command(f'APRI "{f}"')
    assert win.project.frequency.stop == 4e9 and not win.dirty


def test_results_plot_export(win, tmp_path):
    f = np.linspace(1e9, 3e9, 101)
    S = np.zeros((101, 2, 2), complex)
    S[:, 0, 0] = 0.05 * np.exp(1j * f / 1e9)
    S[:, 1, 0] = 0.95 * np.exp(-1j * f / 1e9)
    S[:, 0, 1] = S[:, 1, 0]
    win.show_results(f, S, "prova")
    win.exec_command("TRACCE S11 S21 S12")
    win.exec_command("FASE")
    win.exec_command("DB")
    p = str(tmp_path / "o.s2p")
    win.exec_command(f'ESPORTA "{p}"')
    assert os.path.exists(p)
    win.plot.cursor_f = 2e9
    img = win.grab()
    assert not img.isNull()


def test_softkeys_navigation(win):
    sk = win.softkeys
    assert sk._btns[0].text() == "PROGETTO"
    sk._btns[0].click()
    assert sk._btns[0].text().startswith("NUOVO")
    sk._btns[0].click()                       # NUOVO LINEA
    assert win.project is not None
    sk._btns[7].click()                       # INDIETRO
    assert sk._btns[0].text() == "PROGETTO"


def test_run_failure_without_openems_is_handled(win, app, tmp_path):
    win.exec_command("NUOVO LINEA")
    win.runner.python = str(tmp_path / "python_inesistente.exe")      # indipendente dal fatto che openEMS sia installato
    win.exec_command("RUN")
    t0 = time.time()
    while win.runner.busy and time.time() - t0 < 30:
        _pump(app, 0.1)
    _pump(app, 0.3)
    assert win.run.state in ("errore", "finito")          # interprete inesistente: errore gestito
    assert "RUN" in _text(win)


def test_shot(win, app, tmp_path):
    win.exec_command("NUOVO STUB")
    win.exec_command("MESH")
    win.exec_command("GRIGLIA ON")
    _pump(app, 0.1)
    out = os.environ.get("EMSTUDIO_SHOT", str(tmp_path / "shot.png"))
    assert win.grab().save(out)


def test_edit_undo_redo_selection(win):
    win.exec_command("NUOVO VUOTO prova")
    win.exec_command("MAT sub DIEL 4.3")
    win.exec_command("BOX sub 0 0 0 10 10 1 s")
    win.exec_command("RETT PEC 0 0 10 10 1")
    assert len(win.project.primitives) == 2 and win.sel == 2 and win.geom.selected == 2
    win.exec_command("SEL 1")
    win.exec_command("MUOVI 5 0 0")
    assert win.project.primitives[0].p1[0] == 5
    win.exec_command("UNDO")
    assert win.project.primitives[0].p1[0] == 0
    win.exec_command("REDO")
    assert win.project.primitives[0].p1[0] == 5
    win.exec_command("DEL")
    assert len(win.project.primitives) == 1
    win.exec_command("UNDO")
    assert len(win.project.primitives) == 2
    win.exec_command("UNDO"); win.exec_command("UNDO"); win.exec_command("UNDO"); win.exec_command("UNDO")
    win.exec_command("UNDO")
    assert "niente da annullare" in _text(win)


def test_edit_error_leaves_project_intact(win):
    win.exec_command("NUOVO LINEA")
    before = win.project.to_dict()
    win.exec_command("BOX PEC 0 0 0 1 1")
    win.exec_command("PORTA MSL 3 0 0 0 1 1 1 x z")
    assert win.project.to_dict() == before and "uso:" in _text(win)


def test_viewer_all_primitives_and_selection(win, app):
    win.exec_command("NUOVO VUOTO")
    for c in ("MAT pec PEC", "MAT d DIEL 2.2", "BOX d 0 0 0 10 10 2", "CIL pec 5 5 2 5 5 8 1",
              "SFERA pec 5 5 10 1.5", "RETT pec 1 1 9 9 2", "RETT pec 2 2 8 8 3 1",
              "POLI pec z 0 0 0 0 4 0 2 3", "PORTA LUMPED 1 0 4 0 0 6 2 z"):
        win.exec_command(c)
    assert win.project.validate() == []
    win.exec_command("SEL 4")
    win.exec_command("GRIGLIA ON")
    _pump(app, 0.1)
    assert not win.geom.grab().isNull()
    win.exec_command("AIUTO EDIT")
    assert "PORTA LUMPED" in _text(win)


def test_farfield_commands_and_views(win, app, tmp_path):
    win.exec_command("NUOVO PATCH")
    assert win.project.farfield.enabled
    win.exec_command("FARFIELD 2.4 PASSO 10")
    assert win.project.farfield.theta_step == 10 and win.project.farfield.freqs == [2.4e9]
    win.exec_command("VISTA FF")
    assert "nessun campo lontano" in _text(win)
    th, ph = np.arange(0, 181, 10.0), np.arange(0, 361, 10.0)
    E = np.cos(np.radians(th))[:, None].clip(0) ** 2 * np.ones((1, len(ph)))
    win.show_farfield({"f": np.array([2.4e9]), "theta": th, "phi": ph, "E": E[None] + 1e-4,
                       "Dmax": np.array([8.0]), "Prad": np.array([0.4]), "P_in": np.array([0.5])})
    assert "DMAX 9.03 DBI" in _text(win) and "EFFICIENZA 80%" in _text(win)
    for cmd in ("FF 3D", "FF POLARE", "FF PHI 90", "FF 1"):
        win.exec_command(cmd)
        _pump(app, 0.05)
        assert not win.pattern.grab().isNull()
    win.exec_command("FF 7x")
    assert "FF 3D" in _text(win)
    win.exec_command("NUOVO FILTRO 2.0 4")
    assert len(win.project.primitives) == 2 + 4 + 2
    out = os.environ.get("EMSTUDIO_SHOT2")
    if out:
        win.exec_command("NUOVO PATCH")
        win.show_farfield({"f": np.array([2.4e9]), "theta": th, "phi": ph, "E": E[None] + 1e-4,
                           "Dmax": np.array([8.0]), "Prad": np.array([0.4]), "P_in": np.array([0.5])})
        win.exec_command("FF 3D")
        _pump(app, 0.1)
        win.grab().save(out)


def test_sweep_commands_errors_and_flow(app, win):
    win.exec_command("SWEEP w 1 2 2 S11MAX 1 2")
    assert "PROGETTO" in _text(win).upper() or "NESSUN" in _text(win).upper()
    win.exec_command("NUOVO LINEA")
    win.exec_command("SWEEP")
    win.exec_command("SWEEP w 1 2 2 FOO")
    win.exec_command("OTTIMIZZA zz 1 2 S11MAX 1 2")
    assert "inesistente" in _text(win).lower() or "ERR" in _text(win).upper()
    win.exec_command("APPLICA")
    assert win.study is None or not win.study.alive


def _fake_dump(kind="E"):
    from emstudio import fields as fl
    x = np.linspace(0, 10, 30)
    y = np.linspace(0, 6, 20)
    z = np.array([1.0])
    X, Y = np.meshgrid(x, y, indexing="ij")
    A = np.exp(-((X - 5) ** 2 + (Y - 3) ** 2) / 4)
    F = np.zeros((30, 20, 1, 3), complex)
    F[:, :, 0, 2] = A * np.exp(1j * X / 3)
    return fl.Dump("mon1", kind, x, y, z, F, 2e9)


def test_monitor_command_and_fieldview(app, win, tmp_path):
    win.exec_command("NUOVO LINEA")
    win.exec_command("MONITOR campo E 2 z 0.5")
    assert win.project.monitors[0].name == "campo"
    win.exec_command("MONITOR")
    assert "campo" in _text(win)
    win.exec_command("CAMPO")                     # nessun campo ancora
    win.show_fields([_fake_dump()])
    win.exec_command("VISTA CAMPO")
    win.exec_command("CAMPO MAG")
    img = win.fieldv.grab().toImage()
    cols = {img.pixelColor(x, y).name() for x in range(0, img.width(), 7) for y in range(0, img.height(), 7)}
    assert {"#ff0000", "#000000"} <= cols
    win.exec_command("CAMPO ANIM COMP z")
    ph = win.fieldv.phase
    _pump(app, 0.4)
    assert win.fieldv.phase != ph
    win.exec_command("CAMPO FERMA")
    win.exec_command("CAMPO nope")
    win.exec_command("MONITOR DEL campo")
    assert not win.project.monitors


def test_signed_and_mag_levels():
    from emstudio.gui import fieldview as fv
    a = np.array([[1.0, 0.6, 0.01]])
    assert list(fv.mag_levels(a)[0]) == [0, 1, 5]
    s = np.array([[1.0, 0.5, 0.0, -0.5, -1.0]])
    assert list(fv.signed_levels(s, 1.0)[0]) == [2, 1, 0, -1, -2]


def test_new_waveguide_cavity(app, win):
    win.exec_command("NUOVO GUIDA WR90 30")
    assert win.project.name.startswith("guida") and win.project.validate() == []
    win.exec_command("NUOVO GUIDA WRXX")
    win.exec_command("NUOVO CAVITA 30 20 25")
    assert win.project.name == "cavita"
    win.exec_command("MESH")
    assert "ERR" not in _text(win).upper().split("> MESH")[-1][:200]
