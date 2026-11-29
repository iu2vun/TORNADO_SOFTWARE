"""Finestra principale di Tornado EMStudio (tema HP 9845C).

Struttura dello schermo, dall'alto: riga di intestazione, area grafica (geometria 3D o
parametri S), area di testo con il registro, riga di comando `>`, separatore bianco,
softkey F1-F8 in video inverso e barra di stato. Tutto si comanda da softkey o da riga di
comando (AIUTO elenca i comandi).
"""
from __future__ import annotations

import os
import re
import sys
import time

import numpy as np
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
                               QPlainTextEdit, QStackedWidget, QVBoxLayout, QWidget)

from emstudio import __version__
from emstudio import edit
from emstudio import sweep as sw
from emstudio.mesh import generate_mesh, mesh_stats
from emstudio.model import Project
from emstudio.runner import (default_runs_root, DONE, FAILED, QUEUED, RUNNING, STOPPED, Run, RunQueue, Runner,
                             list_runs, prepare_run)
from emstudio.templates import microstrip_line, microstrip_stub
from emstudio.touchstone import write_touchstone
from tornado_ui import SoftKeyBar
from tornado_ui.theme import P

from .fieldview import FieldView
from .pattern import PatternView
from .sparplot import SParPlot
from .viewer import GeometryView

EXT = ".emsp.json"
HELP = """COMANDI (maiuscole/minuscole indifferenti)
  NUOVO LINEA [lung z0 er h]        progetto nuovo: linea microstrip (mm)
  NUOVO STUB [lung stub z0 er h]    linea con stub aperto
  NUOVO PATCH [f_GHz er h]          antenna patch con alimentazione ad inserto (+ campo lontano)
  NUOVO FILTRO [f_GHz n er h]       filtro a linee accoppiate (geometria di partenza)
  NUOVO CHEBY [f_GHz FBW n ripple_dB er h]   filtro a linee accoppiate SINTETIZZATO (Chebyshev)
  NUOVO GUIDA [WR90 lung iride]     tratto di guida rettangolare (modo TE10, iride opzionale)
  NUOVO CAVITA [a b d sonda]        cavita' rettangolare PEC con sonda (risonanze analitiche nelle note)
  IMPORTA "file" [mat] [quota]      DXF / Gerber -> lamine
  APRI [file]    SALVA [file]       progetto .emsp.json
  INFO   CHECK                      riepilogo e verifica del progetto
  FREQ f1 f2 [punti]                banda in GHz
  CELLE n                           celle per lunghezza d'onda
  MESH   GRIGLIA [ON|OFF]           calcola la mesh / mostrala nella vista 3D
  RUN   STOP   STORICO              simulazione (in coda), arresto, elenco dei run
  CARICA n|cartella                 apre i risultati di un run
  VISTA GEOM|SPAR|FF   TRACCE S11 S21   scelta della vista e delle tracce
  SWEEP nome v1 v2 n ... METRICA    scorre i valori di un parametro (una simulazione per punto)
  OTTIMIZZA nome lo hi ... METRICA [EVAL n]   cerca il minimo; APPLICA usa il migliore
    METRICHE: S11MAX f1 f2 | S11MIN f1 f2 | S21MIN f1 f2 | S21MAX f1 f2 | S11AT f | S21AT f | FRES [f1 f2] | BW
              | COMBK f0 | COMBQEX f0  (K e Qex dei modelli combline, vedi COMB)
              seguite da MIN | MAX | TARGET valore;  STOP ferma lo studio
  MONITOR nome E|H f_GHz x|y|z|VOL [pos] | MONITOR DEL nome   dump di campo (porta 1)
  CAMPO [nome] [MAG|ANIM|FERMA] [COMP x|y|z|AUTO] [TAGLIO x|y|z pos] [FASE gradi]   VISTA CAMPO
  FARFIELD f_GHz | OFF              attiva il campo lontano (eccitando la porta 1)
  FF [3D|POLARE|n|PHI gradi]        diagramma di irradiazione: modo, frequenza, piano
  DB | FASE                         grandezza del grafico
  ESPORTA [file.sNp]                scrive il Touchstone dei risultati
  PARAM [nome valore|=espr | DEL nome]  parametri usabili come quote (es. BOX pec 0 0 0 w 2*w h)
  AIUTO [EDIT]                      questo elenco / sintassi dei comandi di modifica
MODIFICA: MAT BOX CIL SFERA RETT POLI PORTA DEL MUOVI COPIA BC PAD ECCITA UNITA NOME
  SEL n|+|-|0   UNDO   REDO   NUOVO VUOTO [nome]"""


class _Bridge(QObject):
    point = Signal(int, int, object)
    study_done = Signal(object)
    update = Signal(object)
    finish = Signal(object)
    line = Signal(object, str)


def _split(text: str) -> list[str]:
    toks = re.findall(r'"[^"]*"|\S+', text)
    return [t[1:-1] if t.startswith('"') else t for t in toks]


