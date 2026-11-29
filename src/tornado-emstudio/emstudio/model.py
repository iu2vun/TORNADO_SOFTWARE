"""Modello di progetto di EMStudio: dati puri, serializzabili in JSON.

Tutte le lunghezze sono nell'unita' del progetto (`Project.unit`, in metri:
1e-3 = mm); le frequenze sono in Hz. Il modello non dipende da openEMS: lo
script di simulazione lo produce `emstudio.generate`.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, fields, is_dataclass
import copy
from typing import Any

from .expr import evaluate, resolve_params

SCHEMA_VERSION = 1
C0 = 299792458.0
EPS0 = 8.8541878128e-12
AXES = ("x", "y", "z")
AXIS_INDEX = {"x": 0, "y": 1, "z": 2}
BC_NAMES = ("xmin", "xmax", "ymin", "ymax", "zmin", "zmax")
MATERIAL_KINDS = ("pec", "dielectric", "conductor", "sheet")
PRIMITIVE_KINDS = ("box", "cylinder", "sphere", "polygon")
PORT_KINDS = ("lumped", "msl", "rect_wg")


def _is_bc(s: str) -> bool:
    if s in ("PEC", "PMC", "MUR"):
        return True
    if s.startswith("PML_"):
        return s[4:].isdigit() and int(s[4:]) >= 4
    return False


@dataclass
class Material:
    name: str
    kind: str = "dielectric"          # pec | dielectric | conductor (volume con kappa) | sheet (lamina)
    eps_r: float = 1.0
    mue_r: float = 1.0
    kappa: float = 0.0                # S/m
    tan_d: float = 0.0                # tangente di perdita, convertita in kappa a tan_d_freq
    tan_d_freq: float | None = None   # Hz; None = centro banda del progetto
    thickness: float = 0.0            # sheet: spessore della lamina in metri; 0 = una profondita' di pelle

    @property
    def is_metal(self) -> bool:
        return self.kind in ("pec", "conductor", "sheet")

    def sheet_thickness(self, f_ref: float) -> float:
        """Spessore (m) della lamina conduttiva: quello impostato o una profondita' di pelle a f_ref."""
        if self.thickness > 0:
            return self.thickness
        return 1.0 / math.sqrt(math.pi * f_ref * 4e-7 * math.pi * self.kappa)

    def kappa_at(self, f_ref: float) -> float:
        """Conducibilita' equivalente (kappa + perdite dielettriche alla f_ref)."""
        f = self.tan_d_freq or f_ref
        return self.kappa + 2 * math.pi * f * EPS0 * self.eps_r * self.tan_d


@dataclass
class Primitive:
    kind: str                         # box | cylinder | sphere | polygon
    material: str
    name: str = ""
    priority: int | None = None       # None = automatico (dielettrici bassa, metalli alta)
    p1: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])   # box/cylinder
    p2: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    radius: float = 0.0               # cylinder/sphere
    center: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])  # sphere
    points: list[list[float]] = field(default_factory=list)  # polygon [[u, v], ...]
    axis: str = "z"                   # polygon: asse normale al piano
    elevation: float = 0.0            # polygon: quota lungo `axis`
    height: float = 0.0               # polygon: estrusione lungo `axis` (0 = lamina)

    def plane_axes(self) -> tuple[int, int]:
        """Assi dei vertici (u, v): permutazione ciclica come in CSXCAD
        (normale x -> (y, z); normale y -> (z, x); normale z -> (x, y))."""
        n = AXIS_INDEX[self.axis]
        return (n + 1) % 3, (n + 2) % 3

    def bbox(self) -> tuple[list[float], list[float]]:
        if self.kind == "box" or self.kind == "cylinder":
            lo = [min(a, b) for a, b in zip(self.p1, self.p2)]
            hi = [max(a, b) for a, b in zip(self.p1, self.p2)]
            if self.kind == "cylinder":
                r = abs(self.radius)
                ax = max(range(3), key=lambda i: abs(self.p2[i] - self.p1[i]))
                for i in range(3):
                    if i != ax:
                        lo[i] -= r
                        hi[i] += r
            return lo, hi
        if self.kind == "sphere":
            r = abs(self.radius)
            return [c - r for c in self.center], [c + r for c in self.center]
        if self.kind == "polygon":
            iu, iv = self.plane_axes()
            us = [p[0] for p in self.points]
            vs = [p[1] for p in self.points]
            lo = [0.0] * 3
            hi = [0.0] * 3
            n = AXIS_INDEX[self.axis]
            lo[iu], hi[iu] = min(us), max(us)
            lo[iv], hi[iv] = min(vs), max(vs)
            lo[n] = self.elevation
            hi[n] = self.elevation + self.height
            return lo, hi
        raise ValueError(f"primitiva sconosciuta: {self.kind}")


