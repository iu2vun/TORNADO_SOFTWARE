"""Editor del progetto a comandi (senza Qt): materiali, primitive, porte, contorno.

Ogni comando riceve il progetto e i parametri (token) e ritorna un messaggio; solleva
ValueError con testo chiaro se i parametri non vanno. Gli indici delle primitive sono
a partire da 1, come nell'elenco. `apply` e' il punto d'ingresso usato dalla finestra.
"""
from __future__ import annotations

import copy

from .expr import CONSTANTS, evaluate, resolve_params
from .model import AXES, BC_NAMES, Material, Port, Primitive, Project, _is_bc

_CTX: Project | None = None        # progetto su cui lavora apply(): serve a validare le espressioni

SYNTAX = {
    "MAT": "MAT nome PEC | DIEL er [tand] | COND kappa | LAMINA kappa [spessore_m]",
    "BOX": "BOX mat x1 y1 z1 x2 y2 z2 [nome]",
    "CIL": "CIL mat x1 y1 z1 x2 y2 z2 raggio [nome]",
    "SFERA": "SFERA mat cx cy cz raggio [nome]",
    "RETT": "RETT mat x1 y1 x2 y2 quota [altezza] [asse]   (lamina se altezza = 0)",
    "POLI": "POLI mat asse quota altezza x1 y1 x2 y2 x3 y3 ... [nome]   (vertici nel piano ciclico)",
    "PORTA": "PORTA LUMPED n x1 y1 z1 x2 y2 z2 dir [R] | MSL n x1 y1 z1 x2 y2 z2 dir exc mat [feed meas] "
             "| WG n x1 y1 z1 x2 y2 z2 dir a b [modo]",
    "DEL": "DEL [G n | P n | M nome]   (senza argomenti: la primitiva selezionata)",
    "MUOVI": "MUOVI [n | Pn] dx dy dz",
    "COPIA": "COPIA [n] dx dy dz",
    "BC": "BC TUTTI tipo | BC XMIN|XMAX|YMIN|YMAX|ZMIN|ZMAX tipo | BC t1 t2 t3 t4 t5 t6   (PEC PMC MUR PML_8)",
    "PAD": "PAD a1 a2 a3 a4 a5 a6   (xmin xmax ymin ymax zmin zmax; A = automatico)",
    "ECCITA": "ECCITA AUTO | ECCITA f0 fc   (GHz)",
    "UNITA": "UNITA mm|um|cm|m|in   (le coordinate non vengono riscalate)",
    "NOME": "NOME testo",
    "PARAM": "PARAM | PARAM nome valore|=espressione | PARAM DEL nome   (usabili in ogni quota: BOX pec 0 0 0 w l/2 h)",
    "MONITOR": "MONITOR | MONITOR nome E|H f_GHz x|y|z|VOL [pos] | MONITOR DEL nome   (dump di campo in frequenza, porta 1)",
    "IMPORTA": 'IMPORTA "file" [materiale] [quota] [ORIGINE] [PIANO x|y|z]   (DXF o Gerber: contorni chiusi -> lamine)',
    "FARFIELD": "FARFIELD f_GHz [f2 ...] [PASSO gradi] | FARFIELD OFF   (diagramma di irradiazione NF2FF)",
}

_KIND = {"PEC": "pec", "DIEL": "dielectric", "DIELETTRICO": "dielectric",
         "COND": "conductor", "CONDUTTORE": "conductor", "LAMINA": "sheet", "SHEET": "sheet"}
_UNITS = {"M": 1.0, "CM": 1e-2, "MM": 1e-3, "UM": 1e-6, "IN": 25.4e-3}


def _f(t: str):
    """Numero oppure espressione (parametri ammessi): l'espressione resta nel progetto."""
    try:
        return float(t.replace(",", "."))
    except ValueError:
        pass
    if _CTX is None:
        raise ValueError(f"valore numerico atteso, trovato {t!r}")
    evaluate(t, resolve_params(_CTX.params))            # solleva ValueError se non valida
    return t.strip().lstrip("=").strip()


