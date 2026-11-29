"""Lettura dei dump di campo (HDF5 di openEMS) e riduzione a mappe 2D.

Il formato dei dump non e' stato verificato su una installazione reale: il lettore e' tollerante
sull'ordine delle dimensioni (cerca l'asse di dimensione 3 e abbina gli altri alle griglie x,y,z).
"""
from __future__ import annotations

import glob
import os
import re
from dataclasses import dataclass

import numpy as np


@dataclass
class Dump:
    name: str
    kind: str                  # E | H
    x: np.ndarray
    y: np.ndarray
    z: np.ndarray
    F: np.ndarray              # complesso, forma (nx, ny, nz, 3)
    freq: float = 0.0

    @property
    def axes(self) -> list[np.ndarray]:
        return [self.x, self.y, self.z]

    def plane_axis(self) -> int | None:
        """Indice dell'asse con un solo punto (piano), None se e' un volume."""
        n = [len(a) for a in self.axes]
        return n.index(1) if 1 in n else None


def _to_xyz3(a: np.ndarray, nx: int, ny: int, nz: int) -> np.ndarray:
    """Porta `a` alla forma (nx, ny, nz, 3) provando i layout plausibili."""
    for layout in ("xyzc", "czyx", "cxyz", "zyxc"):
        shape = {"x": nx, "y": ny, "z": nz, "c": 3}
        if a.ndim == 4 and tuple(shape[c] for c in layout) == a.shape:
            order = [layout.index(c) for c in "xyzc"]
            return np.transpose(a, order)
    if a.ndim == 4 and 3 in a.shape:
        c = a.shape.index(3)
        rest = [i for i in range(4) if i != c]
        want = [nx, ny, nz]
        import itertools
        for perm in itertools.permutations(range(3)):
            if all(a.shape[rest[perm[k]]] == want[k] for k in range(3)):
                return np.transpose(a, [rest[perm[0]], rest[perm[1]], rest[perm[2]], c])
    raise ValueError(f"layout del dump non riconosciuto: forma {a.shape} per griglia {(nx, ny, nz)}")


def read_dump(path: str, name: str = "", kind: str = "E", freq: float = 0.0) -> Dump:
    import h5py
    with h5py.File(path, "r") as h:
        mesh = h["Mesh"] if "Mesh" in h else h["mesh"]
        x, y, z = (np.asarray(mesh[k], float).reshape(-1) for k in "xyz")
        fd = h["FieldData"]["FD"]
        keys = sorted(fd.keys())
        re_k = [k for k in keys if k.endswith("real")]
        im_k = [k for k in keys if k.endswith("imag")]
        if not re_k or not im_k:
            raise ValueError("il dump non contiene dati in frequenza (FD)")
        a = np.asarray(fd[re_k[0]], float) + 1j * np.asarray(fd[im_k[0]], float)
    F = _to_xyz3(a, len(x), len(y), len(z))
    return Dump(name or os.path.basename(path), kind, x, y, z, F, freq)


_RX = re.compile(r"^mon(\d+)_([EH])\.h5$")


def find_dumps(sim_path: str) -> dict[int, str]:
    """Numero monitor (1-based) -> file .h5, cercando nella cartella dell'eccitazione 1."""
    out: dict[int, str] = {}
    for p in glob.glob(os.path.join(sim_path, "exc1", "mon*_*.h5")):
        m = _RX.match(os.path.basename(p))
        if m:
            out[int(m.group(1))] = p
    return out


def magnitude(F: np.ndarray) -> np.ndarray:
    return np.sqrt(np.sum(np.abs(F) ** 2, axis=-1))


def slice2d(d: Dump, axis: int | None = None, index: int | None = None):
    """(u, v, F2) con u,v gli assi ordinati rimasti e F2 di forma (nu, nv, 3).

    Per un piano `axis` e' ricavato dal dump; per un volume vanno dati asse e indice."""
    ax = d.plane_axis() if axis is None else axis
    if ax is None:
        raise ValueError("volume: indicare asse e posizione del taglio")
    if index is None:
        index = 0
    index = int(max(0, min(index, len(d.axes[ax]) - 1)))
    F = np.take(d.F, index, axis=ax)
    rest = [i for i in range(3) if i != ax]
    return d.axes[rest[0]], d.axes[rest[1]], F, ax, rest


def scalar(F2: np.ndarray, phase: float, comp: int = -1) -> np.ndarray:
    """Campo istantaneo con segno: Re(F e^{j phase}) sulla componente indicata
    (-1 = la componente piu' intensa)."""
    if comp < 0:
        comp = int(np.argmax(np.sum(np.abs(F2) ** 2, axis=(0, 1))))
    return np.real(F2[..., comp] * np.exp(1j * phase))