@dataclass
class Port:
    number: int                       # 1-based, indice nella matrice S
    kind: str = "lumped"              # lumped | msl | rect_wg
    start: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    stop: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    direction: str = "z"              # lumped: direzione del campo; msl/rect_wg: propagazione
    exc_dir: str = "z"                # msl: direzione del campo eccitato
    impedance: float = 50.0           # lumped: R; msl/rect_wg: impedenza di riferimento (info)
    material: str = ""                # msl: materiale metallico della traccia
    feed_shift: float = 0.0           # msl: spostamento del punto di alimentazione (unita')
    meas_shift: float = 0.0           # msl: spostamento del piano di misura (unita')
    feed_r: float | None = None       # msl: resistenza di alimentazione (None = infinita')
    wg_a: float = 0.0                 # rect_wg: lato a
    wg_b: float = 0.0                 # rect_wg: lato b
    mode: str = "TE10"                # rect_wg
    label: str = ""

    def bbox(self) -> tuple[list[float], list[float]]:
        return ([min(a, b) for a, b in zip(self.start, self.stop)],
                [max(a, b) for a, b in zip(self.start, self.stop)])


@dataclass
class Frequency:
    start: float = 1e9
    stop: float = 3e9
    points: int = 401

    @property
    def center(self) -> float:
        return 0.5 * (self.start + self.stop)


@dataclass
class Excitation:
    f0: float | None = None           # None = centro banda
    fc: float | None = None           # None = semi-larghezza di banda

    def resolve(self, fr: Frequency) -> tuple[float, float]:
        f0 = self.f0 if self.f0 else fr.center
        fc = self.fc if self.fc else max(0.5 * (fr.stop - fr.start), 0.05 * fr.stop)
        return f0, fc


@dataclass
class Boundary:
    types: list[str] = field(default_factory=lambda: ["PML_8"] * 6)  # ordine BC_NAMES
    padding: list[float | None] = field(default_factory=lambda: [None] * 6)  # unita'; None = auto


@dataclass
class MeshSettings:
    cells_per_wavelength: float = 20.0
    edge_refinement: bool = True      # regola 1/3-2/3 sui bordi dei metalli
    grading: float = 1.3              # rapporto massimo tra celle adiacenti
    min_cells_thin: int = 4           # celle minime nello spessore dei dielettrici sottili
    max_res: float | None = None      # limite assoluto (unita'), opzionale
    fixed: dict[str, list[float]] = field(
        default_factory=lambda: {"x": [], "y": [], "z": []})  # linee imposte dall'utente


@dataclass
class FarField:
    enabled: bool = False
    freqs: list[float] = field(default_factory=list)   # Hz
    theta_step: float = 5.0           # gradi
    phi_step: float = 5.0


@dataclass
class Monitor:
    """Monitor di campo in frequenza: dump di E o H su un piano (axis x|y|z, pos) o sul volume (vol)."""
    name: str = "mon"
    kind: str = "E"                   # E | H
    freq: float | str = 1e9           # Hz
    axis: str = "z"                   # x | y | z | vol
    pos: float | str = 0.0            # unita' (ignorato per vol)


@dataclass
class SimSettings:
    max_timesteps: int = 1_000_000
    end_criteria: float = 1e-5        # energia residua (-50 dB)
    threads: int = 0                  # 0 = tutti


