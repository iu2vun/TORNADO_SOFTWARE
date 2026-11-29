r"""Prova reale su openEMS: genera la linea microstrip, la simula e stampa S11/S21.

Uso (dal venv):  python tools\smoke_openems.py [--template line|stub] [--keep]
La simulazione dura pochi minuti; i risultati restano in runs\smoke_<template>\.
"""
import argparse
import os
import subprocess
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from emstudio.generate import generate_script, summary  # noqa: E402
from emstudio.templates import microstrip_line, microstrip_stub  # noqa: E402
from emstudio.touchstone import write_touchstone  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--template", choices=["line", "stub"], default="line")
    a = ap.parse_args()
    p = microstrip_line() if a.template == "line" else microstrip_stub()
    root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "runs", f"smoke_{a.template}")
    os.makedirs(root, exist_ok=True)
    p.save(os.path.join(root, "progetto.emsp.json"))
    script = os.path.join(root, "simula.py")
    with open(script, "w", encoding="utf-8") as fh:
        fh.write(generate_script(p))
    print(summary(p))
    rc = subprocess.call([sys.executable, script, "--sim-path", os.path.join(root, "sim")])
    if rc:
        print("ERRORE: simulazione terminata con codice", rc)
        return rc
    d = np.load(os.path.join(root, "sim", "sparams.npz"))
    f, S = d["f"], d["S"]
    write_touchstone(os.path.join(root, "risultato.s2p"), f, S, 50.0, "RI")
    print("\n  f [GHz]    |S11| dB   |S21| dB")
    for i in np.linspace(0, len(f) - 1, 7).astype(int):
        print(f"  {f[i] / 1e9:7.3f}  {20 * np.log10(abs(S[i, 0, 0])):9.2f}  "
              f"{20 * np.log10(abs(S[i, 1, 0])):9.2f}")
    print("\nTouchstone:", os.path.join(root, "risultato.s2p"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
