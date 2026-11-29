"""Screenshot per sito e manuale (offscreen, con effetto CRT) -> docs/img/. I risultati mostrati sono DATI DI PROVA
(filtro passa-banda sintetico e campo di esempio): servono solo a mostrare l'interfaccia, non una simulazione.

    python tools\\make_screenshots.py
"""
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import numpy as np
from PySide6.QtWidgets import QApplication

from emstudio.gui.mainwindow import MainWindow
from tornado_ui import apply_theme
from tornado_ui.crt import CrtOverlay

OUT = os.path.join(ROOT, "docs", "img")
os.makedirs(OUT, exist_ok=True)
app = QApplication.instance() or QApplication([])
apply_theme(app)


def pump(s=0.3):
    t = time.time()
    while time.time() - t < s:
        app.processEvents()
        time.sleep(0.01)


def new_window(tmp):
    w = MainWindow(runs_root=tmp)
    w.resize(1280, 800)
    w._crt_overlay = CrtOverlay(w)
    w.show()
    pump(0.4)
    return w


def snap(w, name):
    pump(0.4)
    w.grab().save(os.path.join(OUT, name))
    print("salvato", name)


def fake_dump():
    from emstudio import fields as fl
    x = np.linspace(0, 40, 80)
    y = np.linspace(0, 24, 48)
    z = np.array([1.0])
    X, Y = np.meshgrid(x, y, indexing="ij")
    A = np.exp(-((X - 20) ** 2 + (Y - 12) ** 2) / 40) * (0.6 + 0.4 * np.cos(X / 2.2) ** 2)
    F = np.zeros((80, 48, 1, 3), complex)
    F[:, :, 0, 2] = A * np.exp(1j * X / 3)
    return fl.Dump("campo", "E", x, y, z, F, 2e9)


tmp = os.path.join(os.environ.get("TEMP", "/tmp"), "emstudio_shots")
w = new_window(tmp)
w.exec_command("NUOVO LINEA 40 50 4.3 1.0")
w.exec_command("MESH")
w.exec_command("VISTA GEOM")
snap(w, "01_geometria.png")

w.exec_command("NUOVO PATCH 2.4 4.3 1.6")
w.exec_command("MESH")
w.exec_command("VISTA GEOM")
snap(w, "02_patch.png")

w.exec_command("NUOVO CHEBY 2.4 0.1 3 0.1 4.3 1.6")
w.exec_command("MESH")
f = np.linspace(1.8e9, 3.0e9, 241)
x = (f - 2.4e9) / 0.12e9
s21 = 1 / (1 + 0.5 * x ** 6)
s11 = np.sqrt(np.clip(1 - s21 ** 2, 0, 1)) * np.exp(1j * x)
S = np.zeros((len(f), 2, 2), complex)
S[:, 0, 0] = S[:, 1, 1] = s11
S[:, 0, 1] = S[:, 1, 0] = s21 * np.exp(-1j * x * 2)
w.show_results(f, S, "esempio (dati di prova)")
w.exec_command("VISTA SPAR")
snap(w, "03_parametri_s.png")

w.exec_command("NUOVO LINEA")
w.exec_command("MONITOR campo E 2 z 0.5")
w.show_fields([fake_dump()])
w.exec_command("VISTA CAMPO")
w.exec_command("CAMPO MAG")
snap(w, "04_campo.png")
