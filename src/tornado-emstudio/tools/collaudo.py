"""Collaudo di Tornado EMStudio su Windows con openEMS reale.

    .\\.venv\\Scripts\\python.exe tools\\collaudo.py            # rapido (~5-15 min)
    .\\.venv\\Scripts\\python.exe tools\\collaudo.py --full     # aggiunge patch+campo lontano, cavita', filtro, sweep
    .\\.venv\\Scripts\\python.exe tools\\collaudo.py --only gui,pytest   # solo alcune prove

Ogni prova stampa OK / ATTENZIONE / ERRORE / SALTATA con i numeri misurati. Alla fine scrive
`collaudo_report.txt` (da mandarmi) e lascia i run in `collaudo_runs/`.
ATTENZIONE = il solutore ha girato ma un numero e' fuori dal previsto; ERRORE = qualcosa e' fallito.
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import platform
import subprocess
import sys
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import numpy as np  # noqa: E402

_oe = os.environ.get("OPENEMS_PATH", r"C:\opt\openEMS")         # stessa preparazione dello script generato
if os.path.isdir(_oe):
    os.environ["PATH"] = _oe + os.pathsep + os.environ.get("PATH", "")
    if hasattr(os, "add_dll_directory"):
        for _d in (_oe, os.path.join(_oe, "bin")):
            if os.path.isdir(_d):
                os.add_dll_directory(_d)
    _py = os.path.join(_oe, "python")
    if os.path.isdir(os.path.join(_py, "CSXCAD")) and _py not in sys.path:
        sys.path.append(_py)

OUT_DIR = os.path.join(ROOT, "collaudo_runs")
REPORT = os.path.join(ROOT, "collaudo_report.txt")
LINES: list[str] = []
RESULTS: list[tuple[str, str, str]] = []
OK, WARN, FAIL, SKIP = "OK", "ATTENZIONE", "ERRORE", "SALTATA"


def log(s: str = "") -> None:
    print(s, flush=True)
    LINES.append(s)


def record(name: str, status: str, detail: str = "") -> None:
    RESULTS.append((name, status, detail))
    log(f"  [{status}] {name}" + (f" - {detail}" if detail else ""))


def stage(title: str) -> None:
    log("")
    log(f"=== {title} ===")


def tail(path: str, n: int = 25) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return "".join(fh.readlines()[-n:])
    except OSError:
        return "(nessun log)"


# ------------------------------------------------------------------ prove
def t_env() -> None:
    stage("1. Ambiente")
    log(f"  Python {sys.version.split()[0]}  {platform.platform()}")
    for mod, need in [("PySide6", True), ("numpy", True), ("scipy", True), ("shapely", True), ("h5py", True),
                      ("ezdxf", True), ("matplotlib", True), ("OCP", False), ("CSXCAD", True), ("openEMS", True)]:
        try:
            m = importlib.import_module(mod)
            record(f"import {mod}", OK, getattr(m, "__version__", ""))
        except Exception as e:  # noqa: BLE001
            record(f"import {mod}", FAIL if need else WARN, f"{type(e).__name__}: {e}")
    root = os.environ.get("OPENEMS_PATH", r"C:\opt\openEMS")
    record("cartella openEMS", OK if os.path.isdir(root) else FAIL, root)


def t_pytest() -> None:
    stage("2. Test automatici (solutore finto)")
    t = time.time()
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "tests"], cwd=ROOT, capture_output=True,
                       text=True, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    last = (r.stdout.strip().splitlines() or ["?"])[-1]
    record("pytest", OK if r.returncode == 0 else FAIL, f"{last} ({time.time() - t:.0f} s)")
    if r.returncode:
        log(r.stdout[-2500:] + r.stderr[-800:])


def t_gui() -> None:
    stage("3. Interfaccia (offscreen)")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        from PySide6.QtWidgets import QApplication
        from emstudio.gui.mainwindow import MainWindow
        from tornado_ui import apply_theme
        app = QApplication.instance() or QApplication([])
        apply_theme(app)
        w = MainWindow(runs_root=os.path.join(OUT_DIR, "gui"))
        w.show()
        for c in ("NUOVO LINEA", "CELLE", "MESH", "NUOVO GUIDA WR90 30", "NUOVO CAVITA", "NUOVO PATCH"):
            w.exec_command(c)
        txt = w.log.toPlainText()
        bad = [ln for ln in txt.splitlines() if ln.startswith("ERR") or "ERRORE" in ln[:12]]
        os.makedirs(OUT_DIR, exist_ok=True)
        w.grab().save(os.path.join(OUT_DIR, "gui.png"))
        w.close()
        record("finestra e comandi", OK if not bad else WARN, "; ".join(bad[:3]) or "screenshot collaudo_runs/gui.png")
    except Exception as e:  # noqa: BLE001
        record("finestra e comandi", FAIL, f"{type(e).__name__}: {e}")
        log(traceback.format_exc())


def _run(project, name: str, extra: list[str] | None = None, timeout: float = 1800.0, quiet: bool = True):
    """Esegue un run reale con il Runner dell'app. Ritorna (run, secondi) o solleva."""
    from emstudio.runner import DONE, Runner, prepare_run
    run = prepare_run(project, os.path.join(OUT_DIR, name))
    rn = Runner(extra_args=extra or [])
    t = time.time()
    rn.start(run)
    last = time.time()
    while rn.busy:
        time.sleep(1.0)
        if time.time() - t > timeout:
            rn.stop()
            raise TimeoutError(f"oltre {timeout:.0f} s")
        if not quiet or time.time() - last > 30:
            last = time.time()
            log(f"    ... {run.progress * 100:3.0f}%  porta {run.excitation}/{run.n_ports}  "
                f"{run.energy_db if run.energy_db is not None else float('nan'):.1f} dB  {time.time() - t:.0f} s")
    rn.wait()
    if run.state != DONE:
        raise RuntimeError(f"stato {run.state}: {run.message}\n--- log ---\n{tail(os.path.join(run.path, 'log.txt'))}")
    return run, time.time() - t