def _fn(t: str) -> float:
    """Come _f ma sempre numerico (valuta subito le espressioni)."""
    v = _f(t)
    return v if isinstance(v, float) else evaluate(v, resolve_params(_CTX.params if _CTX else {}))


def _add(a, d: float):
    return a + d if isinstance(a, (int, float)) else f"({a})+({d:g})"


def _need(args: list[str], n: int, cmd: str) -> None:
    if len(args) < n:
        raise ValueError("uso: " + SYNTAX[cmd])


def _axis(t: str) -> str:
    a = t.lower()
    if a not in AXES:
        raise ValueError(f"asse {t!r} non valido (x, y, z)")
    return a


def _mat(p: Project, name: str) -> str:
    for m in p.materials:
        if m.name.lower() == name.lower():
            return m.name
    raise ValueError(f"materiale {name!r} inesistente (MAT per crearlo)")


def _idx(p: Project, t: str) -> int:
    try:
        i = int(t)
    except ValueError:
        raise ValueError(f"indice atteso, trovato {t!r}") from None
    if not 1 <= i <= len(p.primitives):
        raise ValueError(f"primitiva {i} inesistente (1..{len(p.primitives)})")
    return i


def translate(pr: Primitive, d: list[float]) -> None:
    if pr.kind in ("box", "cylinder"):
        pr.p1 = [_add(a, b) for a, b in zip(pr.p1, d)]
        pr.p2 = [_add(a, b) for a, b in zip(pr.p2, d)]
    elif pr.kind == "sphere":
        pr.center = [_add(a, b) for a, b in zip(pr.center, d)]
    else:
        iu, iv = pr.plane_axes()
        pr.points = [[_add(q[0], d[iu]), _add(q[1], d[iv])] for q in pr.points]
        pr.elevation = _add(pr.elevation, d[AXES.index(pr.axis)])


# ---------------------------------------------------------------- comandi
def c_mat(p: Project, a: list[str]) -> str:
    _need(a, 2, "MAT")
    name, kind = a[0], _KIND.get(a[1].upper())
    if kind is None:
        raise ValueError("tipo materiale: PEC, DIEL, COND o LAMINA")
    if kind == "pec":
        m = Material(name, "pec")
    elif kind == "dielectric":
        _need(a, 3, "MAT")
        m = Material(name, kind, eps_r=_f(a[2]), tan_d=_f(a[3]) if len(a) > 3 else 0.0)
    elif kind == "sheet":
        _need(a, 3, "MAT")
        m = Material(name, kind, kappa=_f(a[2]), thickness=_f(a[3]) if len(a) > 3 else 0.0)
    else:
        _need(a, 3, "MAT")
        m = Material(name, kind, kappa=_f(a[2]))
    for i, old in enumerate(p.materials):
        if old.name.lower() == name.lower():
            p.materials[i] = m
            return f"MATERIALE {name} AGGIORNATO"
    p.materials.append(m)
    return f"MATERIALE {name} AGGIUNTO"


def c_box(p: Project, a: list[str]) -> str:
    _need(a, 7, "BOX")
    pr = Primitive("box", _mat(p, a[0]), a[7] if len(a) > 7 else "", p1=[_f(x) for x in a[1:4]],
                   p2=[_f(x) for x in a[4:7]])
    p.primitives.append(pr)
    return f"BOX {len(p.primitives)} AGGIUNTO"


def c_cil(p: Project, a: list[str]) -> str:
    _need(a, 8, "CIL")
    pr = Primitive("cylinder", _mat(p, a[0]), a[8] if len(a) > 8 else "", p1=[_f(x) for x in a[1:4]],
                   p2=[_f(x) for x in a[4:7]], radius=_f(a[7]))
    p.primitives.append(pr)
    return f"CILINDRO {len(p.primitives)} AGGIUNTO"