class MainWindow(QMainWindow):
    def __init__(self, runs_root: str | None = None, python: str | None = None) -> None:
        super().__init__()
        self.setWindowTitle("TORNADO EMSTUDIO")
        self.project: Project | None = None
        self.path: str | None = None
        self.dirty = False
        self.mesh: dict[str, list[float]] | None = None
        self.results: tuple | None = None
        self.result_name = ""
        self.run: Run | None = None
        self.runs_root = runs_root or default_runs_root()
        self._visible: set[tuple[int, int]] = {(0, 0), (1, 0)}
        self.sel = 0
        self._undo: list[dict] = []
        self._redo: list[dict] = []

        self._bridge = _Bridge()
        self._bridge.point.connect(self._on_study_point)
        self._bridge.study_done.connect(self._on_study_done)
        self.study: sw.StudyThread | None = None
        self.last_study: sw.StudyResult | None = None
        self._study_prog = ""
        self._bridge.update.connect(self._on_run_update)
        self._bridge.finish.connect(self._on_run_finish)
        self._bridge.line.connect(self._on_run_line)
        self.runner = Runner(python=python, on_update=self._bridge.update.emit,
                             on_finish=self._bridge.finish.emit,
                             on_line=lambda r, s: self._bridge.line.emit(r, s))
        self.queue = RunQueue(self.runner)

        # ---- interfaccia ----
        c = QWidget()
        self.setCentralWidget(c)
        v = QVBoxLayout(c)
        v.setContentsMargins(4, 4, 4, 0)
        v.setSpacing(3)
        self.header = QLabel()
        self.header.setStyleSheet(f"background:{P.white};color:{P.black};padding:1px 6px;")
        v.addWidget(self.header)
        self.stack = QStackedWidget()
        self.geom = GeometryView()
        self.plot = SParPlot()
        self.stack.addWidget(self.geom)
        self.stack.addWidget(self.plot)
        self.pattern = PatternView()
        self.stack.addWidget(self.pattern)
        self.fieldv = FieldView()
        self.stack.addWidget(self.fieldv)
        self.dumps: list = []
        v.addWidget(self.stack, 5)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        v.addWidget(self.log, 2)
        row = QHBoxLayout()
        row.addWidget(QLabel(">"))
        self.prompt = QLineEdit()
        self.prompt.returnPressed.connect(self._enter)
        row.addWidget(self.prompt, 1)
        v.addLayout(row)
        sep = QFrame()
        sep.setFixedHeight(2)
        sep.setStyleSheet(f"background:{P.white};")
        v.addWidget(sep)
        self.softkeys = SoftKeyBar(self)
        v.addWidget(self.softkeys)
        self.status = QLabel()
        self.statusBar().addWidget(self.status, 1)

        self._hist: list[str] = []
        self._cmds = {
            "NUOVO": self.c_nuovo, "APRI": self.c_apri, "SALVA": self.c_salva, "INFO": self.c_info,
            "CHECK": self.c_check, "FREQ": self.c_freq, "CELLE": self.c_celle, "MESH": self.c_mesh,
            "GRIGLIA": self.c_griglia, "RUN": self.c_run, "STOP": self.c_stop, "STORICO": self.c_storico,
            "CARICA": self.c_carica, "VISTA": self.c_vista, "TRACCE": self.c_tracce, "DB": self.c_db,
            "FASE": self.c_fase, "ESPORTA": self.c_esporta, "AIUTO": self.c_aiuto, "HELP": self.c_aiuto,
            "SWEEP": self.c_sweep, "OTTIMIZZA": self.c_ottimizza, "APPLICA": self.c_applica,
            "FF": self.c_ff, "CAMPO": self.c_campo, "COMB": self.c_comb, "ESCI": lambda a: self.close(), "SEL": self.c_sel, "UNDO": self.c_undo, "REDO": self.c_redo,
        }
        for n in edit.EDIT_NAMES:
            self._cmds[n] = (lambda a, n=n: self.c_edit(n, a))
        self.menu_main()
        self._refresh()
        self.say(f"TORNADO EMSTUDIO {__version__}  -  AIUTO per l'elenco dei comandi")
        self.prompt.setFocus()

    # ================================================================ utilita'
    def say(self, text: str) -> None:
        self.log.appendPlainText(text)

    def err(self, text: str) -> None:
        self.log.appendPlainText("! " + text)

    def _refresh(self) -> None:
        name = self.project.name.upper() if self.project else "-"
        run = self.run
        state = run.state.upper() if run else "PRONTO"
        self.header.setText(f"TORNADO EMSTUDIO {__version__}   PROGETTO: {name}{'*' if self.dirty else ''}"
                            f"   {state}")
        parts = []
        if self.mesh and self.project:
            s = mesh_stats(self.project, self.mesh)
            parts.append(f"MESH {int(s['nx'])}x{int(s['ny'])}x{int(s['nz'])} = {s['cells'] / 1e6:.2f}M")
        if run is not None and run.state == RUNNING:
            parts.append(f"RUN {run.progress * 100:4.1f}%  PORTA {run.excitation}/{run.n_ports}  "
                         f"T {run.elapsed:5.0f}S"
                         + (f"  E {run.energy_db:.1f}DB" if run.energy_db is not None else ""))
        if self.queue.pending:
            parts.append(f"CODA {len(self.queue.pending)}")
        if self.study is not None and self.study.alive:
            parts.append(f"STUDIO {self._study_prog}")
        self.status.setText("  |  ".join(parts) if parts else "PRONTO")

    def view_project(self) -> Project | None:
        """Copia con le espressioni valutate (o None se non lo sono): per vista, mesh, info."""
        if self.project is None:
            return None
        try:
            return self.project.resolved()
        except ValueError:
            return None

    def _need_project(self) -> bool:
        if self.project is None:
            self.err("NESSUN PROGETTO (NUOVO LINEA, NUOVO STUB o APRI)")
            return False
        return True

    def _set_project(self, p: Project, path: str | None, dirty: bool) -> None:
        self.project, self.path, self.dirty = p, path, dirty
        self.mesh, self.sel = None, 0
        self._undo.clear()
        self._redo.clear()
        self.geom.selected = 0
        self.pattern.set_data(None)
        self.dumps = []
        self.fieldv.set_dump(None)
        self.geom.set_project(self.view_project(), None)
        self.stack.setCurrentWidget(self.geom)
        self._refresh()

    def _touch(self) -> None:
        self.dirty = True
        self.mesh = None
        self.geom.set_project(self.view_project(), None)
        self._refresh()

    # ================================================================ riga di comando
    def _enter(self) -> None:
        text = self.prompt.text().strip()
        self.prompt.clear()
        if text:
            self._hist.append(text)
            self.exec_command(text)

    def exec_command(self, text: str) -> None:
        self.say("> " + text)
        toks = _split(text)
        if not toks:
            return
        fn = self._cmds.get(toks[0].upper())
        if fn is None:
            self.err(f"COMANDO SCONOSCIUTO: {toks[0]}  (AIUTO)")
            return
        try:
            fn(toks[1:])
        except (ValueError, KeyError, OSError, IndexError) as e:
            self.err(str(e) or type(e).__name__)
        self._refresh()

    @staticmethod
    def _nums(a: list[str]) -> list[float]:
        try:
            return [float(x.replace(",", ".")) for x in a]
        except ValueError:
            raise ValueError("servono valori numerici") from None

    # ================================================================ comandi
    def c_aiuto(self, a) -> None:
        if a and a[0].upper().startswith("EDIT"):
            for k, v in edit.SYNTAX.items():
                self.say("  " + v)
            self.say("  SEL n|+|-|0    UNDO    REDO")
        elif a and a[0].upper().startswith("COMB"):
            from emstudio.filtri.comandi import AIUTO
            for riga in AIUTO:
                self.say("  " + riga.strip())
        else:
            self.say(HELP + "\n  COMB ...                           filtri combline (AIUTO COMB)")

    # ---- modifica ----
    def _snapshot(self) -> dict:
        return self.project.to_dict()

    def c_edit(self, name: str, a: list[str]) -> None:
        if not self._need_project():
            return
        snap = self._snapshot()
        try:
            msg, sel = edit.apply(self.project, name, a, self.sel)
        except ValueError:
            self.project = Project.from_dict(snap)          # annulla le modifiche a meta'
            raise
        self._undo.append(snap)
        del self._undo[:-100]
        self._redo.clear()
        self.sel = sel
        self.say(msg)
        self._after_edit()

    def _after_edit(self) -> None:
        n = len(self.project.primitives)
        self.sel = self.sel if 0 <= self.sel <= n else 0
        self.geom.selected = self.sel
        self._touch()

    def c_sel(self, a) -> None:
        if not self._need_project():
            return
        n = len(self.project.primitives)
        t = a[0] if a else "+"
        if t == "+":
            self.sel = self.sel % n + 1 if n else 0
        elif t == "-":
            self.sel = (self.sel - 2) % n + 1 if n else 0
        else:
            self.sel = int(t)
            if not 0 <= self.sel <= n:
                self.sel = 0
                raise ValueError(f"primitiva inesistente (1..{n})")
        self.geom.selected = self.sel
        self.geom.update()
        if self.sel:
            pr = self.project.primitives[self.sel - 1]
            lo, hi = self.view_project().primitives[self.sel - 1].bbox()
            self.say(f"SEL {self.sel}: {pr.kind} {pr.name or '-'} {pr.material}  "
                     f"[{', '.join(f'{x:.2f}' for x in lo)}]..[{', '.join(f'{x:.2f}' for x in hi)}]")
        else:
            self.say("NESSUNA SELEZIONE")

    def c_undo(self, a) -> None:
        if not self._need_project():
            return
        if not self._undo:
            raise ValueError("niente da annullare")
        self._redo.append(self._snapshot())
        self.project = Project.from_dict(self._undo.pop())
        self.say("ANNULLATO")
        self._after_edit()

    def c_redo(self, a) -> None:
        if not self._need_project():
            return
        if not self._redo:
            raise ValueError("niente da ripetere")
        self._undo.append(self._snapshot())
        self.project = Project.from_dict(self._redo.pop())
        self.say("RIPETUTO")
        self._after_edit()

    def c_nuovo(self, a) -> None:
        kind = (a[0] if a else "").upper()
        if kind == "GUIDA":
            from emstudio.templates import waveguide_section
            wr = a[1] if len(a) > 1 else "WR90"
            v = self._nums(a[2:])
            p = waveguide_section(wr, *v[:2])
            self._set_project(p, None, True)
            self.say(f"PROGETTO {p.name.upper()}: {p.notes}")
            return
        v = [] if kind == "VUOTO" else self._nums(a[1:])
        if kind == "CAVITA":
            from emstudio.templates import cavity_box
            p = cavity_box(*v[:4])
        elif kind == "CHEBY":
            from emstudio.synth import chebyshev_filter
            keys = ("f0", "fbw", "n", "ripple", "er", "h")
            vals = list(v)
            if vals:
                vals[0] *= 1e9
            if len(vals) > 2:
                vals[2] = int(vals[2])
            self.say("SINTESI IN CORSO (SOLVER 2D)...")
            QApplication.processEvents()
            p = chebyshev_filter(**dict(zip(keys, vals)))
        elif kind == "LINEA":
            keys = ("length", "z0", "er", "h")
            p = microstrip_line(**dict(zip(keys, v)))
        elif kind == "PATCH":
            from emstudio.templates import patch_antenna
            p = patch_antenna(**dict(zip(("f0", "er", "h"), [v[0] * 1e9] + v[1:] if v else [])))
        elif kind == "FILTRO":
            from emstudio.templates import coupled_line_filter
            keys = ("f0", "n_res", "er", "h")
            vals = ([v[0] * 1e9, int(v[1])] + v[2:]) if len(v) > 1 else ([v[0] * 1e9] if v else [])
            p = coupled_line_filter(**dict(zip(keys, vals)))
        elif kind == "VUOTO":
            from emstudio.model import Material
            p = Project(name="_".join(a[1:]) or "nuovo")
            p.materials = [Material("PEC", "pec")]
            self._set_project(p, None, True)
            self.say("PROGETTO VUOTO: MAT / BOX / RETT / PORTA ... (AIUTO EDIT)")
            return
        elif kind == "STUB":
            keys = ("length", "stub_len", "z0", "er", "h")
            p = microstrip_stub(**dict(zip(keys, v)))
        else:
            raise ValueError("NUOVO LINEA | STUB | PATCH | FILTRO | CHEBY | GUIDA | CAVITA | VUOTO")
        self._set_project(p, None, True)
        self.say(f"PROGETTO {p.name.upper()}: {p.notes}")

    def c_apri(self, a) -> None:
        path = a[0] if a else QFileDialog.getOpenFileName(self, "APRI PROGETTO", "", f"Progetti (*{EXT} *.json)")[0]
        if not path:
            return
        self._set_project(Project.load(path), path, False)
        self.say(f"APERTO {path}")

    def c_salva(self, a) -> None:
        if not self._need_project():
            return
        path = a[0] if a else self.path
        if not path:
            path = QFileDialog.getSaveFileName(self, "SALVA PROGETTO", self.project.name + EXT,
                                               f"Progetti (*{EXT})")[0]
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += EXT
        self.project.save(path)
        self.path, self.dirty = path, False
        self.say(f"SALVATO {path}")

    def c_info(self, a) -> None:
        if not self._need_project():
            return
        p = self.view_project()
        if p is None:
            self.err("espressioni non valutabili (PARAM)")
            return
        lo, hi = p.bbox()
        self.say(f"PROGETTO {p.name}   UNITA {p.unit:g} M   INGOMBRO "
                 f"{hi[0] - lo[0]:.2f} x {hi[1] - lo[1]:.2f} x {hi[2] - lo[2]:.2f}")
        self.say(f"BANDA {p.frequency.start / 1e9:g}-{p.frequency.stop / 1e9:g} GHZ  {p.frequency.points} PUNTI"
                 f"   CELLE/LAMBDA {p.mesh.cells_per_wavelength:g}   BC {' '.join(p.boundary.types)}")
        for m in p.materials:
            self.say(f"  MAT {m.name:<12} {m.kind:<10} ER {m.eps_r:g}  TAND {m.tan_d:g}  KAPPA {m.kappa:g}")
        for i, pr in enumerate(p.primitives, 1):
            lo_, hi_ = pr.bbox()
            self.say(f"{'>' if i == self.sel else ' '} {i:2d} {pr.kind:<8} {pr.name or '-':<16} {pr.material:<10} "
                     f"[{', '.join(f'{x:.2f}' for x in lo_)}]..[{', '.join(f'{x:.2f}' for x in hi_)}]")
        for pt in p.sorted_ports():
            self.say(f"  P{pt.number} {pt.kind:<8} DIR {pt.direction}  Z {pt.impedance:g}")

    def c_check(self, a) -> None:
        if not self._need_project():
            return
        e = self.project.validate()
        self.say("PROGETTO VALIDO" if not e else "")
        for x in e:
            self.err(x)

    def c_freq(self, a) -> None:
        if not self._need_project():
            return
        v = self._nums(a)
        if len(v) < 2:
            raise ValueError("FREQ f1 f2 [punti]   (GHz)")
        fr = self.project.frequency
        fr.start, fr.stop = v[0] * 1e9, v[1] * 1e9
        if len(v) > 2:
            fr.points = int(v[2])
        self._touch()
        self.say(f"BANDA {v[0]:g}-{v[1]:g} GHZ")

    def c_celle(self, a) -> None:
        if not self._need_project():
            return
        self.project.mesh.cells_per_wavelength = self._nums(a)[0]
        self._touch()
        self.say(f"CELLE/LAMBDA {self.project.mesh.cells_per_wavelength:g}")

    def c_mesh(self, a) -> None:
        if not self._need_project():
            return
        t = time.time()
        self.mesh = generate_mesh(self.project)
        self.geom.set_project(self.view_project(), self.mesh)
        s = mesh_stats(self.project, self.mesh)
        self.say(f"MESH {int(s['nx'])} x {int(s['ny'])} x {int(s['nz'])} = {s['cells'] / 1e6:.3f} MCELLE   "
                 f"CELLA MIN {s['min_cell']:.4g}   DT {s['dt_courant'] * 1e12:.2f} PS   ({time.time() - t:.2f} S)")

    def c_griglia(self, a) -> None:
        on = (a[0].upper() == "ON") if a else not self.geom.show_mesh
        if on and self.mesh is None and self.project:
            self.c_mesh([])
        self.geom.show_mesh = on
        self.geom.update()
        self.say("MESH VISIBILE" if on else "MESH NASCOSTA")

    def c_run(self, a) -> None:
        if not self._need_project():
            return
        try:
            run = prepare_run(self.project, self.runs_root)
        except ValueError as e:
            self.err(str(e))
            return
        self.run = run
        ecc = getattr(self, "_eccita_filtro", None)
        n_ris = self.comb.geo.n if hasattr(self, "comb") and self.comb.geo is not None else 0
        usa = bool(ecc) and self.project.name == "combline_filtro" and len(self.project.ports) == n_ris + 2
        self.runner.extra_args = ["--excite"] + [str(e) for e in ecc] if usa else []
        self.say(f"RUN {os.path.relpath(run.path, os.path.dirname(self.runs_root))}"
                 f"{'  (IN CODA)' if self.runner.busy else ''}")
        self.queue.add(run)

    def c_stop(self, a) -> None:
        if self.study is not None and self.study.alive:
            self.study.stop()
            self.say("ARRESTO DELLO STUDIO RICHIESTO")
        self.queue.clear()
        if self.runner.busy:
            self.runner.stop()
            self.say("ARRESTO RICHIESTO")
        else:
            self.say("NESSUN RUN IN CORSO")

    def c_storico(self, a) -> None:
        name = self.project.name if self.project else None
        lst = list_runs(self.runs_root, name)
        if not lst:
            self.say("NESSUN RUN")
        self._storico = lst
        for i, d in enumerate(lst[:20], 1):
            self.say(f"  {i:2d} {os.path.basename(d['path'])}  {d['state'].upper():<10} {d.get('progress', 0) * 100:4.0f}%")

    def c_carica(self, a) -> None:
        if not a:
            raise ValueError("CARICA n|cartella  (n dall'elenco di STORICO)")
        path = a[0]
        if path.isdigit():
            lst = getattr(self, "_storico", None) or list_runs(self.runs_root, self.project.name if self.project else None)
            path = lst[int(path) - 1]["path"]
        npz = os.path.join(path, "sim", "sparams.npz")
        if not os.path.exists(npz):
            raise ValueError("quel run non ha risultati")
        d = np.load(npz)
        self.show_results(d["f"], d["S"], os.path.basename(path.rstrip("\\/")))
        ff = os.path.join(path, "sim", "farfield.npz")
        if os.path.exists(ff):
            self.show_farfield(dict(np.load(ff)))
        r = Run(path=path.rstrip("\\/"), project_name="", n_ports=0, end_db=0.0)
        self._load_run_fields(r)

    def _load_run_fields(self, run: Run) -> None:
        try:
            self.show_fields(run.fields(self.project))
        except Exception as e:  # noqa: BLE001  (formato dump non verificato: non deve bloccare il resto)
            self.err(f"CAMPI NON LETTI: {e}")

    def c_vista(self, a) -> None:
        w = (a[0].upper() if a else "")
        if w.startswith("GEO"):
            self.stack.setCurrentWidget(self.geom)
        elif w.startswith("SPA") or w.startswith("S-"):
            self.stack.setCurrentWidget(self.plot)
        elif w.startswith("FF") or w.startswith("DIAG"):
            if self.pattern.data is None:
                raise ValueError("nessun campo lontano (FARFIELD f_GHz, poi RUN, oppure CARICA)")
            self.stack.setCurrentWidget(self.pattern)
        elif w.startswith("CAM"):
            if self.fieldv.dump is None:
                raise ValueError("nessun campo (MONITOR ..., RUN, oppure CARICA)")
            self.stack.setCurrentWidget(self.fieldv)
        else:
            raise ValueError("VISTA GEOM | SPAR | FF | CAMPO")

    def c_tracce(self, a) -> None:
        tr = set()
        for t in a:
            m = re.fullmatch(r"[sS](\d)(\d)", t)
            if not m:
                raise ValueError("TRACCE S11 S21 ...")
            tr.add((int(m.group(1)) - 1, int(m.group(2)) - 1))
        self._visible = tr
        self.plot.set_visible(sorted(tr))

    # ---- filtri combline ----
    def c_comb(self, a) -> None:
        """COMB SINTESI | GEO | SET | MODELLO | CURVA | IRIS | PRESA | TUNE | STATO  (vedi AIUTO COMB)"""
        from emstudio.filtri import comandi as cb
        if not hasattr(self, "comb"):
            self.comb = cb.Stato()
        run = self.run
        res = run.results() if run is not None and run.state == DONE else None
        r = cb.esegui(self.comb, a, self.project, res, getattr(self, "last_study", None))
        for riga in r.righe:
            self.say(riga)
        if r.progetto is not None:
            self._set_project(r.progetto, None, True)
            # filtro con porte di accordo: per reciprocita' e simmetria bastano le porte della meta' sinistra
            self._eccita_filtro = r.dati.get("eccitare")

    # ---- studi parametrici ----
    def _study_common(self, a: list[str]):
        if not self._need_project():
            return None
        if self.study is not None and self.study.alive:
            raise ValueError("uno studio e' gia' in corso (STOP)")
        if self.runner.busy:
            raise ValueError("c'e' un run in corso (STOP)")
        errs = self.project.validate()
        if errs:
            raise ValueError("progetto non valido: " + errs[0])
        return True

    def _opts(self, a: list[str]) -> tuple[list[str], int]:
        out, ev, i = [], 20, 0
        while i < len(a):
            if a[i].upper() in ("EVAL", "MAXEVAL") and i + 1 < len(a):
                ev = max(2, int(float(a[i + 1])))
                i += 2
            else:
                out.append(a[i])
                i += 1
        return out, ev

    def _start_study(self, kind: str, goal: sw.Goal, job) -> None:
        ev = sw.RunEvaluator(self.project, self.runs_root)
        ev.excite = sw.METRIC_EXCITE.get(goal.metric, ev.excite)
        self._study_prog = "0"
        self.say(f"{kind}: {goal.describe()}   (OGNI PUNTO = UNA SIMULAZIONE)")

        def target(ctl):
            ev.ctl = ctl
            return job(ev, ctl)
        thr = sw.StudyThread(target, self._bridge.study_done.emit, evaluator=ev)
        ev.ctl = thr.ctl
        self.study = thr
        thr.start()

    def c_sweep(self, a) -> None:
        """SWEEP nome v1 v2 n [nome v1 v2 n ...] METRICA [args] [MIN|MAX|TARGET x]"""
        if not self._study_common(a):
            return
        axes: dict[str, list[float]] = {}
        i = 0
        while i < len(a) and a[i].upper() not in sw.METRICS:
            if i + 3 >= len(a):
                raise ValueError("SWEEP nome v1 v2 n  ...  METRICA [args]")
            n = int(float(a[i + 3]))
            if n < 1:
                raise ValueError("servono almeno 1 valore per parametro")
            axes[a[i]] = [float(x) for x in np.linspace(float(a[i + 1]), float(a[i + 2]), n)]
            i += 4
        if not axes:
            raise ValueError("SWEEP nome v1 v2 n  ...  METRICA [args]")
        goal = sw.parse_goal(a[i:])
        total = int(np.prod([len(v) for v in axes.values()]))
        self.say(f"{total} PUNTI")
        self._start_study("SWEEP", goal, lambda ev, ctl: sw.run_sweep(
            ev, axes, goal, on_point=lambda k, n, p: self._bridge.point.emit(k, n, p), ctl=ctl))

    def c_ottimizza(self, a) -> None:
        """OTTIMIZZA nome lo hi [nome lo hi ...] METRICA [args] [MIN|MAX|TARGET x] [EVAL n]"""
        if not self._study_common(a):
            return
        a, max_ev = self._opts(a)
        names, bounds, i = [], [], 0
        while i < len(a) and a[i].upper() not in sw.METRICS:
            if i + 2 >= len(a):
                raise ValueError("OTTIMIZZA nome lo hi ...  METRICA [args]")
            names.append(a[i])
            bounds.append((float(a[i + 1]), float(a[i + 2])))
            i += 3
        if not names:
            raise ValueError("OTTIMIZZA nome lo hi ...  METRICA [args]")
        cur = self.project.resolved().params
        for n in names:
            if n not in cur:
                raise ValueError(f"parametro {n!r} inesistente (PARAM)")
            if isinstance(self.project.params.get(n), str):
                raise ValueError(f"il parametro {n!r} e' un'espressione: si ottimizzano solo i valori numerici")
        x0 = [min(max(cur[n], lo), hi) for n, (lo, hi) in zip(names, bounds)]
        goal = sw.parse_goal(a[i:])
        self._start_study("OTTIMIZZA", goal, lambda ev, ctl: sw.run_optimize(
            ev, names, x0, bounds, goal, max_evals=max_ev,
            on_point=lambda k, n, p: self._bridge.point.emit(k, n, p), ctl=ctl))

    def _on_study_point(self, k: int, n: int, pt) -> None:
        self._study_prog = f"{k}/{n}"
        pr = "  ".join(f"{n_}={v:.4g}" for n_, v in pt.params.items())
        if pt.error:
            self.err(f"{k}/{n}  {pr}  ERRORE: {pt.error}")
        else:
            self.say(f"  {k}/{n}  {pr}   ->  {pt.value:.4g}")
        self._refresh()

    def _on_study_done(self, res) -> None:
        self._study_prog = ""
        if isinstance(res, Exception):
            self.err(f"STUDIO FALLITO: {res}")
            self._refresh()
            return
        self.last_study = res
        if res.best is not None:
            b = res.best
            self.say(f"MIGLIORE: " + "  ".join(f"{k}={v:.5g}" for k, v in b.params.items())
                     + f"   VALORE {b.value:.4g}   ({len(res.points)} PUNTI, {res.elapsed:.0f} S)"
                     + ("   [FERMATO]" if res.stopped else "") + "   APPLICA per usarlo")
        else:
            self.err("NESSUN PUNTO VALIDO" + ("  [FERMATO]" if res.stopped else ""))
        if res.points and self.project:
            d = os.path.join(self.runs_root, re.sub(r"[^A-Za-z0-9_.-]+", "_", self.project.name))
            os.makedirs(d, exist_ok=True)
            path = os.path.join(d, time.strftime("studio_%Y%m%d_%H%M%S.csv"))
            res.save_csv(path)
            self.say(f"TABELLA {path}")
        self._refresh()

    def c_applica(self, a) -> None:
        if self.last_study is None or self.last_study.best is None:
            raise ValueError("nessuno studio da applicare (SWEEP o OTTIMIZZA)")
        for k, v in self.last_study.best.params.items():
            self.exec_command(f"PARAM {k} {v:.6g}")

    def c_ff(self, a) -> None:
        """FF [3D|POLARE|n|PHI x]: modo del diagramma, frequenza n, piano di taglio."""
        if self.pattern.data is None:
            raise ValueError("nessun campo lontano (FARFIELD f_GHz, poi RUN, oppure CARICA)")
        i = 0
        while i < len(a):
            t = a[i].upper()
            if t == "3D":
                self.pattern.set_mode("3D")
            elif t.startswith("POL"):
                self.pattern.set_mode("POLARE")
            elif t == "PHI":
                self.pattern.cut_phi = float(a[i + 1].replace(",", "."))
                i += 1
                self.pattern.set_mode("POLARE")
            elif t.isdigit():
                self.pattern.set_freq_index(int(t) - 1)
            else:
                raise ValueError("FF 3D | POLARE | n | PHI gradi")
            i += 1
        self.stack.setCurrentWidget(self.pattern)
        self.pattern.update()
        self.say(self.pattern.summary())

    def c_db(self, a) -> None:
        self.plot.set_mode("DB")

    def c_fase(self, a) -> None:
        self.plot.set_mode("FASE")

    def c_esporta(self, a) -> None:
        if self.results is None:
            raise ValueError("nessun risultato da esportare")
        f, S, z0 = self.results
        n = S.shape[1]
        path = a[0] if a else QFileDialog.getSaveFileName(self, "ESPORTA TOUCHSTONE", f"risultato.s{n}p",
                                                          f"Touchstone (*.s{n}p)")[0]
        if not path:
            return
        S2 = np.nan_to_num(S)
        write_touchstone(path, f, S2, float(np.nanmean(z0)) if z0.size else 50.0, "RI",
                         comment=f"Tornado EMStudio {__version__} - {self.result_name}")
        self.say(f"TOUCHSTONE {path}")

    # ================================================================ risultati e run
    def show_results(self, f, S, name: str) -> None:
        z0 = np.full((len(f), S.shape[1]), 50.0)
        self.results, self.result_name = (np.asarray(f), np.asarray(S), z0), name
        self.plot.set_data(f, S, f"S-PARAMETRI  {name}")
        vis = sorted((i, j) for i, j in self._visible if i < S.shape[1] and j < S.shape[1])
        self.plot.set_visible(vis or [(0, 0)])
        self.stack.setCurrentWidget(self.plot)

    def show_fields(self, dumps: list) -> None:
        self.dumps = dumps
        if not dumps:
            return
        self.fieldv.set_dump(dumps[0], dumps[0].name.upper())
        self.say("CAMPI: " + ", ".join(f"{d.name}({d.kind})" for d in dumps) + "   (VISTA CAMPO, CAMPO nome)")

    def c_campo(self, a) -> None:
        """CAMPO [nome] [MAG|ANIM|FERMA] [COMP x|y|z|AUTO] [TAGLIO x|y|z pos] [FASE gradi]"""
        if not self.dumps:
            raise ValueError("nessun campo caricato (MONITOR ..., RUN, oppure CARICA)")
        fv = self.fieldv
        i = 0
        while i < len(a):
            t = a[i].upper()
            if t in ("MAG", "ANIM", "FERMA"):
                if t == "FERMA":
                    fv.stop_anim()
                else:
                    fv.set_mode(t)
            elif t == "COMP" and i + 1 < len(a):
                i += 1
                fv.comp = {"X": 0, "Y": 1, "Z": 2}.get(a[i].upper(), -1)
            elif t == "FASE" and i + 1 < len(a):
                i += 1
                fv.phase = float(a[i].replace(",", ".")) * np.pi / 180
            elif t == "TAGLIO" and i + 2 < len(a):
                ax = "xyz".find(a[i + 1].lower())
                if ax < 0:
                    raise ValueError("TAGLIO x|y|z posizione")
                pos = float(a[i + 2].replace(",", "."))
                d = fv.dump
                fv.axis, fv.index = ax, int(np.argmin(np.abs(d.axes[ax] - pos)))
                i += 2
            else:
                m = [d for d in self.dumps if d.name.lower() == a[i].lower()]
                if not m:
                    raise ValueError(f"monitor {a[i]!r} sconosciuto: " + ", ".join(d.name for d in self.dumps))
                fv.set_dump(m[0], m[0].name.upper())
            i += 1
        self.stack.setCurrentWidget(fv)
        fv.update()
        self.say(fv.summary())

    def show_farfield(self, d: dict) -> None:
        self.pattern.set_data(d)
        self.say("CAMPO LONTANO: " + self.pattern.summary() + "   (VISTA FF)")

    def _on_run_update(self, run: Run) -> None:
        if run is self.run or self.run is None:
            self._refresh()

    def _on_run_line(self, run: Run, line: str) -> None:
        if line.strip() and not line.startswith("[@"):         # le righe di avanzamento stanno nella barra
            self.say("  " + line)

    def _on_run_finish(self, run: Run) -> None:
        self.run = run
        if run.state == DONE:
            self.say(f"RUN FINITO in {run.elapsed:.1f} S")
            res = run.results()
            if res is not None:
                self.show_results(res[0], res[1], os.path.basename(run.path))
            ff = run.farfield()
            if ff is not None:
                self.show_farfield(ff)
            self._load_run_fields(run)
        elif run.state == FAILED:
            self.err(f"RUN FALLITO: {run.message}")
        elif run.state == STOPPED:
            self.say("RUN FERMATO")
        self._refresh()

    def closeEvent(self, ev) -> None:
        self.fieldv.stop_anim()
        if self.study is not None and self.study.alive:
            self.study.stop()
            self.study.join(10)
        self.queue.clear()
        if self.runner.busy:
            self.runner.stop()
            self.runner.wait(5)
        super().closeEvent(ev)

    # ================================================================ softkey
    def _keys(self, keys) -> None:
        self.softkeys.set_keys(keys)

    def _cmd(self, text: str):
        return lambda: self.exec_command(text)

    def menu_main(self) -> None:
        self._keys([("PROGETTO", self.menu_prog), ("GEOME-\nTRIA", self.menu_geom), ("MESH", self.menu_mesh),
                    ("SIMULA", self.menu_sim), ("RISUL-\nTATI", self.menu_res), ("VISTA", self.menu_view),
                    ("AIUTO", self._cmd("AIUTO")), ("ESCI", self.close)])

    def menu_prog(self) -> None:
        self._keys([("NUOVO\nLINEA", self._cmd("NUOVO LINEA")), ("NUOVO\nSTUB", self._cmd("NUOVO STUB")),
                    ("NUOVO\nPATCH", self._cmd("NUOVO PATCH")), ("NUOVO\nFILTRO", self._cmd("NUOVO FILTRO")),
                    ("APRI", self._cmd("APRI")), ("SALVA", self._cmd("SALVA")),
                    ("NUOVO\nVUOTO", self._cmd("NUOVO VUOTO")), ("INDIETRO", self.menu_main)])

    def menu_geom(self) -> None:
        self._keys([("ELENCO", self._cmd("INFO")), ("CONTROLLA", self._cmd("CHECK")), ("SEL\n+", self._cmd("SEL +")),
                    ("SEL\n-", self._cmd("SEL -")), ("ELIMINA", self._cmd("DEL")), ("UNDO", self._cmd("UNDO")),
                    ("REDO", self._cmd("REDO")), ("INDIETRO", self.menu_main)])

    def menu_mesh(self) -> None:
        def celle(d):
            if self.project:
                self.exec_command(f"CELLE {max(6, self.project.mesh.cells_per_wavelength + d):g}")
                self.exec_command("MESH")
        self._keys([("CALCOLA", self._cmd("MESH")), ("MOSTRA\nMESH", self._cmd("GRIGLIA")),
                    ("PIU'\nFINE", lambda: celle(+4)), ("PIU'\nGROSSA", lambda: celle(-4)), ("", None),
                    ("", None), ("", None), ("INDIETRO", self.menu_main)])

    def menu_sim(self) -> None:
        self._keys([("AVVIA", self._cmd("RUN")), ("STOP", self._cmd("STOP")), ("STORICO", self._cmd("STORICO")),
                    ("APPLICA\nMIGLIORE", self._cmd("APPLICA")), ("", None), ("", None), ("", None), ("INDIETRO", self.menu_main)])

    def _toggle(self, tr: tuple[int, int]):
        def f():
            v = set(self._visible)
            v ^= {tr}
            self._visible = v or {tr}
            self.plot.set_visible(sorted(self._visible))
            self.stack.setCurrentWidget(self.plot)
        return f

    def menu_res(self) -> None:
        self._keys([("S11", self._toggle((0, 0))), ("S21", self._toggle((1, 0))), ("S12", self._toggle((0, 1))),
                    ("S22", self._toggle((1, 1))), ("DB", self._cmd("DB")), ("FASE", self._cmd("FASE")),
                    ("ESPORTA\nTOUCHSTONE", self._cmd("ESPORTA")), ("INDIETRO", self.menu_main)])

    def menu_view(self) -> None:
        self._keys([("GEOM\n3D", self._cmd("VISTA GEOM")), ("S-PAR", self._cmd("VISTA SPAR")),
                    ("DIAGR.\nIRRAD.", self._cmd("VISTA FF")), ("RIPRISTINA", self.geom.reset_view),
                    ("MESH\nON/OFF", self._cmd("GRIGLIA")), ("FF\n3D", self._cmd("FF 3D")),
                    ("FF\nPOLARE", self._cmd("FF POLARE")), ("INDIETRO", self.menu_main)])
