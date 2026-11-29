import math
from dataclasses import replace

import numpy as np
import pytest

from emstudio import sweep as sw
from emstudio.filtri import geometria as gm
from emstudio.filtri.circuito import Combline, riduci_porte, tap_da_qex, ym_da_k
from emstudio.filtri.comandi import Stato, esegui

F0 = 4.499e9
YT = 1 / 77
CAV = "4.4 4.6 RL 20 REJ 50 4.3 4.7 QU 1500 IL 2.0".split()


@pytest.fixture(scope="module")
def stato():
    st = Stato()
    r = esegui(st, ["SINTESI"] + CAV)
    assert r.dati["n"] == 7 and r.dati["ok"]
    esegui(st, ["GEO"])
    return st


def test_sintesi_e_geo(stato):
    assert stato.pv.progetto.n == 7
    g = stato.geo
    assert g.n == 7 and len(g.iris) == 6 and g.W / g.d == pytest.approx(3.6)
    r = esegui(stato, ["STATO"])
    assert any("N=7" in x for x in r.righe) and any("GEOMETRIA" in x for x in r.righe)


def test_modelli_e_set(stato):
    for k in ("K", "QEX", "FILTRO", "FILTROT"):
        r = esegui(stato, ["MODELLO", k])
        assert r.progetto is not None and r.progetto.validate() == []
    assert esegui(stato, ["MODELLO", "FILTROT"]).dati["eccitare"] == [1, 3, 4, 5, 6]
    esegui(stato, ["SET", "IRIS", "2", "7.5"])
    assert stato.geo.iris[1] == 7.5
    esegui(stato, ["SET", "gap", "2.2"])
    assert stato.geo.gap == 2.2
    for brutti in (["SET", "IRIS", "9", "1"], ["SET", "boh", "1"], ["MODELLO", "X"], ["BOH"], ["CURVA", "K"],
                   ["IRIS"], ["PRESA"], ["TUNE"]):
        with pytest.raises(ValueError):
            esegui(stato, brutti)
    with pytest.raises(ValueError):
        esegui(Stato(), ["GEO"])
    with pytest.raises(ValueError):
        esegui(Stato(), ["SINTESI", "4.4"])
    with pytest.raises(ValueError):
        esegui(Stato(), ["SINTESI", "4.4", "4.6", "XX", "1"])
    assert esegui(Stato(), []).righe[0].startswith("COMB")


def test_metriche_nuove_registrate():
    assert sw.METRICS["COMBK"][1] == (1, 1) and sw.METRIC_EXCITE["COMBQEX"] == [1, 2]
    assert sw.Goal("COMBK", [4.499]).unit == ""


class _ValutatoreCircuito:
    """Sostituisce openEMS: iris -> K del circuito; tap_h -> Qex. Restituisce S come il solutore
    (colonne non eccitate = NaN)."""

    def __init__(self, modo):
        self.modo = modo
        self.excite = [1]

    def __call__(self, params):
        cl = YT / math.tan(math.radians(50)) / (2 * math.pi * F0)
        if self.modo == "K":
            w = params["iris"]
            k = 0.002 * w ** 1.2                                   # K cresce con l'iris
            ym = ym_da_k(k, YT, 50, F0)
            c = Combline(F0, 50, [YT - ym] * 2, [ym], [cl * 1.01] * 2, 1.0, 1.0, None)
            f = np.linspace(F0 * 0.9, F0 * 1.1, 1501)
            sn = c.sparam_nporte(f)
            s2 = riduci_porte(sn, [2, 3], {0: np.ones(len(f), complex), 1: np.ones(len(f), complex)})
            S = np.full((len(f), 2, 2), np.nan + 0j)
            S[:, :, 0] = s2[:, :, 0]
            return f, S, "fake"
        h = params["tap_h"]
        q = 1500.0 / h ** 2
        tap = tap_da_qex(q, YT, 50, F0)
        c = Combline(F0, 50, [YT], [], [cl * 0.99], tap, tap, None)
        f = np.linspace(F0 * 0.9, F0 * 1.1, 1501)
        sn = c.sparam_nporte(f)
        s3 = riduci_porte(sn, [0, 2], {1: np.ones(len(f), complex)})
        return f, s3, "fake"


def test_flusso_curve_iris_e_presa(stato):
    # K: sweep dell'iris con la metrica COMBK -> CURVA K -> IRIS
    goal = sw.Goal("COMBK", [4.499], "TARGET", 0.02)
    res = sw.run_sweep(_ValutatoreCircuito("K"), {"iris": [6.0, 9.0, 12.0, 15.0, 18.0]}, goal)
    assert all(not p.error for p in res.points)
    for p in res.points:
        assert p.value == pytest.approx(0.002 * p.params["iris"] ** 1.2, rel=0.03)
    r = esegui(stato, ["CURVA", "K"], studio=res)
    assert r.dati["curva"].residuo_max() < 0.1
    r = esegui(stato, ["IRIS"])
    for k, w in zip(stato.pv.progetto.k, r.dati["iris"]):
        assert 0.002 * w ** 1.2 == pytest.approx(k, rel=0.04)
    # Qex: sweep dell'altezza della presa con COMBQEX
    ev = _ValutatoreCircuito("Q")
    ev.excite = sw.METRIC_EXCITE["COMBQEX"]
    goal = sw.Goal("COMBQEX", [4.499], "TARGET", 22.7)
    res = sw.run_sweep(ev, {"tap_h": [6.0, 7.0, 8.0, 9.0, 10.0]}, goal)
    for p in res.points:
        assert not p.error and p.value == pytest.approx(1500.0 / p.params["tap_h"] ** 2, rel=0.03)
    esegui(stato, ["CURVA", "QEX"], studio=res)
    r = esegui(stato, ["PRESA"])
    assert 1500.0 / r.dati["tap_h"] ** 2 == pytest.approx(stato.pv.progetto.qex, rel=0.04)
    # uno studio con la metrica sbagliata e' rifiutato
    with pytest.raises(ValueError):
        esegui(stato, ["CURVA", "QEX"], studio=sw.run_sweep(_ValutatoreCircuito("K"), {"iris": [6.0, 9.0, 12.0]},
                                                           sw.Goal("COMBK", [4.499])))


