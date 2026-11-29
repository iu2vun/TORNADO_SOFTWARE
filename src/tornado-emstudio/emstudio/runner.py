"""Esecuzione delle simulazioni in un processo separato, con coda e cartella per ogni run.

Senza dipendenze da Qt: la GUI si registra con i callback (chiamati dal thread di lettura,
quindi vanno trasferiti al thread grafico con un segnale).

Cartella di un run:  <runs>/<progetto>/<AAAAMMGG_HHMMSS>_<nnn>/
    progetto.emsp.json   copia del progetto simulato
    simula.py            script generato
    sim/                 cartella di lavoro di openEMS (exc1/, exc2/ ... sparams.npz)
    log.txt              uscita del processo
    stato.json           stato, tempi, progresso
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from .generate import generate_script
from .model import Project

QUEUED, RUNNING, DONE, FAILED, STOPPED = "in coda", "in corso", "finito", "errore", "fermato"

_RE_EXC = re.compile(r"EMSTUDIO_EXCITE\s+(\d+)/(\d+)")
_RE_TS = re.compile(r"Timestep:\s*(\d+)")
_RE_ENERGY = re.compile(r"Energy:\s*~?\s*([0-9.eE+-]+)\s*\(\s*([-0-9.]+)\s*dB\)")


FROZEN = bool(getattr(sys, "frozen", False))
RUN_FLAG = "--emstudio-run"          # exe compilato: esegue simula.py con il proprio interprete incorporato


def default_runs_root() -> str:
    """Cartella dei run: accanto ai sorgenti in sviluppo; in %APPDATA% nell'eseguibile installato
    (la cartella di installazione non e' scrivibile)."""
    if FROZEN:
        base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
        return os.path.join(base, "TornadoEMStudio", "runs")
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "runs")


def _slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", s).strip("_") or "progetto"


