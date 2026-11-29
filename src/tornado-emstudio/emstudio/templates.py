"""Progetti di partenza: microstrip (linea, stub aperto) con sintesi di Hammerstad."""
from __future__ import annotations

import math

from .model import (Boundary, Excitation, Frequency, Material, Port, Primitive,
                    Project)

PEC = "PEC"
SUB = "substrato"


def msl_eeff(w: float, h: float, er: float) -> float:
    """Permittivita' efficace (Hammerstad-Jensen, trascurando lo spessore)."""
    return (er + 1) / 2 + (er - 1) / 2 / math.sqrt(1 + 12 * h / w)


def msl_z0(w: float, h: float, er: float) -> float:
    """Impedenza caratteristica (Hammerstad)."""
    ee = msl_eeff(w, h, er)
    u = w / h
    if u <= 1:
        return 60 / math.sqrt(ee) * math.log(8 / u + u / 4)
    return 120 * math.pi / (math.sqrt(ee) * (u + 1.393 + 0.667 * math.log(u + 1.444)))


def msl_synth(z0: float, h: float, er: float) -> float:
    """Larghezza della traccia per l'impedenza z0 (stessa unita' di h)."""
    a = z0 / 60 * math.sqrt((er + 1) / 2) + (er - 1) / (er + 1) * (0.23 + 0.11 / er)
    u = 8 * math.exp(a) / (math.exp(2 * a) - 2)
    if u > 2:
        b = 377 * math.pi / (2 * z0 * math.sqrt(er))
        u = 2 / math.pi * (b - 1 - math.log(2 * b - 1)
                           + (er - 1) / (2 * er) * (math.log(b - 1) + 0.39 - 0.61 / er))
    return u * h


def _rect(x0: float, x1: float, y0: float, y1: float) -> list[list[float]]:
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def _base(name: str, er: float, tan_d: float, h: float, f1: float, f2: float,
          npts: int) -> Project:
    p = Project(name=name, unit=1e-3)
    p.materials = [Material(PEC, "pec"),
                   Material(SUB, "dielectric", eps_r=er, tan_d=tan_d)]
    p.frequency = Frequency(f1, f2, npts)
    p.excitation = Excitation()
    # x: porte ai capi (la struttura arriva al bordo, dove sta la PML); y/z-alto: PML;
    # z-basso: piano di massa come PEC.
    p.boundary = Boundary(types=["PML_8", "PML_8", "PML_8", "PML_8", "PEC", "PML_8"],
                          padding=[0.0, 0.0, None, None, 0.0, None])
    return p


def _msl_ports(p: Project, w: float, h: float, x0: float, x1: float, plen: float) -> None:
    res = p.wavelength(p.frequency.stop) / p.mesh.cells_per_wavelength
    for n, (a, b, d) in enumerate([(x0, x0 + plen, "x"), (x1, x1 - plen, "x")], start=1):
        p.ports.append(Port(number=n, kind="msl", start=[a, -w / 2, 0.0], stop=[b, w / 2, h],
                            direction=d, exc_dir="z", material=PEC, impedance=50.0,
                            feed_shift=10 * res if n == 1 else 0.0, meas_shift=plen / 3,
                            label=f"P{n}"))


def microstrip_line(length: float = 30.0, z0: float = 50.0, er: float = 4.3, h: float = 1.55,
                    tan_d: float = 0.02, f1: float = 0.1e9, f2: float = 3e9,
                    npts: int = 301) -> Project:
    """Linea microstrip adattata (lunghezza e h in mm), 2 porte MSL."""
    w = round(msl_synth(z0, h, er), 4)
    ws = w + 12 * h
    p = _base("linea_microstrip", er, tan_d, h, f1, f2, npts)
    p.primitives = [
        Primitive("box", SUB, "substrato", p1=[0, -ws / 2, 0], p2=[length, ws / 2, h]),
        Primitive("polygon", PEC, "massa", points=_rect(0, length, -ws / 2, ws / 2),
                  axis="z", elevation=0.0),
        Primitive("polygon", PEC, "traccia", points=_rect(0, length, -w / 2, w / 2),
                  axis="z", elevation=h),
    ]
    _msl_ports(p, w, h, 0.0, length, plen=length / 4)
    p.notes = f"Linea {z0:g} ohm su er={er}, h={h} mm: w={w} mm."
    return p


