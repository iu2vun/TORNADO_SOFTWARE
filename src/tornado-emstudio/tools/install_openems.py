"""Installa nel venv le wheel di CSXCAD e openEMS che stanno nella cartella di openEMS (non sono su PyPI).

Sceglie la wheel col tag dell'interprete in uso (cp313, cp314...). Cartella: OPENEMS_PATH oppure C:\\opt\\openEMS.
Chiamato da build.bat; e' l'equivalente dell'ultimo passo di setup_venv.bat.
"""
import glob
import os
import subprocess
import sys

root = os.environ.get("OPENEMS_PATH") or r"C:\opt\openEMS"
tag = f"cp{sys.version_info.major}{sys.version_info.minor}"
wheels = []
for name in ("CSXCAD", "openEMS"):
    c = sorted(glob.glob(os.path.join(root, "python", f"{name}*-{tag}-*.whl")) +
               glob.glob(os.path.join(root, "python", f"{name.lower()}*-{tag}-*.whl")))
    if not c:
        sys.exit(f"ERRORE: in {root}\\python non c'e' la wheel {name} per Python {sys.version_info.major}.{sys.version_info.minor} ({tag})")
    wheels.append(c[-1])
for w in wheels:
    print("installo", os.path.basename(w), flush=True)
    r = subprocess.call([sys.executable, "-m", "pip", "install", "--force-reinstall", "--no-deps", w])
    if r:
        sys.exit(r)
os.environ["OPENEMS_PATH"] = root
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from emstudio import openems_env  # noqa: E402
if not openems_env.available():
    sys.exit("ERRORE: CSXCAD/openEMS installati ma non importabili")
print("openEMS OK")