def c_sfera(p: Project, a: list[str]) -> str:
    _need(a, 5, "SFERA")
    pr = Primitive("sphere", _mat(p, a[0]), a[5] if len(a) > 5 else "", center=[_f(x) for x in a[1:4]],
                   radius=_f(a[4]))
    p.primitives.append(pr)
    return f"SFERA {len(p.primitives)} AGGIUNTA"


def c_rett(p: Project, a: list[str]) -> str:
    _need(a, 6, "RETT")
    x1, y1, x2, y2, q = (_f(t) for t in a[1:6])
    h = _f(a[6]) if len(a) > 6 else 0.0
    ax = _axis(a[7]) if len(a) > 7 else "z"
    pr = Primitive("polygon", _mat(p, a[0]), "", points=[[x1, y1], [x2, y1], [x2, y2], [x1, y2]],
                   axis=ax, elevation=q, height=h)
    p.primitives.append(pr)
    sheet = isinstance(h, float) and h == 0
    return f"RETTANGOLO {len(p.primitives)} AGGIUNTO ({'LAMINA' if sheet else 'ESTRUSO'})"


def c_poli(p: Project, a: list[str]) -> str:
    _need(a, 8, "POLI")
    nums = a[4:]
    name = ""
    if len(nums) % 2:                          # numero dispari: l'ultimo e' il nome
        name = nums.pop()
    if len(nums) < 6:
        raise ValueError("servono almeno 3 vertici (x y)")
    pts = [[_f(nums[i]), _f(nums[i + 1])] for i in range(0, len(nums), 2)]
    pr = Primitive("polygon", _mat(p, a[0]), name, points=pts, axis=_axis(a[1]),
                   elevation=_f(a[2]), height=_f(a[3]))
    p.primitives.append(pr)
    return f"POLIGONO {len(p.primitives)} AGGIUNTO ({len(pts)} VERTICI)"


def c_porta(p: Project, a: list[str]) -> str:
    _need(a, 9, "PORTA")
    kind = {"LUMPED": "lumped", "MSL": "msl", "WG": "rect_wg"}.get(a[0].upper())
    if kind is None:
        raise ValueError("tipo porta: LUMPED, MSL o WG")
    num = int(_fn(a[1]))
    pt = Port(number=num, kind=kind, start=[_f(x) for x in a[2:5]], stop=[_f(x) for x in a[5:8]],
              direction=_axis(a[8]), label=f"P{num}")
    rest = a[9:]
    if kind == "lumped" and rest:
        pt.impedance = _f(rest[0])
    elif kind == "msl":
        if len(rest) < 2:
            raise ValueError("uso: " + SYNTAX["PORTA"])
        pt.exc_dir, pt.material = _axis(rest[0]), _mat(p, rest[1])
        if len(rest) > 3:
            pt.feed_shift, pt.meas_shift = _f(rest[2]), _f(rest[3])
    elif kind == "rect_wg":
        if len(rest) < 2:
            raise ValueError("uso: " + SYNTAX["PORTA"])
        pt.wg_a, pt.wg_b = _f(rest[0]), _f(rest[1])
        if len(rest) > 2:
            pt.mode = rest[2].upper()
    for i, old in enumerate(p.ports):
        if old.number == num:
            p.ports[i] = pt
            return f"PORTA {num} SOSTITUITA"
    p.ports.append(pt)
    return f"PORTA {num} ({kind}) AGGIUNTA"