def microstrip_stub(length: float = 40.0, stub_len: float = 12.0, z0: float = 50.0,
                    er: float = 4.3, h: float = 1.55, tan_d: float = 0.02,
                    f1: float = 0.5e9, f2: float = 4e9, npts: int = 301) -> Project:
    """Linea con stub aperto in derivazione a meta' (notch quando lo stub e' ~lambda/4)."""
    w = round(msl_synth(z0, h, er), 4)
    xs = length / 2
    ymin = -(w / 2 + 6 * h)
    ymax = w / 2 + stub_len + 6 * h
    p = _base("stub_aperto", er, tan_d, h, f1, f2, npts)
    t = [[0, -w / 2], [length, -w / 2], [length, w / 2],
         [xs + w / 2, w / 2], [xs + w / 2, w / 2 + stub_len],
         [xs - w / 2, w / 2 + stub_len], [xs - w / 2, w / 2], [0, w / 2]]
    p.primitives = [
        Primitive("box", SUB, "substrato", p1=[0, ymin, 0], p2=[length, ymax, h]),
        Primitive("polygon", PEC, "massa", points=_rect(0, length, ymin, ymax),
                  axis="z", elevation=0.0),
        Primitive("polygon", PEC, "traccia + stub", points=t, axis="z", elevation=h),
    ]
    _msl_ports(p, w, h, 0.0, length, plen=length / 5)
    p.notes = f"Stub aperto di {stub_len} mm su linea {z0:g} ohm."
    return p


def patch_design(f0: float, er: float, h: float) -> tuple[float, float, float]:
    """Patch rettangolare (modello a cavita', Balanis): ritorna (W, L, eeff), in mm per h in mm."""
    c = 299792458.0
    w = c / (2 * f0) * math.sqrt(2 / (er + 1)) * 1e3
    ee = (er + 1) / 2 + (er - 1) / 2 / math.sqrt(1 + 12 * h / w)
    dl = 0.412 * h * (ee + 0.3) * (w / h + 0.264) / ((ee - 0.258) * (w / h + 0.8))
    L = c / (2 * f0 * math.sqrt(ee)) * 1e3 - 2 * dl
    return w, L, ee