def t_setup_only() -> None:
    stage("4. Generazione e preparazione con openEMS (setup-only: scrive model.xml senza simulare)")
    from emstudio import templates as tp
    from emstudio.model import Monitor
    from emstudio.synth import chebyshev_filter  # noqa: F401
    cases = {"linea": tp.microstrip_line(), "stub": tp.microstrip_stub(), "patch": tp.patch_antenna(),
             "filtro": tp.coupled_line_filter(), "guida": tp.waveguide_section("WR90"),
             "guida_iride": tp.waveguide_section("WR90", iris=10.0), "cavita": tp.cavity_box()}
    pm = tp.microstrip_line()
    pm.monitors = [Monitor("m1", "E", 2e9, "z", 0.5), Monitor("m2", "H", 2e9, "vol")]
    cases["linea+monitor"] = pm
    for k, p in cases.items():
        try:
            run, dt = _run(p, "setup_" + k, ["--setup-only"], 300)
            ok = os.path.exists(os.path.join(run.sim_path, "exc1", "model.xml"))
            record(f"setup {k}", OK if ok else FAIL, f"{dt:.0f} s" + ("" if ok else " (manca model.xml)"))
        except Exception as e:  # noqa: BLE001
            record(f"setup {k}", FAIL, str(e)[:900])


def _sparams(run):
    f, S, _z = run.results()
    return np.asarray(f), np.asarray(S)


def _db(x):
    return 20 * np.log10(np.maximum(np.abs(x), 1e-12))


def t_line() -> None:
    stage("5. Linea microstrip 50 ohm, 30 mm (S-parametri + monitor di campo)")
    from emstudio import templates as tp
    from emstudio.model import Monitor
    p = tp.microstrip_line(f1=1e9, f2=3e9, npts=81)
    p.monitors = [Monitor("campoE", "E", 2e9, "z", p.primitives[0].p2[2] / 2)]
    try:
        run, dt = _run(p, "linea", quiet=False)
    except Exception as e:  # noqa: BLE001
        record("run linea", FAIL, str(e)[:1500])
        return
    f, S = _sparams(run)
    s11, s21 = _db(S[:, 0, 0]), _db(S[:, 1, 0])
    pas = float(np.max(np.abs(S[:, 0, 0]) ** 2 + np.abs(S[:, 1, 0]) ** 2))
    record("run linea", OK, f"{dt:.0f} s, {len(f)} punti")
    record("S21 in banda", OK if s21.min() > -3 else WARN, f"min {s21.min():.2f} dB, medio {s21.mean():.2f} dB (atteso > -3)")
    record("S11 in banda", OK if s11.mean() < -10 else WARN, f"medio {s11.mean():.1f} dB, max {s11.max():.1f} dB (atteso < -10)")
    record("passivita'", OK if pas <= 1.05 else WARN, f"max |S11|^2+|S21|^2 = {pas:.3f} (atteso <= 1)")
    try:
        d = run.fields(p)
        if not d:
            record("dump di campo", FAIL, "nessun file mon*_*.h5 in sim/exc1")
        else:
            m = d[0]
            mag = np.sqrt((np.abs(m.F) ** 2).sum(-1))
            ok = m.plane_axis() == 2 and np.isfinite(mag).all() and mag.max() > 0
            record("dump di campo", OK if ok else WARN,
                   f"forma {m.F.shape}, asse piano {m.plane_axis()}, picco {mag.max():.3g}")
            log(f"    mesh dump: x {m.x[0]:.3g}..{m.x[-1]:.3g}  y {m.y[0]:.3g}..{m.y[-1]:.3g}  z {m.z[0]:.3g}")
    except Exception as e:  # noqa: BLE001
        record("dump di campo", FAIL, f"{type(e).__name__}: {e}")
        for q in _find(run.sim_path, ".h5"):
            log("    trovato " + q)
    try:
        from emstudio.touchstone import write_touchstone
        out = os.path.join(run.path, "linea.s2p")
        write_touchstone(out, f, S, 50.0)
        record("esporta .s2p", OK, out)
    except Exception as e:  # noqa: BLE001
        record("esporta .s2p", FAIL, str(e))