def c_del(p: Project, a: list[str], sel: int) -> str:
    if not a:
        if not sel:
            raise ValueError("nessuna primitiva selezionata (SEL n)")
        a = ["G", str(sel)]
    _need(a, 2, "DEL")
    w, ref = a[0].upper(), a[1]
    if w == "G":
        i = _idx(p, ref)
        pr = p.primitives.pop(i - 1)
        return f"PRIMITIVA {i} ({pr.name or pr.kind}) ELIMINATA"
    if w == "P":
        n = int(_fn(ref))
        before = len(p.ports)
        p.ports = [x for x in p.ports if x.number != n]
        if len(p.ports) == before:
            raise ValueError(f"porta {n} inesistente")
        for k, x in enumerate(p.sorted_ports(), 1):      # rinumera 1..N
            x.number = k
        return f"PORTA {n} ELIMINATA (PORTE RINUMERATE)"
    if w == "M":
        name = _mat(p, ref)
        if any(pr.material == name for pr in p.primitives) or any(x.material == name for x in p.ports):
            raise ValueError(f"materiale {name} in uso")
        p.materials = [m for m in p.materials if m.name != name]
        return f"MATERIALE {name} ELIMINATO"
    raise ValueError("uso: " + SYNTAX["DEL"])


def _target(p: Project, a: list[str], sel: int, n_args: int, cmd: str):
    """Ritorna (oggetto, argomenti rimanenti): prima di `n_args` numeri c'e' l'indice (o Pn)."""
    if len(a) == n_args:
        if not sel:
            raise ValueError("nessuna primitiva selezionata (SEL n)")
        return p.primitives[sel - 1], a
    _need(a, n_args + 1, cmd)
    if a[0].upper().startswith("P"):
        n = int(_fn(a[0][1:]))
        for x in p.ports:
            if x.number == n:
                return x, a[1:]
        raise ValueError(f"porta {n} inesistente")
    return p.primitives[_idx(p, a[0]) - 1], a[1:]


def c_muovi(p: Project, a: list[str], sel: int) -> str:
    obj, rest = _target(p, a, sel, 3, "MUOVI")
    d = [_fn(x) for x in rest[:3]]
    if isinstance(obj, Port):
        obj.start = [x + y for x, y in zip(obj.start, d)]
        obj.stop = [x + y for x, y in zip(obj.stop, d)]
        return f"PORTA {obj.number} SPOSTATA"
    translate(obj, d)
    return f"{obj.name or obj.kind} SPOSTATO"


def c_copia(p: Project, a: list[str], sel: int) -> str:
    obj, rest = _target(p, a, sel, 3, "COPIA")
    if isinstance(obj, Port):
        raise ValueError("si copiano solo le primitive")
    d = [_fn(x) for x in rest[:3]]
    new = copy.deepcopy(obj)
    new.name = (obj.name or obj.kind) + "_copia"
    translate(new, d)
    p.primitives.append(new)
    return f"COPIA = PRIMITIVA {len(p.primitives)}"


def c_bc(p: Project, a: list[str]) -> str:
    _need(a, 2, "BC")

    def norm(t: str) -> str:
        t = t.upper()
        t = "PML_8" if t == "PML" else t
        if not _is_bc(t):
            raise ValueError(f"condizione {t!r} non valida (PEC, PMC, MUR, PML_n con n>=4)")
        return t
    if a[0].upper() == "TUTTI":
        p.boundary.types = [norm(a[1])] * 6
    elif a[0].lower() in BC_NAMES:
        p.boundary.types[BC_NAMES.index(a[0].lower())] = norm(a[1])
    elif len(a) == 6:
        p.boundary.types = [norm(t) for t in a]
    else:
        raise ValueError("uso: " + SYNTAX["BC"])
    return "BC " + " ".join(p.boundary.types)


def c_pad(p: Project, a: list[str]) -> str:
    if len(a) != 6:
        raise ValueError("uso: " + SYNTAX["PAD"])
    p.boundary.padding = [None if t.upper() in ("A", "AUTO") else _fn(t) for t in a]
    return "PADDING " + " ".join("AUTO" if v is None else f"{v:g}" for v in p.boundary.padding)