@dataclass
class Run:
    path: str
    project_name: str
    n_ports: int
    end_db: float                       # soglia di fine (dB), es. -50
    state: str = QUEUED
    excitation: int = 0                 # porta in corso (1-based), 0 = nessuna
    timestep: int = 0
    energy_db: float | None = None
    peak_db: float | None = None        # massimo dell'energia visto finora
    t_start: float | None = None
    t_end: float | None = None
    returncode: int | None = None
    message: str = ""

    @property
    def sim_path(self) -> str:
        return os.path.join(self.path, "sim")

    @property
    def progress(self) -> float:
        """0..1 sull'insieme delle eccitazioni; per ciascuna si usa il calo di energia
        dal picco fino alla soglia di fine (stima: il tempo reale dipende dalla struttura)."""
        if self.state == DONE:
            return 1.0
        if self.excitation == 0 or self.n_ports == 0:
            return 0.0
        part = 0.0
        if self.energy_db is not None and self.peak_db is not None:
            span = self.peak_db - self.end_db
            if span > 0:
                part = min(max((self.peak_db - self.energy_db) / span, 0.0), 0.99)
        return ((self.excitation - 1) + part) / self.n_ports

    @property
    def elapsed(self) -> float:
        if self.t_start is None:
            return 0.0
        return (self.t_end or time.time()) - self.t_start

    def save_state(self) -> None:
        d = {k: getattr(self, k) for k in ("project_name", "state", "excitation", "n_ports",
                                           "timestep", "energy_db", "t_start", "t_end",
                                           "returncode", "message")}
        d["progress"] = self.progress
        tmp = os.path.join(self.path, "stato.json.tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(d, fh, indent=1)
        os.replace(tmp, os.path.join(self.path, "stato.json"))

    def farfield(self) -> dict | None:
        """Campo lontano del run (f, theta, phi, E, Dmax, Prad, P_in) o None."""
        return _load_ff(self.path)

    def fields(self, project=None) -> list:
        """Dump di campo del run (lista di fields.Dump; nome/frequenza dai monitor del progetto)."""
        from . import fields as fl
        mons = list(getattr(project, "monitors", []) or [])
        out = []
        for n, path in sorted(fl.find_dumps(self.sim_path).items()):
            m = mons[n - 1] if 0 < n <= len(mons) else None
            kind = os.path.basename(path)[-4] if m is None else m.kind
            out.append(fl.read_dump(path, m.name if m else f"mon{n}", kind, float(m.freq) if m else 0.0))
        return out

    def results(self) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
        """(f, S, z0) se il run ha prodotto sparams.npz."""
        f = os.path.join(self.sim_path, "sparams.npz")
        if not os.path.exists(f):
            return None
        d = np.load(f)
        return d["f"], d["S"], d["z0"]


def _load_ff(path: str) -> dict | None:
    f = os.path.join(path, "sim", "farfield.npz")
    if not os.path.exists(f):
        return None
    d = np.load(f)
    return {k: d[k] for k in d.files}


def prepare_run(project: Project, runs_root: str) -> Run:
    """Crea la cartella del run con copia del progetto e script generato."""
    base = os.path.join(runs_root, _slug(project.name))
    os.makedirs(base, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    n = 1
    while True:
        path = os.path.join(base, f"{stamp}_{n:03d}")
        try:
            os.mkdir(path)
            break
        except FileExistsError:
            n += 1
    script = generate_script(project)          # puo' sollevare ValueError (progetto non valido)
    project.save(os.path.join(path, "progetto.emsp.json"))
    with open(os.path.join(path, "simula.py"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(script)
    os.makedirs(os.path.join(path, "sim"), exist_ok=True)
    run = Run(path=path, project_name=project.name, n_ports=len(project.ports),
              end_db=10.0 * np.log10(project.sim.end_criteria))
    run.save_state()
    return run


def list_runs(runs_root: str, project_name: str | None = None) -> list[dict]:
    """Elenco dei run esistenti (piu' recenti per primi), letti da stato.json."""
    out = []
    if not os.path.isdir(runs_root):
        return out
    for prj in sorted(os.listdir(runs_root)):
        if project_name and prj != _slug(project_name):
            continue
        pdir = os.path.join(runs_root, prj)
        if not os.path.isdir(pdir):
            continue
        for r in sorted(os.listdir(pdir), reverse=True):
            sf = os.path.join(pdir, r, "stato.json")
            if os.path.exists(sf):
                try:
                    with open(sf, encoding="utf-8") as fh:
                        d = json.load(fh)
                except (OSError, ValueError):
                    continue
                d["path"] = os.path.join(pdir, r)
                out.append(d)
    return out


Callback = Callable[[Run], None]


class Runner:
    """Esegue un run alla volta nel processo figlio e ne segue l'uscita."""

    def __init__(self, python: str | None = None, on_update: Callback | None = None,
                 on_finish: Callback | None = None, on_line: Callable[[Run, str], None] | None = None,
                 extra_args: list[str] | None = None) -> None:
        self.python = python or sys.executable
        self.on_update = on_update or (lambda r: None)
        self.on_finish = on_finish or (lambda r: None)
        self.on_line = on_line or (lambda r, s: None)
        self.extra_args = extra_args or []
        self.run: Run | None = None
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self._stop = False
        self._last_save = 0.0

    @property
    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, run: Run) -> None:
        if self.busy:
            raise RuntimeError("un run e' gia' in corso")
        self.run = run
        self._stop = False
        run.state, run.t_start, run.t_end = RUNNING, time.time(), None
        run.excitation, run.timestep, run.energy_db, run.peak_db = 0, 0, None, None
        run.save_state()
        script = os.path.join(run.path, "simula.py")
        if FROZEN and self.python == sys.executable:      # nessun python esterno: l'exe stesso esegue lo script
            cmd = [self.python, RUN_FLAG, script, "--sim-path", run.sim_path] + self.extra_args
        else:
            cmd = [self.python, "-u", script, "--sim-path", run.sim_path] + self.extra_args
        kw: dict = dict(stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=run.path,
                        text=True, encoding="utf-8", errors="replace", bufsize=1)
        if os.name == "nt":
            kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        else:
            kw["start_new_session"] = True
        try:
            self._proc = subprocess.Popen(cmd, **kw)
        except OSError as e:                      # interprete non trovato / non eseguibile
            run.state, run.t_end, run.message = FAILED, time.time(), f"avvio impossibile: {e}"
            run.save_state()
            self.on_update(run)
            return
        self._thread = threading.Thread(target=self._pump, args=(run,), daemon=True)
        self._thread.start()
        self.on_update(run)

    def stop(self) -> None:
        """Ferma il run in corso (termina anche i processi figli)."""
        p = self._proc
        if p is None or p.poll() is not None:
            return
        self._stop = True
        try:
            if os.name == "nt":
                subprocess.call(["taskkill", "/PID", str(p.pid), "/T", "/F"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                os.killpg(os.getpgid(p.pid), signal.SIGTERM)
        except (ProcessLookupError, OSError):
            pass

    def wait(self, timeout: float | None = None) -> bool:
        if self._thread:
            self._thread.join(timeout)
        return not self.busy

    # ---- interno ----
    def _pump(self, run: Run) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        with open(os.path.join(run.path, "log.txt"), "w", encoding="utf-8", newline="\n") as log:
            for line in self._proc.stdout:
                log.write(line)
                log.flush()
                line = line.rstrip("\r\n")
                self._parse(run, line)
                self.on_line(run, line)
        rc = self._proc.wait()
        run.returncode, run.t_end = rc, time.time()
        if self._stop:
            run.state, run.message = STOPPED, "fermato dall'utente"
        elif rc == 0 and run.results() is not None:
            run.state = DONE
        elif rc == 0:
            run.state, run.message = DONE, "completato senza risultati (setup)"
        else:
            run.state, run.message = FAILED, f"codice di uscita {rc} (vedi log.txt)"
        run.save_state()
        self.on_update(run)
        self.on_finish(run)

    def _parse(self, run: Run, line: str) -> None:
        changed = False
        m = _RE_EXC.search(line)
        if m:
            run.excitation = int(m.group(1))
            run.peak_db, run.energy_db, run.timestep = None, None, 0
            changed = True
        m = _RE_ENERGY.search(line)
        if m:
            db = float(m.group(2))
            run.energy_db = db
            run.peak_db = db if run.peak_db is None else max(run.peak_db, db)
            changed = True
        m = _RE_TS.search(line)
        if m:
            run.timestep = int(m.group(1))
            changed = True
        if changed:
            now = time.time()
            self.on_update(run)
            if now - self._last_save > 2.0:
                self._last_save = now
                run.save_state()


class RunQueue:
    """Coda di run eseguiti uno dopo l'altro."""

    def __init__(self, runner: Runner) -> None:
        self.runner = runner
        self.pending: list[Run] = []
        self._lock = threading.Lock()
        self._user_finish = runner.on_finish
        runner.on_finish = self._finished

    def add(self, run: Run) -> None:
        with self._lock:
            self.pending.append(run)
        self._kick()

    def cancel(self, run: Run) -> bool:
        """Toglie dalla coda un run non ancora partito."""
        with self._lock:
            if run in self.pending:
                self.pending.remove(run)
                run.state, run.message = STOPPED, "annullato in coda"
                run.save_state()
                return True
        return False

    def clear(self) -> None:
        with self._lock:
            for r in self.pending:
                r.state, r.message = STOPPED, "annullato in coda"
                r.save_state()
            self.pending.clear()

    def _kick(self) -> None:
        with self._lock:
            if self.runner.busy or not self.pending:
                return
            run = self.pending.pop(0)
        self.runner.start(run)

    def _finished(self, run: Run) -> None:
        self._user_finish(run)
        # il thread di lettura sta per terminare: aspetta che `busy` torni falso
        threading.Thread(target=self._next, daemon=True).start()

    def _next(self) -> None:
        self.runner.wait(5.0)
        self._kick()