def _find(root: str, ext: str) -> list[str]:
    return [os.path.join(d, n) for d, _s, fs in os.walk(root) for n in fs if n.endswith(ext)]


def t_waveguide() -> None:
    stage("6. Guida WR90 (porte rect_wg, TE10)")
    from emstudio import templates as tp
    for name, kw, lim in (("dritta", {}, None), ("iride 10 mm", dict(iris=10.0), "iris")):
        p = tp.waveguide_section("WR90", length=40.0, npts=41, **kw)
        try:
            run, dt = _run(p, "wr90_" + name.split()[0], quiet=False)
        except Exception as e:  # noqa: BLE001
            record(f"WR90 {name}", FAIL, str(e)[:1500])
            continue
        f, S = _sparams(run)
        s11, s21 = _db(S[:, 0, 0]), _db(S[:, 1, 0])
        if lim is None:
            record("WR90 dritta", OK if (s21.min() > -0.5 and s11.max() < -15) else WARN,
                   f"{dt:.0f} s; S21 min {s21.min():.2f} dB (atteso > -0.5), S11 max {s11.max():.1f} dB (atteso < -15)")
        else:
            record("WR90 con iride", OK if s11.mean() > -15 else WARN,
                   f"{dt:.0f} s; S11 medio {s11.mean():.1f} dB (atteso peggiore della dritta), S21 min {s21.min():.2f} dB")


def t_patch() -> None:
    stage("7. Patch 2,45 GHz con campo lontano")
    from emstudio import templates as tp
    p = tp.patch_antenna(npts=41)
    try:
        run, dt = _run(p, "patch", quiet=False, timeout=3600)
    except Exception as e:  # noqa: BLE001
        record("run patch", FAIL, str(e)[:1500])
        return
    f, S = _sparams(run)
    s11 = _db(S[:, 0, 0])
    k = int(np.argmin(s11))
    record("S11 patch", OK, f"{dt / 60:.1f} min; minimo {s11[k]:.1f} dB a {f[k] / 1e9:.3f} GHz (progetto 2.45, atteso entro ~10%)")
    ff = run.farfield()
    if ff is None:
        record("campo lontano", FAIL, "farfield.npz assente")
        return
    d = 10 * np.log10(float(ff["Dmax"][0]))
    ok = 3 < d < 10 and np.isfinite(ff["E"]).all()
    record("campo lontano", OK if ok else WARN, f"direttivita' {d:.1f} dBi (patch tipico 5-8 dBi), E{ff['E'].shape}")


def t_cavity() -> None:
    stage("8. Cavita' rettangolare (risonanze contro formule)")
    from emstudio import templates as tp
    p = tp.cavity_box()
    try:
        run, dt = _run(p, "cavita", quiet=False, timeout=3600)
    except Exception as e:  # noqa: BLE001
        record("run cavita'", FAIL, str(e)[:1500])
        return
    f, S = _sparams(run)
    s11 = _db(S[:, 0, 0])
    idx = [i for i in range(1, len(f) - 1) if s11[i] < s11[i - 1] and s11[i] < s11[i + 1] and s11[i] < s11.max() - 3]
    found = sorted(f[i] for i in idx)[:4]
    ana = [fr for _m, fr in tp.cavity_modes(30, 20, 25, 6)]
    log("    minimi di S11 (GHz): " + ", ".join(f"{x / 1e9:.3f}" for x in found))
    log("    analitiche   (GHz): " + ", ".join(f"{x / 1e9:.3f}" for x in ana))
    if not found:
        record("risonanze", WARN, "nessun minimo netto trovato")
        return
    err = min(abs(found[0] - a) / a for a in ana)
    record("risonanze", OK if err < 0.05 else WARN, f"primo minimo a {found[0] / 1e9:.3f} GHz, scarto {err * 100:.1f}% dal piu' vicino (atteso < 5%)")


