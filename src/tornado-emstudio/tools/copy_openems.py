"""Copia openEMS (solo cio' che serve a eseguire le simulazioni) accanto all'eseguibile compilato.

Uso: python tools\\copy_openems.py <cartella openEMS> <cartella di destinazione>   ->   <destinazione>\\openEMS
Esclude: python (le wheel sono gia' nel venv), include, lib, matlab, CTB (inutili a runtime).
"""
import os
import shutil
import sys

src, dst = sys.argv[1], os.path.join(sys.argv[2], "openEMS")
SKIP = {"python", "include", "lib", "matlab", "ctb"}
if not os.path.isfile(os.path.join(src, "openEMS.exe")):
    sys.exit(f"ERRORE: {src} non contiene openEMS.exe")
if os.path.isdir(dst):
    shutil.rmtree(dst)
os.makedirs(dst)
n = tot = 0
for name in sorted(os.listdir(src)):
    if name.lower() in SKIP:
        continue
    p = os.path.join(src, name)
    if os.path.isdir(p):
        shutil.copytree(p, os.path.join(dst, name))
    else:
        shutil.copy2(p, dst)
for r, _, fs in os.walk(dst):
    for f in fs:
        n += 1
        tot += os.path.getsize(os.path.join(r, f))
print(f"openEMS copiato in {dst}: {n} file, {tot / 1048576:.0f} MB")