def patch_antenna(f0: float = 2.45e9, er: float = 4.3, h: float = 1.55, tan_d: float = 0.02,
                  z0: float = 50.0, npts: int = 201) -> Project:
    """Patch con alimentazione microstrip ad inserto e diagramma di irradiazione a f0.

    Le formule danno una geometria di partenza: la risonanza reale va rifinita con la
    simulazione (di solito L va ritoccata di qualche percento).
    """
    W, L, _ee = patch_design(f0, er, h)
    w50 = round(msl_synth(z0, h, er), 4)
    rin = 90 * er ** 2 / (er - 1) * (L / W) ** 2            # resistenza al bordo radiante
    y0 = round(L / math.pi * math.acos(math.sqrt(min(z0 / rin, 1.0))), 3)   # profondita' inserto
    gap = round(max(0.5, w50 / 4), 3)
    lam0 = 299792458.0 / f0 * 1e3
    lf = round(max(lam0 / 8, 6 * h), 2)                      # linea di alimentazione
    m = round(max(lam0 / 8, 6 * h), 2)                       # bordo di substrato attorno al patch
    x0, x1 = -L / 2 - lf, L / 2 + m
    ymax = W / 2 + m
    p = _base("patch", er, tan_d, h, 0.8 * f0, 1.2 * f0, npts)
    p.boundary = Boundary(types=["PML_8"] * 6, padding=[0.0, None, None, None, None, None])
    c = w50 / 2 + gap
    patch = [[-L / 2, -W / 2], [L / 2, -W / 2], [L / 2, W / 2], [-L / 2, W / 2],
             [-L / 2, c], [-L / 2 + y0, c], [-L / 2 + y0, -c], [-L / 2, -c]]
    p.primitives = [
        Primitive("box", SUB, "substrato", p1=[x0, -ymax, 0], p2=[x1, ymax, h]),
        Primitive("polygon", PEC, "massa", points=_rect(x0, x1, -ymax, ymax), axis="z", elevation=0.0),
        Primitive("polygon", PEC, "patch", points=patch, axis="z", elevation=h),
        Primitive("polygon", PEC, "alimentazione", points=_rect(x0, -L / 2 + y0 + 0.2, -w50 / 2, w50 / 2),
                  axis="z", elevation=h),
    ]
    plen = lf * 0.8
    res = p.wavelength(p.frequency.stop) / p.mesh.cells_per_wavelength
    p.ports = [Port(number=1, kind="msl", start=[x0, -w50 / 2, 0.0], stop=[x0 + plen, w50 / 2, h],
                    direction="x", exc_dir="z", material=PEC, feed_shift=10 * res,
                    meas_shift=plen / 3, label="P1")]
    p.farfield.enabled, p.farfield.freqs = True, [f0]
    p.notes = (f"Patch {W:.2f} x {L:.2f} mm su er={er}, h={h} mm, inserto {y0} mm, "
               f"linea {w50} mm. Dimensioni di partenza.")
    return p


def coupled_line_filter(f0: float = 2.4e9, n_res: int = 3, er: float = 4.3, h: float = 1.55,
                        tan_d: float = 0.02, z0: float = 50.0, gap_end: float = 0.3,
                        gap_mid: float = 0.8, npts: int = 301) -> Project:
    """Filtro passa-banda a linee accoppiate: n_res risonatori da lambda/2 sfalsati di lambda/4.

    NON e' una sintesi: linee di larghezza z0, fessure `gap_end` tra le linee di accesso e i
    risonatori e `gap_mid` tra i risonatori (fessura maggiore = banda piu' stretta). E' una
    geometria di partenza da rifinire con la simulazione.
    """
    w = round(msl_synth(z0, h, er), 4)
    lq = 299792458.0 / f0 / math.sqrt(msl_eeff(w, h, er)) / 4 * 1e3     # lambda_g/4 in mm
    lf = round(max(lq / 2, 6 * h), 2)                                     # linee di accesso
    gaps = [gap_end if i in (0, n_res) else gap_mid for i in range(n_res + 1)]
    ys = [0.0]
    for g in gaps:
        ys.append(ys[-1] + w + g)
    yc = (ys[0] + ys[-1]) / 2
    x1 = lf                                                                # inizio del 1o risonatore
    total_x = x1 + (n_res + 1) * lq + lf
    # elementi: ingresso, n risonatori, uscita -> (x0, x1, y)
    els = [(0.0, x1 + lq, ys[0])]
    els += [(x1 + k * lq, x1 + (k + 2) * lq, ys[k + 1]) for k in range(n_res)]
    els += [(x1 + n_res * lq, total_x, ys[-1])]
    p = _base("filtro_linee_accoppiate", er, tan_d, h, 0.6 * f0, 1.4 * f0, npts)
    ymin, ymax = ys[0] - yc - 6 * h - w / 2, ys[-1] - yc + 6 * h + w / 2
    p.primitives = [
        Primitive("box", SUB, "substrato", p1=[0, ymin, 0], p2=[total_x, ymax, h]),
        Primitive("polygon", PEC, "massa", points=_rect(0, total_x, ymin, ymax), axis="z", elevation=0.0),
    ]
    names = ["ingresso"] + [f"risonatore {k + 1}" for k in range(n_res)] + ["uscita"]
    for nm, (xa, xb, y) in zip(names, els):
        p.primitives.append(Primitive("polygon", PEC, nm, axis="z", elevation=h,
                                      points=_rect(xa, xb, y - yc - w / 2, y - yc + w / 2)))
    plen = lf * 0.8
    res = p.wavelength(p.frequency.stop) / p.mesh.cells_per_wavelength
    for n, (xa, xb, y) in enumerate([(0.0, plen, ys[0]), (total_x, total_x - plen, ys[-1])], 1):
        p.ports.append(Port(number=n, kind="msl", start=[xa, y - yc - w / 2, 0.0],
                            stop=[xb, y - yc + w / 2, h], direction="x", exc_dir="z", material=PEC,
                            feed_shift=10 * res if n == 1 else 0.0, meas_shift=plen / 3, label=f"P{n}"))
    p.boundary = Boundary(types=["PML_8", "PML_8", "PML_8", "PML_8", "PEC", "PML_8"],
                          padding=[0.0, 0.0, None, None, 0.0, None])
    p.notes = (f"Filtro a {n_res} risonatori accoppiati, lambda/4 = {lq:.2f} mm, linea {w} mm, "
               f"fessure {gap_end}/{gap_mid} mm. Geometria di partenza, non sintesi.")
    return p