def c_eccita(p: Project, a: list[str]) -> str:
    _need(a, 1, "ECCITA")
    if a[0].upper() == "AUTO":
        p.excitation.f0 = p.excitation.fc = None
        return "ECCITAZIONE AUTOMATICA (CENTRO BANDA)"
    _need(a, 2, "ECCITA")
    p.excitation.f0, p.excitation.fc = _fn(a[0]) * 1e9, _fn(a[1]) * 1e9
    return f"ECCITAZIONE GAUSSIANA F0 {a[0]} GHZ  FC {a[1]} GHZ"


def c_unita(p: Project, a: list[str]) -> str:
    _need(a, 1, "UNITA")
    u = _UNITS.get(a[0].upper())
    if u is None:
        raise ValueError("unita': mm, um, cm, m, in")
    p.unit = u
    return f"UNITA {a[0].upper()}  (COORDINATE NON RISCALATE)"


def c_nome(p: Project, a: list[str]) -> str:
    _need(a, 1, "NOME")
    p.name = "_".join(a)
    return f"NOME {p.name}"


def c_param(p: Project, a: list[str]) -> str:
    if not a:
        if not p.params:
            return "NESSUN PARAMETRO  (PARAM nome valore|=espressione)"
        vals = resolve_params(p.params)
        return "\n".join(f"  {k} = {p.params[k]}" + (f"   ({vals[k]:g})" if isinstance(p.params[k], str) else "")
                         for k in p.params)
    if a[0].upper() == "DEL":
        _need(a, 2, "PARAM")
        if a[1] not in p.params:
            raise ValueError(f"parametro {a[1]!r} inesistente")
        del p.params[a[1]]
        return f"PARAMETRO {a[1]} ELIMINATO"
    _need(a, 2, "PARAM")
    name = a[0]
    if not name.isidentifier() or name in CONSTANTS:
        raise ValueError(f"nome non valido o riservato: {name!r}")
    text = " ".join(a[1:])
    try:
        val: float | str = float(text.replace(",", "."))
    except ValueError:
        val = text.lstrip("=").strip()
        evaluate(val, resolve_params(p.params))
    p.params[name] = val
    shown = val if isinstance(val, float) else f"{val} = {evaluate(val, resolve_params(p.params)):g}"
    return f"PARAMETRO {name} = {shown}"


def c_farfield(p: Project, a: list[str]) -> str:
    _need(a, 1, "FARFIELD")
    ff = p.farfield
    if a[0].upper() == "OFF":
        ff.enabled = False
        return "CAMPO LONTANO DISATTIVATO"
    args = list(a)
    if any(t.upper() == "PASSO" for t in args):
        i = [t.upper() for t in args].index("PASSO")
        ff.theta_step = ff.phi_step = _fn(args[i + 1]) if i + 1 < len(args) else ff.theta_step
        args = args[:i]
    ff.freqs = [_fn(t) * 1e9 for t in args]
    ff.enabled = True
    return (f"CAMPO LONTANO A {', '.join(f'{f / 1e9:g}' for f in ff.freqs)} GHZ  "
            f"PASSO {ff.theta_step:g} GRADI (ECCITANDO LA PORTA 1)")


