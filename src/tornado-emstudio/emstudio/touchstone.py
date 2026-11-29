"""Lettura/scrittura Touchstone (.s1p .. .sNp) per parametri S di N porte."""
from __future__ import annotations

import re

import numpy as np

_UNITS = {"HZ": 1.0, "KHZ": 1e3, "MHZ": 1e6, "GHZ": 1e9}


def _port_count(path: str) -> int:
    m = re.search(r"\.s(\d+)p$", path, re.IGNORECASE)
    if not m:
        raise ValueError("estensione Touchstone attesa: .sNp")
    return int(m.group(1))


def _encode(v: complex, fmt: str) -> tuple[float, float]:
    if fmt == "RI":
        return v.real, v.imag
    mag = abs(v)
    if fmt == "MA":
        return mag, float(np.degrees(np.angle(v)))
    return 20.0 * float(np.log10(max(mag, 1e-30))), float(np.degrees(np.angle(v)))  # DB


def _decode(a: float, b: float, fmt: str) -> complex:
    if fmt == "RI":
        return complex(a, b)
    ang = np.radians(b)
    mag = a if fmt == "MA" else 10.0 ** (a / 20.0)
    return complex(mag * np.cos(ang), mag * np.sin(ang))


def write_touchstone(path: str, f: np.ndarray, S: np.ndarray, z0: float = 50.0,
                     fmt: str = "RI", unit: str = "GHz", comment: str = "") -> None:
    """S ha forma (nf, N, N). Nei 2 porte l'ordine e' S11 S21 S12 S22 (standard)."""
    f = np.asarray(f, float)
    S = np.asarray(S, complex)
    n = S.shape[1]
    if S.shape != (len(f), n, n) or _port_count(path) != n:
        raise ValueError("dimensioni di S incoerenti con l'estensione del file")
    fmt = fmt.upper()
    uf = _UNITS[unit.upper()]
    with open(path, "w", encoding="ascii", errors="replace", newline="\n") as fh:
        for line in comment.splitlines():
            fh.write(f"! {line}\n")
        fh.write(f"# {unit.upper() if unit.upper() != 'GHZ' else 'GHz'} S {fmt} R {z0:g}\n")
        for k in range(len(f)):
            rows = []
            for i in range(n):
                pairs = []
                for j in range(n):
                    v = S[k, j, i] if n == 2 else S[k, i, j]
                    a, b = _encode(v, fmt)
                    pairs.append(f"{a:.9e} {b:.9e}")
                rows.append(pairs)
            if n <= 2:
                flat = [x for r in rows for x in r]
                fh.write(f"{f[k] / uf:.9e} " + " ".join(flat) + "\n")
            else:
                for i, pairs in enumerate(rows):
                    head = f"{f[k] / uf:.9e} " if i == 0 else "    "
                    chunks = [pairs[c:c + 4] for c in range(0, n, 4)]
                    fh.write(head + " ".join(chunks[0]) + "\n")
                    for ch in chunks[1:]:
                        fh.write("    " + " ".join(ch) + "\n")


def read_touchstone(path: str) -> tuple[np.ndarray, np.ndarray, float]:
    """Ritorna (f in Hz, S (nf, N, N), z0). Gestisce i formati RI/MA/DB."""
    n = _port_count(path)
    unit, fmt, z0 = 1e9, "MA", 50.0
    nums: list[float] = []
    with open(path, encoding="ascii", errors="replace") as fh:
        for raw in fh:
            line = raw.split("!")[0].strip()
            if not line:
                continue
            if line.startswith("#"):
                t = line[1:].upper().split()
                unit = next((_UNITS[x] for x in t if x in _UNITS), 1e9)
                fmt = next((x for x in t if x in ("RI", "MA", "DB")), "MA")
                if "R" in t and t.index("R") + 1 < len(t):
                    z0 = float(t[t.index("R") + 1])
                continue
            nums.extend(float(x) for x in line.split())
    per = 1 + 2 * n * n
    if len(nums) % per:
        raise ValueError("file Touchstone malformato (numero di valori incoerente)")
    data = np.array(nums).reshape(-1, per)
    f = data[:, 0] * unit
    S = np.zeros((len(f), n, n), complex)
    for k in range(len(f)):
        vals = [_decode(data[k, 1 + 2 * m], data[k, 2 + 2 * m], fmt) for m in range(n * n)]
        for m, v in enumerate(vals):
            i, j = divmod(m, n)
            if n == 2:
                S[k, j, i] = v
            else:
                S[k, i, j] = v
    return f, S, z0