def t_filter() -> None:
    stage("9. Filtro Chebyshev sintetizzato (3 risonatori, 2,4 GHz, FBW 10%)")
    from emstudio.synth import chebyshev_filter
    t = time.time()
    p = chebyshev_filter(f0=2.4e9, fbw=0.1, n=3, ripple=0.1, npts=101)
    log(f"    sintesi {time.time() - t:.0f} s: {p.notes[:160]}")
    try:
        run, dt = _run(p, "chebyshev", quiet=False, timeout=7200)
    except Exception as e:  # noqa: BLE001
        record("run filtro", FAIL, str(e)[:1500])
        return
    f, S = _sparams(run)
    s21 = _db(S[:, 1, 0])
    k = int(np.argmax(s21))
    band = f[s21 > s21[k] - 3]
    record("filtro", OK if abs(f[k] - 2.4e9) / 2.4e9 < 0.1 else WARN,
           f"{dt / 60:.1f} min; picco S21 {s21[k]:.2f} dB a {f[k] / 1e9:.3f} GHz (progetto 2.4); "
           f"banda -3 dB {band.min() / 1e9:.3f}-{band.max() / 1e9:.3f} GHz (progetto FBW 10%)")


def t_sweep() -> None:
    stage("10. Sweep reale (2 punti) sul parametro fmax")
    from emstudio import sweep as sw
    from emstudio import templates as tp
    p = tp.microstrip_line(f1=1e9, f2=3e9, npts=21)
    p.params = {"fmax": 3e9}
    p.frequency.stop = "fmax"          # il parametro e' nella banda: cambia davvero la simulazione
    ev = sw.RunEvaluator(p, os.path.join(OUT_DIR, "sweep"))
    g = sw.Goal("S11MAX", [1.0, 2.0])
    res = sw.run_sweep(ev, {"fmax": [3e9, 3.5e9]}, g)
    errs = [pt.error for pt in res.points if pt.error]
    if errs:
        record("sweep", FAIL, errs[0][:900])
    else:
        record("sweep", OK, "S11max (dB): " + ", ".join(f"{pt.value:.1f}" for pt in res.points) + f"; {res.elapsed:.0f} s")


STAGES = {
    "env": (t_env, False), "pytest": (t_pytest, False), "gui": (t_gui, False), "setup": (t_setup_only, False),
    "linea": (t_line, False), "guida": (t_waveguide, False),
    "patch": (t_patch, True), "cavita": (t_cavity, True), "filtro": (t_filter, True), "sweep": (t_sweep, True),
}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--full", action="store_true", help="aggiunge patch/campo lontano, cavita', filtro, sweep")
    ap.add_argument("--only", help="elenco separato da virgole: " + ",".join(STAGES))
    a = ap.parse_args()
    os.makedirs(OUT_DIR, exist_ok=True)
    log(f"Collaudo Tornado EMStudio  {time.strftime('%Y-%m-%d %H:%M')}")
    todo = [k for k in a.only.split(",")] if a.only else [k for k, (_f, heavy) in STAGES.items() if a.full or not heavy]
    t0 = time.time()
    for k in todo:
        if k not in STAGES:
            log(f"prova sconosciuta: {k}")
            continue
        try:
            STAGES[k][0]()
        except Exception as e:  # noqa: BLE001
            record(k, FAIL, f"{type(e).__name__}: {e}")
            log(traceback.format_exc())
    skipped = [k for k in STAGES if k not in todo]
    for k in skipped:
        RESULTS.append((k, SKIP, "(--full)" if STAGES[k][1] else ""))
    log("")
    log("=== RIEPILOGO ===")
    for name, st, det in RESULTS:
        log(f"  {st:<10} {name}" + (f"  {det[:110]}" if st != OK and det else ""))
    n = {s: sum(1 for _a, b, _c in RESULTS if b == s) for s in (OK, WARN, FAIL, SKIP)}
    log(f"\n{n[OK]} ok, {n[WARN]} attenzione, {n[FAIL]} errori, {n[SKIP]} saltate - {time.time() - t0:.0f} s")
    with open(REPORT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(LINES) + "\n")
        fh.write("\n--- json ---\n" + json.dumps(RESULTS, ensure_ascii=False) + "\n")
    log(f"Rapporto: {REPORT}")
    return 1 if n[FAIL] else 0


if __name__ == "__main__":
    sys.exit(main())
