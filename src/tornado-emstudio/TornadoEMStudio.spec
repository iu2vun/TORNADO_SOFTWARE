# -*- mode: python ; coding: utf-8 -*-
# PyInstaller: cartella (default, avvio rapido) oppure file unico con  set APP_ONEFILE=1  (lo fa build.bat onefile)
# openEMS (exe e DLL) NON e' qui: lo copia tools\copy_openems.py accanto all'eseguibile dopo la compilazione.
import os
from PyInstaller.utils.hooks import collect_all, collect_submodules

ONEFILE = os.environ.get("APP_ONEFILE") == "1"
NAME = "TornadoEMStudio"
ICON = "assets/TornadoEMStudio.ico"
ENTRY = "main.py"
DATA_DIRS = ["assets"]                              # cartelle di risorse copiate con l'eseguibile
LOCAL_PACKAGES = ["emstudio", "tornado_ui"]          # pacchetti del progetto (include gli import dinamici)
# CSXCAD/openEMS: moduli compilati (wheel di openEMS) usati dallo script di simulazione, eseguito dall'exe stesso
COLLECT_ALL = ["h5py", "ezdxf", "shapely"]
# CSXCAD/openEMS NON si possono importare durante la build (le loro DLL stanno in C:\opt\openEMS): si elencano i file a mano
EXT_PACKAGES = ["CSXCAD", "openEMS"]
EXCLUDES = ["PySide2", "PyQt5", "PyQt6", "tkinter", "IPython", "notebook", "pytest", "OCP", "cadquery", "vtk"]

datas = [(d, d) for d in DATA_DIRS if os.path.isdir(d)]
datas += [("tornado_ui/fonts", "tornado_ui/fonts")]  # VT323, caricato con percorso relativo a tornado_ui
binaries, hidden = [], ["scipy.sparse.linalg", "scipy.sparse.csgraph", "scipy.special", "scipy.constants"]
for pkg in LOCAL_PACKAGES:
    hidden += collect_submodules(pkg)
for pkg in COLLECT_ALL:
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hidden += h
    except Exception:
        pass

import importlib.util, glob
for pkg in EXT_PACKAGES:
    spec = importlib.util.find_spec(pkg)          # trova la cartella senza importare il pacchetto
    pdir = os.path.dirname(spec.origin)
    for f in glob.glob(os.path.join(pdir, "*.pyd")):    # moduli Cython (CSPrimitives, ParameterObjects, _nf2ff...)
        mod = os.path.basename(f).split(".")[0]
        binaries.append((f, pkg))
        hidden.append(f"{pkg}.{mod}")
    for f in glob.glob(os.path.join(pdir, "*.py")):     # moduli Python (ports, utilities, SmoothMeshLines...)
        m = os.path.basename(f)[:-3]
        if not m.startswith("__"):
            hidden.append(f"{pkg}.{m}")
    if os.path.isdir(os.path.join(pdir, "resources")):
        datas.append((os.path.join(pdir, "resources"), os.path.join(pkg, "resources")))

a = Analysis([ENTRY], pathex=["."], binaries=binaries, datas=datas, hiddenimports=hidden,
             hookspath=[], runtime_hooks=[], excludes=EXCLUDES, noarchive=False)
pyz = PYZ(a.pure)
icon = ICON if os.path.exists(ICON) else None

if ONEFILE:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name=NAME, debug=False, strip=False, upx=False,
              console=False, icon=icon, uac_admin=False)
else:
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=NAME, debug=False, strip=False, upx=False,
              console=False, icon=icon, uac_admin=False)
    coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name=NAME)