@dataclass
class Project:
    name: str = "senza_nome"
    unit: float = 1e-3
    materials: list[Material] = field(default_factory=list)
    primitives: list[Primitive] = field(default_factory=list)
    ports: list[Port] = field(default_factory=list)
    frequency: Frequency = field(default_factory=Frequency)
    excitation: Excitation = field(default_factory=Excitation)
    boundary: Boundary = field(default_factory=Boundary)
    mesh: MeshSettings = field(default_factory=MeshSettings)
    sim: SimSettings = field(default_factory=SimSettings)
    farfield: FarField = field(default_factory=FarField)
    monitors: list[Monitor] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)   # nome -> numero o espressione
    notes: str = ""

    # ---- accesso ----
    def material(self, name: str) -> Material:
        for m in self.materials:
            if m.name == name:
                return m
        raise KeyError(f"materiale inesistente: {name!r}")

    def sorted_ports(self) -> list[Port]:
        return sorted(self.ports, key=lambda p: p.number)

    def bbox(self) -> tuple[list[float], list[float]]:
        """Ingombro di geometria e porte."""
        boxes = [p.bbox() for p in self.primitives] + [p.bbox() for p in self.ports]
        if not boxes:
            return [0.0] * 3, [0.0] * 3
        lo = [min(b[0][i] for b in boxes) for i in range(3)]
        hi = [max(b[1][i] for b in boxes) for i in range(3)]
        return lo, hi

    def wavelength(self, f: float, eps_r: float = 1.0) -> float:
        """Lunghezza d'onda nell'unita' del progetto."""
        return C0 / f / math.sqrt(eps_r) / self.unit

    # ---- parametri ----
    def resolved(self, overrides: dict[str, float] | None = None) -> "Project":
        """Copia con tutte le espressioni valutate (numeri puri). `overrides` forza il valore
        di alcuni parametri. ValueError se un'espressione non e' valida."""
        names = resolve_params(self.params, overrides)
        q = copy.deepcopy(self)
        _resolve_obj(q, names)
        q.params = dict(names)
        return q

    def used_params(self) -> set[str]:
        """Parametri effettivamente usati nei campi numerici."""
        from .expr import names_in
        found: set[str] = set()

        def walk(v: Any) -> None:
            if isinstance(v, str):
                found.update(names_in(v))
            elif isinstance(v, (list, tuple)):
                for x in v:
                    walk(x)
            elif isinstance(v, dict):
                for x in v.values():
                    walk(x)
        for obj in _numeric_objects(self):
            for f in _NUMERIC.get(type(obj), ()):
                walk(getattr(obj, f))
        return found

    # ---- validazione ----
    def validate(self) -> list[str]:
        """Elenco di errori bloccanti (vuoto = progetto simulabile)."""
        try:
            r = self.resolved()
        except ValueError as ex:
            return [str(ex)]
        return r._validate_numeric()

    def _validate_numeric(self) -> list[str]:
        e: list[str] = []
        if not (0 < self.unit <= 1.0):
            e.append("unita' non valida (metri per unita', es. 1e-3)")
        names = [m.name for m in self.materials]
        if len(set(names)) != len(names):
            e.append("nomi dei materiali duplicati")
        for m in self.materials:
            if m.kind not in MATERIAL_KINDS:
                e.append(f"materiale {m.name!r}: tipo {m.kind!r} sconosciuto")
            if m.eps_r < 1.0 or m.mue_r <= 0 or m.kappa < 0 or m.tan_d < 0 or m.thickness < 0:
                e.append(f"materiale {m.name!r}: parametri fuori campo")
            if m.kind == "sheet" and m.kappa <= 0:
                e.append(f"materiale {m.name!r}: la lamina conduttiva richiede kappa > 0")
        fr = self.frequency
        if not (0 < fr.start < fr.stop):
            e.append("banda di frequenza non valida (0 < start < stop)")
        if fr.points < 2:
            e.append("servono almeno 2 punti in frequenza")
        if not self.primitives:
            e.append("geometria vuota")
        for i, p in enumerate(self.primitives):
            tag = f"primitiva {i + 1} ({p.name or p.kind})"
            if p.kind not in PRIMITIVE_KINDS:
                e.append(f"{tag}: tipo sconosciuto")
                continue
            if p.material not in names:
                e.append(f"{tag}: materiale {p.material!r} inesistente")
            if p.kind in ("cylinder", "sphere") and p.radius <= 0:
                e.append(f"{tag}: raggio non positivo")
            if p.material in names and self.material(p.material).kind == "sheet":
                lo_, hi_ = p.bbox()
                flat = p.kind == "box" and sum(1 for a_, b_ in zip(lo_, hi_) if b_ - a_ == 0) >= 1
                flat = flat or (p.kind == "polygon" and p.height == 0)
                if not flat:
                    e.append(f"{tag}: la lamina conduttiva vale solo per box piatti o poligoni piani")
            if p.kind == "polygon":
                if len(p.points) < 3:
                    e.append(f"{tag}: servono almeno 3 vertici")
                if p.axis not in AXES:
                    e.append(f"{tag}: asse {p.axis!r} non valido")
                if p.height < 0:
                    e.append(f"{tag}: altezza negativa")
            if p.kind in ("box", "cylinder"):
                lo, hi = p.bbox()
                if p.kind == "box" and all(h - l == 0 for l, h in zip(lo, hi)):
                    e.append(f"{tag}: box di volume nullo")
        if not self.ports:
            e.append("nessuna porta definita")
        nums = [p.number for p in self.ports]
        if sorted(nums) != list(range(1, len(nums) + 1)):
            e.append("le porte devono essere numerate 1..N senza buchi")
        for p in self.ports:
            tag = f"porta {p.number}"
            if p.kind not in PORT_KINDS:
                e.append(f"{tag}: tipo sconosciuto")
                continue
            if p.direction not in AXES:
                e.append(f"{tag}: direzione non valida")
            if p.kind == "msl":
                if p.exc_dir not in AXES or p.exc_dir == p.direction:
                    e.append(f"{tag}: direzione di eccitazione non valida")
                if p.material not in names:
                    e.append(f"{tag}: serve il materiale metallico della traccia")
                elif self.material(p.material).kind != "pec":
                    e.append(f"{tag}: il materiale della traccia deve essere PEC")
            if p.kind == "lumped" and p.impedance <= 0:
                e.append(f"{tag}: impedenza non positiva")
            if p.kind == "rect_wg" and (p.wg_a <= 0 or p.wg_b <= 0):
                e.append(f"{tag}: lati a,b della guida non validi")
        if len(self.boundary.types) != 6 or not all(_is_bc(t) for t in self.boundary.types):
            e.append("condizioni al contorno non valide (PEC, PMC, MUR, PML_n con n>=4)")
        if len(self.boundary.padding) != 6:
            e.append("padding: servono 6 valori")
        ff = self.farfield
        if ff.enabled:
            if not ff.freqs or any(f <= 0 for f in ff.freqs):
                e.append("campo lontano: servono frequenze positive")
            elif not all(fr.start <= f <= fr.stop for f in ff.freqs):
                e.append("campo lontano: frequenze fuori dalla banda simulata")
            if not (0.5 <= ff.theta_step <= 30 and 0.5 <= ff.phi_step <= 30):
                e.append("campo lontano: passo angolare fuori campo (0.5..30 gradi)")
            for ax in range(3):
                if self.boundary.types[2 * ax + 1] in ("PEC", "PMC"):
                    e.append("campo lontano: PEC/PMC ammessi solo sul lato minimo (xmin, ymin, zmin)")
                    break
        seen = set()
        for mo in self.monitors:
            tag = f"monitor {mo.name!r}"
            if mo.name in seen or not mo.name.replace("_", "").isalnum():
                e.append(f"{tag}: nome duplicato o non valido (lettere, cifre, _)")
            seen.add(mo.name)
            if mo.kind not in ("E", "H"):
                e.append(f"{tag}: tipo E o H")
            if mo.axis not in ("x", "y", "z", "vol"):
                e.append(f"{tag}: asse x, y, z o vol")
            if not (fr.start <= mo.freq <= fr.stop):
                e.append(f"{tag}: frequenza fuori dalla banda simulata")
        if self.mesh.cells_per_wavelength < 6:
            e.append("celle per lunghezza d'onda troppo poche (< 6)")
        if self.mesh.grading < 1.05 or self.mesh.grading > 2.0:
            e.append("rapporto di graduazione fuori campo (1.05 .. 2)")
        return e

    # ---- JSON ----
    def to_dict(self) -> dict[str, Any]:
        d = _to_plain(self)
        d["schema"] = SCHEMA_VERSION
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Project":
        ver = d.get("schema", 1)
        if ver > SCHEMA_VERSION:
            raise ValueError(f"file creato da una versione piu' recente (schema {ver})")
        return _build(cls, d)

    def save(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(self.to_dict(), fh, indent=2, ensure_ascii=False)

    @classmethod
    def load(cls, path: str) -> "Project":
        with open(path, encoding="utf-8") as fh:
            return cls.from_dict(json.load(fh))


# ---------------------------------------------------------------- espressioni
_NUMERIC: dict[type, tuple[str, ...]] = {
    Material: ("eps_r", "mue_r", "kappa", "tan_d", "tan_d_freq", "thickness"),
    Primitive: ("p1", "p2", "radius", "center", "points", "elevation", "height"),
    Port: ("start", "stop", "impedance", "feed_shift", "meas_shift", "feed_r", "wg_a", "wg_b"),
    Frequency: ("start", "stop", "points"),
    Excitation: ("f0", "fc"),
    Boundary: ("padding",),
    MeshSettings: ("cells_per_wavelength", "grading", "max_res", "fixed"),
    FarField: ("freqs", "theta_step", "phi_step"),
    Monitor: ("freq", "pos"),
}


def _numeric_objects(p: "Project"):
    yield from p.materials
    yield from p.primitives
    yield from p.ports
    for o in (p.frequency, p.excitation, p.boundary, p.mesh, p.farfield):
        yield o
    yield from getattr(p, "monitors", [])


def _ev(v: Any, names: dict[str, float]) -> Any:
    if isinstance(v, str):
        return evaluate(v, names)
    if isinstance(v, list):
        return [_ev(x, names) for x in v]
    if isinstance(v, dict):
        return {k: _ev(x, names) for k, x in v.items()}
    return v


def _resolve_obj(p: "Project", names: dict[str, float]) -> None:
    for obj in _numeric_objects(p):
        for f in _NUMERIC.get(type(obj), ()):
            setattr(obj, f, _ev(getattr(obj, f), names))
    p.frequency.points = int(round(p.frequency.points))


# ---------------------------------------------------------------- serializzazione
def _to_plain(obj: Any) -> Any:
    if is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: _to_plain(getattr(obj, f.name)) for f in fields(obj)}
    if isinstance(obj, (list, tuple)):
        return [_to_plain(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _to_plain(v) for k, v in obj.items()}
    return obj


_LIST_TYPES = {"materials": Material, "primitives": Primitive, "ports": Port, "monitors": Monitor}
_NESTED = {"frequency": Frequency, "excitation": Excitation, "boundary": Boundary,
           "mesh": MeshSettings, "sim": SimSettings, "farfield": FarField}


def _build(cls: type, d: dict[str, Any]) -> Any:
    """Costruisce la dataclass ignorando le chiavi sconosciute (compatibilita' in avanti)."""
    kwargs: dict[str, Any] = {}
    for f in fields(cls):
        if f.name not in d:
            continue
        v = d[f.name]
        if cls is Project and f.name in _LIST_TYPES:
            v = [_build(_LIST_TYPES[f.name], x) for x in v]
        elif cls is Project and f.name in _NESTED:
            v = _build(_NESTED[f.name], v)
        kwargs[f.name] = v
    return cls(**kwargs)