def c_monitor(p: Project, a: list[str]) -> str:
    from .model import Monitor
    if not a:
        if not p.monitors:
            return "NESSUN MONITOR"
        return "MONITOR: " + "; ".join(
            f"{m.name} {m.kind} {m.freq if isinstance(m.freq, str) else m.freq / 1e9:g}GHz "
            f"{m.axis}{'' if m.axis == 'vol' else '=' + str(m.pos)}" for m in p.monitors)
    if a[0].upper() == "DEL":
        _need(a, 2, "MONITOR")
        n = len(p.monitors)
        p.monitors = [m for m in p.monitors if m.name != a[1]]
        if len(p.monitors) == n:
            raise ValueError(f"monitor {a[1]!r} inesistente")
        return f"MONITOR {a[1]} ELIMINATO"
    _need(a, 4, "MONITOR")
    kind = a[1].upper()
    if kind not in ("E", "H"):
        raise ValueError("tipo: E o H")
    ax = a[3].lower()
    if ax not in ("x", "y", "z", "vol"):
        raise ValueError("asse: x, y, z o VOL")
    fv = _f(a[2])
    freq = fv * 1e9 if not isinstance(fv, str) else f"({fv})*GHz"
    pos = 0.0
    if ax != "vol":
        if len(a) < 5:
            raise ValueError("serve la posizione del piano (unita' di progetto)")
        pos = _f(a[4])
    mon = Monitor(a[0], kind, freq, ax, pos)
    p.monitors = [m for m in p.monitors if m.name != a[0]] + [mon]
    return f"MONITOR {a[0]}: {kind} A {a[2]} GHZ SU {ax.upper()}{'' if ax == 'vol' else '=' + str(pos)}"


def c_importa(p: Project, a: list[str]) -> str:
    from . import importers as im
    _need(a, 1, "IMPORTA")
    path, rest = a[0], list(a[1:])
    origin = False
    axis = "z"
    for i, t in enumerate(rest):
        if t.upper() == "ORIGINE":
            origin = True
            rest.pop(i)
            break
    up = [t.upper() for t in rest]
    if "PIANO" in up:
        i = up.index("PIANO")
        axis = _axis(rest[i + 1]) if i + 1 < len(rest) else "z"
        del rest[i:i + 2]
    mat = rest[0] if rest else next((m.name for m in p.materials if m.kind == "pec"), None)
    if mat is None:
        raise ValueError("nessun materiale PEC: indicare il materiale (MAT ...)")
    p.material(mat)                                   # KeyError se inesistente
    elev = _fn(rest[1]) if len(rest) > 1 else 0.0
    imp = im.import_file(path)
    if imp.geom.is_empty:
        raise ValueError("nessun contorno chiuso trovato nel file")
    import os
    n = im.to_primitives(imp, p, mat, elev, axis, os.path.splitext(os.path.basename(path))[0], origin)
    msg = f"IMPORTATE {n} PRIMITIVE DA {os.path.basename(path)} (MAT {mat}, QUOTA {elev:g})"
    if imp.warnings:
        msg += "  AVVISI: " + "; ".join(imp.warnings)
    return msg


COMMANDS = {"MAT": c_mat, "BOX": c_box, "CIL": c_cil, "SFERA": c_sfera, "RETT": c_rett,
            "POLI": c_poli, "PORTA": c_porta, "BC": c_bc, "PAD": c_pad, "ECCITA": c_eccita,
            "UNITA": c_unita, "NOME": c_nome, "FARFIELD": c_farfield, "MONITOR": c_monitor, "IMPORTA": c_importa, "PARAM": c_param}
SEL_COMMANDS = {"DEL": c_del, "MUOVI": c_muovi, "COPIA": c_copia}
EDIT_NAMES = set(COMMANDS) | set(SEL_COMMANDS)


def apply(p: Project, name: str, args: list[str], sel: int = 0) -> tuple[str, int]:
    """Esegue un comando di modifica. Ritorna (messaggio, nuova selezione)."""
    global _CTX
    _CTX = p
    name = name.upper()
    if name in COMMANDS:
        n_before = len(p.primitives)
        msg = COMMANDS[name](p, args)
        new_sel = len(p.primitives) if len(p.primitives) > n_before else sel
        return msg, new_sel
    if name in SEL_COMMANDS:
        n_before = len(p.primitives)
        msg = SEL_COMMANDS[name](p, args, sel)
        if name == "DEL" and len(p.primitives) < n_before:
            return msg, min(sel, len(p.primitives))
        if name == "COPIA":
            return msg, len(p.primitives)
        return msg, sel
    raise ValueError(f"comando di modifica sconosciuto: {name}")