def test_tune_dai_risultati_di_un_run(stato):
    pv, g = stato.pv, stato.geo
    c = replace(pv.circuito, qu=None)
    f = np.linspace(4.3e9, 4.7e9, 401)
    rng = np.random.default_rng(3)
    cl0 = np.array(c.cl)
    meta = rng.uniform(-0.02, 0.02, (c.n + 1) // 2)
    err = cl0 * (1 + np.concatenate([meta, meta[:c.n // 2][::-1]]))      # disaccordo simmetrico (struttura simmetrica)
    S = replace(c, cl=list(err)).sparam_nporte(f)
    ecc = [p - 1 for p in gm.porte_da_eccitare(g.n)]
    parz = np.full_like(S, np.nan)
    parz[:, :, ecc] = S[:, :, ecc]                      # come un run con solo le porte della meta' sinistra
    r = esegui(stato, ["TUNE"], risultati=(f, parz, None))
    assert r.dati["rl_db"] >= 20.0
    assert np.allclose(r.dati["capacita"], cl0 - err, atol=3e-15)
    assert len(r.dati["gap"]) == 7 and all(x > 0 for x in r.dati["gap"])
    with pytest.raises(ValueError):
        esegui(stato, ["TUNE"], risultati=(f, S[:, :4, :4], None))


def test_accorda_dal_run_del_modello_k(stato):
    """Risonatori troppo bassi in frequenza (troppa capacita'): ACCORDA deve allargare il gap."""
    from emstudio.filtri.circuito import Combline, riduci_porte, ym_da_k
    esegui(stato, ["SET", "gap", "0.05"])
    g = stato.geo
    gap0 = g.gap
    cl0 = YT / math.tan(math.radians(50)) / (2 * math.pi * F0)
    ym = ym_da_k(0.03, YT, 50, F0)
    c = Combline(F0, 50, [YT - ym] * 2, [ym], [cl0 * 1.3] * 2, 1.0, 1.0, None)
    f = np.linspace(F0 * 0.8, F0 * 1.2, 1201)
    sn = c.sparam_nporte(f)
    s2 = riduci_porte(sn, [2, 3], {0: np.ones(len(f), complex), 1: np.ones(len(f), complex)})
    S = np.full((len(f), 2, 2), np.nan + 0j)
    S[:, :, 0] = s2[:, :, 0]
    r = esegui(stato, ["ACCORDA"], risultati=(f, S, None))
    assert r.dati["c_accordo"] == pytest.approx(-0.3 * cl0, rel=0.08)
    assert r.dati["gap"] > gap0 and stato.geo.gap == r.dati["gap"]
    assert r.dati["k"] == pytest.approx(0.03, rel=0.1) and any("ATTENZIONE" not in x for x in r.righe)
    with pytest.raises(ValueError):
        esegui(stato, ["ACCORDA"])


def test_salva_e_carica(stato, tmp_path):
    f = str(tmp_path / "c.json")
    stato.curva_k = None
    cur = esegui(stato, ["SET", "W", "8.5"])
    esegui(stato, ["SALVA", f])
    nuovo = Stato()
    r = esegui(nuovo, ["CARICA", f])
    assert nuovo.geo.W == 8.5 and nuovo.pv.progetto.n == 7 and r.righe[0].startswith("CARICATO")
    with pytest.raises(ValueError):
        esegui(Stato(), ["SALVA", f])
    with pytest.raises(ValueError):
        esegui(Stato(), ["CARICA", str(tmp_path / "no.json")])


def test_gap_per_risonatore_nel_modello(stato):
    g = stato.geo
    g.gaps = [g.gap * (1 + 0.1 * i) for i in range(g.n)]
    p = gm.filtro_completo(g, porte_accordo=True)
    assert p.validate() == []
    ris = [q for q in p.primitives if q.name.startswith("risonatore")]
    for i, q in enumerate(ris):
        assert q.p2[2] == pytest.approx(g.H - g.gaps[i])
    for i, q in enumerate(sorted((x for x in p.ports if x.number >= 3), key=lambda x: x.number)):
        assert q.start[2] == pytest.approx(g.H - g.gaps[i]) and q.stop[2] == pytest.approx(g.H)
    assert all(abs(q.start[2] - (g.H - g.gap)) < 1e-9 for q in gm.modello_k(g).ports)     # il modello K usa il gap nominale
    g.gaps = []
