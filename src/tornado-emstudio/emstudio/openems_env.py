r"""Individua l'installazione di openEMS (Windows) e rende importabili CSXCAD/openEMS.

Cartella di default C:\opt\openEMS, sovrascrivibile con la variabile OPENEMS_PATH.
Va chiamato prima di importare CSXCAD o openEMS.
"""
from __future__ import annotations

import os
import sys

DEFAULT_PATH = r"C:\opt\openEMS"


def _bundled() -> str | None:
    """openEMS incluso nell'installer: cartella 'openEMS' accanto all'eseguibile."""
    if getattr(sys, "frozen", False):
        d = os.path.join(os.path.dirname(sys.executable), "openEMS")
        if os.path.isdir(d):
            return d
    return None


def setup() -> str | None:
    """Ritorna il percorso di openEMS trovato (o None) e imposta DLL e sys.path."""
    root = os.environ.get("OPENEMS_PATH") or _bundled() or DEFAULT_PATH
    if not os.path.isdir(root):
        return None
    os.environ["PATH"] = root + os.pathsep + os.environ.get("PATH", "")
    if hasattr(os, "add_dll_directory"):
        for d in (root, os.path.join(root, "bin")):
            if os.path.isdir(d):
                os.add_dll_directory(d)
    py = os.path.join(root, "python")
    if os.path.isdir(os.path.join(py, "CSXCAD")) and py not in sys.path:
        sys.path.append(py)
    return root


def available() -> bool:
    setup()
    try:
        import CSXCAD  # noqa: F401
        import openEMS  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False
