"""Finto CSXCAD/openEMS: registra le chiamate e simula CalcPort (per provare lo script)."""
import sys
import types

import numpy as np

CALLS = []


class _Prop:
    def __init__(self, name):
        self.name = name

    def __getattr__(self, n):
        def f(*a, **k):
            CALLS.append((self.name, n, a, k))
        return f


class _Grid:
    def SetDeltaUnit(self, u):
        CALLS.append(("grid", "unit", u))

    def AddLine(self, ax, lines):
        CALLS.append(("grid", "line", ax, len(lines)))


class CSX_:
    def GetGrid(self):
        return _Grid()

    def AddMetal(self, n):
        return _Prop(n)

    def AddMaterial(self, n):
        return _Prop(n)

    def AddDump(self, n, **k):
        CALLS.append(("dump", n, k))
        return _Prop(n)

    def Write2XML(self, path):
        open(path, "w").write("<xml/>")


class _Port:
    def __init__(self, nr, excite):
        self.nr, self.excite = nr, excite

    def CalcPort(self, path, f, **k):
        self.uf_inc = np.ones(len(f), complex)
        self.uf_ref = (0.1 * (self.nr + 1)) * np.ones(len(f), complex)
        self.if_inc = np.ones(len(f), complex) / 50.0
        self.if_ref = -0.1 * (self.nr + 1) * np.ones(len(f), complex) / 50.0
        self.Z_ref = 50.0


class _NF2FFRes:
    def __init__(self, f, theta, phi):
        t = np.radians(theta)[:, None] * np.ones((1, len(phi)))
        self.E_norm = [np.cos(t / 2) ** 2 * (1 + 0.1 * i) for i in range(len(f))]
        self.Dmax = [6.0] * len(f)
        self.Prad = [0.5 * 0.5 / 50.0] * len(f)


class _NF2FF:
    def __init__(self, kw):
        CALLS.append(("nf2ff", "create", kw))

    def CalcNF2FF(self, path, f, theta, phi, **k):
        CALLS.append(("nf2ff", "calc", len(f), len(theta), len(phi)))
        return _NF2FFRes(f, theta, phi)


class FDTD_:
    def __init__(self, **k):
        CALLS.append(("fdtd", "init", k))

    def CreateNF2FFBox(self, **kw):
        return _NF2FF(kw)

    def __getattr__(self, n):
        if n.startswith("Add") and n.endswith("Port"):
            def mk(nr, *a, **k):
                CALLS.append(("port", n, nr, k.get("excite")))
                return _Port(nr, k.get("excite"))
            return mk

        def f(*a, **k):
            CALLS.append(("fdtd", n, a, k))
        return f


def install():
    CALLS.clear()
    c = types.ModuleType("CSXCAD")
    c.ContinuousStructure = CSX_
    o = types.ModuleType("openEMS")
    o.openEMS = FDTD_
    sys.modules["CSXCAD"], sys.modules["openEMS"] = c, o
