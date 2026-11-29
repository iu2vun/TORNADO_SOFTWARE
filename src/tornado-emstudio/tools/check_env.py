r"""Controllo dell'ambiente di EMStudio: python tools\check_env.py (dal venv)."""
import importlib
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
print("Python", sys.version.split()[0], "-", sys.executable)
bad = 0
for m in ("PySide6", "numpy", "scipy", "matplotlib", "shapely", "ezdxf", "h5py"):
    try:
        mod = importlib.import_module(m)
        print(f"  OK   {m} {getattr(mod, '__version__', '')}")
    except Exception as e:  # noqa: BLE001
        bad += 1
        print(f"  ERR  {m}: {e}")
from emstudio import openems_env
root = openems_env.setup()
print("openEMS in:", root or "NON TROVATO (imposta OPENEMS_PATH)")
for m in ("CSXCAD", "openEMS"):
    try:
        importlib.import_module(m)
        print(f"  OK   {m}")
    except Exception as e:  # noqa: BLE001
        bad += 1
        print(f"  ERR  {m}: {e}")
try:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from tornado_ui import apply_theme
    app = QApplication([]); apply_theme(app)
    print("  OK   tema HP 9845C applicato")
except Exception as e:  # noqa: BLE001
    bad += 1
    print("  ERR  tema:", e)
print("RISULTATO:", "tutto a posto" if not bad else f"{bad} problemi")
sys.exit(1 if bad else 0)