# ---------------------------------------------------------------- guida d'onda e cavita'
C0 = 299792458.0
# designazione -> (a, b) in mm (WR, interno)
WR = {"WR90": (22.86, 10.16), "WR75": (19.05, 9.525), "WR62": (15.8, 7.9), "WR51": (12.95, 6.48),
      "WR42": (10.67, 4.32), "WR34": (8.64, 4.32), "WR28": (7.112, 3.556), "WR137": (34.85, 15.8),
      "WR112": (28.5, 12.62), "WR284": (72.14, 34.04), "WR187": (47.55, 22.15)}


def wg_cutoff(a: float, b: float, m: int = 1, n: int = 0) -> float:
    """Frequenza di taglio (Hz) del modo TE/TM mn di una guida rettangolare a x b (stessa unita')."""
    return C0 / 2 * math.sqrt((m / a) ** 2 + (n / b) ** 2) * 1e3


def wg_modes(a: float, b: float, count: int = 6) -> list[tuple[str, float]]:
    """Primi modi della guida (TE_mn, TM_mn) ordinati per frequenza di taglio, in Hz."""
    modes = []
    for m in range(0, 6):
        for n in range(0, 6):
            if m == n == 0:
                continue
            modes.append((f"TE{m}{n}", wg_cutoff(a, b, m, n)))
            if m >= 1 and n >= 1:
                modes.append((f"TM{m}{n}", wg_cutoff(a, b, m, n)))
    return sorted(modes, key=lambda t: t[1])[:count]


def cavity_modes(a: float, b: float, d: float, count: int = 8) -> list[tuple[str, float]]:
    """Risonanze analitiche della cavita' rettangolare a x b x d (PEC, vuota), in Hz.

    Etichette (m, n, p) con gli indici lungo x, y, z. Sono ammessi solo i modi con almeno due
    indici non nulli."""
    out = []
    for m in range(0, 6):
        for n in range(0, 6):
            for q in range(0, 6):
                if sum(1 for i in (m, n, q) if i) < 2:
                    continue
                out.append((f"{m}{n}{q}", C0 / 2 * math.sqrt((m / a) ** 2 + (n / b) ** 2 + (q / d) ** 2) * 1e3))
    return sorted(out, key=lambda t: t[1])[:count]


def _air(p: Project) -> None:
    p.materials.append(Material("aria", "dielectric", eps_r=1.0))


def waveguide_section(wr: str = "WR90", length: float = 40.0, iris: float = 0.0, npts: int = 201,
                      a: float | None = None, b: float | None = None) -> Project:
    """Tratto di guida rettangolare con due porte rect_wg (TE10); opzionale iride induttiva.

    `iris` = apertura (mm) di un'iride a meta' lunghezza (0 = nessuna). Banda da 1.25 a 1.8 volte
    la frequenza di taglio del TE10. Pareti PEC sui quattro lati, MUR dietro le porte."""
    if a is None or b is None:
        key = wr.upper()
        if key not in WR:
            raise ValueError("guida sconosciuta: " + ", ".join(sorted(WR)))
        a, b = WR[key]
    fc = wg_cutoff(a, b)
    p = Project(name=f"guida_{wr.lower()}", unit=1e-3)
    p.materials = [Material(PEC, "pec")]
    _air(p)
    p.frequency = Frequency(1.25 * fc, 1.8 * fc, npts)
    p.excitation = Excitation()
    p.primitives = [Primitive("box", "aria", "guida", p1=[0, 0, 0], p2=[a, b, length])]
    if iris > 0:
        if iris >= a:
            raise ValueError("apertura dell'iride maggiore della larghezza della guida")
        t = 1.0
        z0 = length / 2 - t / 2
        w = (a - iris) / 2
        p.primitives += [Primitive("box", PEC, "iride sx", p1=[0, 0, z0], p2=[w, b, z0 + t]),
                         Primitive("box", PEC, "iride dx", p1=[a - w, 0, z0], p2=[a, b, z0 + t])]
    plen = min(length / 4, 6.0)
    p.ports = [Port(1, "rect_wg", [0, 0, 0], [a, b, plen], direction="z", wg_a=a, wg_b=b, mode="TE10", label="P1"),
               Port(2, "rect_wg", [0, 0, length], [a, b, length - plen], direction="z", wg_a=a, wg_b=b,
                    mode="TE10", label="P2")]
    p.boundary = Boundary(types=["PEC", "PEC", "PEC", "PEC", "MUR", "MUR"], padding=[0.0] * 6)
    modes = ", ".join(f"{n} {f / 1e9:.3f}" for n, f in wg_modes(a, b, 4))
    p.notes = f"{wr.upper()} {a} x {b} mm, taglio TE10 {fc / 1e9:.3f} GHz. Modi (GHz): {modes}."
    return p


def cavity_box(a: float = 30.0, b: float = 20.0, d: float = 25.0, probe: float = 6.0,
               f1: float | None = None, f2: float | None = None, npts: int = 801) -> Project:
    """Cavita' rettangolare PEC eccitata da una sonda (monopolo) decentrata; le risonanze sono
    i minimi di S11. Le frequenze analitiche stanno nelle note."""
    modes = cavity_modes(a, b, d, 6)
    f_lo = f1 or 0.9 * modes[0][1]
    f_hi = f2 or 1.15 * modes[4][1]
    p = Project(name="cavita", unit=1e-3)
    p.materials = [Material(PEC, "pec")]
    _air(p)
    p.frequency = Frequency(f_lo, f_hi, npts)
    p.excitation = Excitation()
    gap = 1.0
    x0, y0 = a * 0.3, b * 0.35
    s = 1.0
    p.primitives = [
        Primitive("box", "aria", "cavita", p1=[0, 0, 0], p2=[a, b, d]),
        Primitive("box", PEC, "sonda", p1=[x0, y0, gap], p2=[x0 + s, y0 + s, gap + probe]),
    ]
    p.ports = [Port(1, "lumped", [x0, y0, 0], [x0 + s, y0 + s, gap], direction="z", impedance=50.0, label="P1")]
    p.boundary = Boundary(types=["PEC"] * 6, padding=[0.0] * 6)
    p.sim.end_criteria = 1e-6
    p.notes = ("Cavita' PEC %g x %g x %g mm. Risonanze analitiche (GHz): " % (a, b, d)
               + ", ".join(f"{m} {f / 1e9:.3f}" for m, f in modes) + ". La sonda sposta le frequenze di poco.")
    return p
