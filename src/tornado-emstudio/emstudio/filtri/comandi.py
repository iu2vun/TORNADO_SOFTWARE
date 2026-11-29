"""Comandi `COMB ...` della riga di comando di EMStudio (senza dipendenze da Qt, quindi testabili).

  COMB SINTESI f1 f2 [RL dB] [REJ dB f_lo f_hi] [QU q] [IL dB] [N n] [TH gradi] [ZR ohm]   (f in GHz)
  COMB GEO [QU q] [MAT materiale] [TH gradi] [SETTO mm]
  COMB SET nome valore | COMB SET IRIS i valore
  COMB MODELLO K | QEX | FILTRO | FILTROT
  COMB CURVA K | QEX            (dall'ultimo SWEEP: iris / tap_h con metrica COMBK / COMBQEX)
  COMB IRIS | COMB PRESA        (dimensioni dalle curve)
  COMB ACCORDA                  (da un run di MODELLO K: K misurato e gap che porta la risonanza a f0)
  COMB TUNE                     (port tuning dei risultati di un run di FILTROT)
  COMB RIFINISCI                (estrae K e Qex dal filtro tarato e corregge iridi e presa dalle curve)
  COMB SALVA [file] | COMB CARICA [file]   (specifica, geometria e curve: default combline.json)
  COMB STATO
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import brentq

from ..model import Project
from . import geometria as geo_mod
from . import qu as qu_mod
from .circuito import adatta_accoppiamenti, completa_s_simmetrica, port_tuning, proietta_unitaria
from .estrazione import CurvaProgetto
from .geometria import Geo
from .sintesi import Specifica
from .verifica import ProgettoVerificato, progetta_verificato

PASSO_GAP = 0.02          # mm: risoluzione dei gap per risonatore (limita la finezza della mesh e il tempo di calcolo)
_CAMPI_GEO = {"W", "B", "d", "L", "gap", "t_setto", "tap_h", "tap_s", "port_gap", "vite_d", "vite_prof", "port_s"}


@dataclass
class Stato:
    spec: Specifica | None = None
    pv: ProgettoVerificato | None = None
    geo: Geo | None = None
    curva_k: CurvaProgetto | None = None
    curva_q: CurvaProgetto | None = None
    materiale: str = "argento_depositato"
    qu_obiettivo: float | None = None
    theta0: float = 50.0
    args_sintesi: list[str] = field(default_factory=list)


@dataclass
class Risposta:
    righe: list[str] = field(default_factory=list)
    progetto: Project | None = None
    dati: dict = field(default_factory=dict)


AIUTO = [r.strip() for r in __doc__.splitlines() if r.strip().startswith("COMB")]


def _num(t: str) -> float:
    try:
        return float(t.replace(",", "."))
    except ValueError:
        raise ValueError(f"numero atteso, trovato {t!r}") from None


def _opzioni(a: list[str], schema: dict[str, int]) -> dict[str, list[float]]:
    """Legge `PAROLA n1 n2 ...` secondo schema {PAROLA: numero di argomenti}."""
    out: dict[str, list[float]] = {}
    i = 0
    while i < len(a):
        k = a[i].upper()
        if k not in schema:
            raise ValueError(f"opzione sconosciuta: {a[i]} (valide: {', '.join(schema)})")
        n = schema[k]
        if i + n >= len(a) + (0 if n else 1) and n:
            raise ValueError(f"{k} richiede {n} valori")
        out[k] = [_num(x) for x in a[i + 1:i + 1 + n]]
        i += 1 + n
    return out


def _sintesi(st: Stato, a: list[str]) -> Risposta:
    if len(a) < 2:
        raise ValueError("COMB SINTESI f1 f2 [RL dB] [REJ dB f_lo f_hi] [QU q] [IL dB] [N n] [TH gradi] [ZR ohm]")
    f1, f2 = _num(a[0]) * 1e9, _num(a[1]) * 1e9
    o = _opzioni(a[2:], {"RL": 1, "REJ": 3, "QU": 1, "IL": 1, "N": 1, "TH": 1, "ZR": 1})
    rej = o.get("REJ")
    spec = Specifica(f1, f2, rl_db=o.get("RL", [20.0])[0],
                     rej_db=rej[0] if rej else None,
                     f_rej_lo=rej[1] * 1e9 if rej else None, f_rej_hi=rej[2] * 1e9 if rej else None,
                     n=int(o["N"][0]) if "N" in o else None, qu=o["QU"][0] if "QU" in o else None,
                     il_max_db=o["IL"][0] if "IL" in o else None)
    st.theta0 = o.get("TH", [st.theta0])[0]
    pv = progetta_verificato(spec, theta0=st.theta0, z_ris=o.get("ZR", [77.0])[0])
    st.spec, st.pv, st.geo, st.curva_k, st.curva_q = spec, pv, None, None, None
    st.args_sintesi = list(a)
    r = Risposta()
    r.righe += pv.progetto.riepilogo().splitlines()
    r.righe.append(f"VERIFICA SUL MODELLO DISTRIBUITO (N formula {pv.n_formula}):")
    r.righe += ["  " + x for x in pv.storia]
    r.righe += pv.verifica.riepilogo().splitlines()
    r.dati = {"n": pv.progetto.n, "qex": pv.progetto.qex, "k": pv.progetto.k, "ok": pv.verifica.ok}
    return r


def _serve_pv(st: Stato) -> ProgettoVerificato:
    if st.pv is None:
        raise ValueError("prima COMB SINTESI")
    return st.pv


def _serve_geo(st: Stato) -> Geo:
    if st.geo is None:
        raise ValueError("prima COMB GEO")
    return st.geo


def _descr_geo(g: Geo) -> list[str]:
    return [f"CAVITA' {g.W:.2f} x {g.B:.2f} x {g.H:.2f} MM  SETTO {g.t_setto:.1f}   LUNGHEZZA TOTALE {g.lung_tot:.1f}",
            f"RISONATORI D={g.d:.2f}  L={g.L:.2f} ({g.theta0():.1f} GRADI)  GAP {g.gap:.3f}",
            f"PRESA ALTEZZA {g.tap_h:.2f} MM   IRIS " + " ".join(f"{w:.2f}" for w in g.iris)]


def _geo(st: Stato, a: list[str]) -> Risposta:
    pv = _serve_pv(st)
    i, qu_t, sett = 0, None, 3.0
    mat, th = st.materiale, None
    while i < len(a):
        k = a[i].upper()
        if k == "QU" and i + 1 < len(a):
            qu_t = _num(a[i + 1]); i += 2
        elif k == "MAT" and i + 1 < len(a):
            mat = a[i + 1].lower(); i += 2
        elif k == "TH" and i + 1 < len(a):
            th = _num(a[i + 1]); i += 2
        elif k == "SETTO" and i + 1 < len(a):
            sett = _num(a[i + 1]); i += 2
        else:
            raise ValueError("COMB GEO [QU q] [MAT materiale] [TH gradi] [SETTO mm]")
    if mat not in qu_mod.SIGMA:
        raise ValueError("materiale: " + ", ".join(qu_mod.SIGMA))
    qu_t = qu_t or st.spec.qu or st.qu_obiettivo
    if not qu_t:
        raise ValueError("serve il Qu obiettivo: COMB GEO QU 1500 (oppure QU nella sintesi)")
    st.materiale, st.qu_obiettivo = mat, qu_t
    st.geo = geo_mod.geo_da_verificato(pv, qu_t, qu_mod.SIGMA[mat], th, t_setto=sett)
    g = st.geo
    r = Risposta(["DIMENSIONI DI PARTENZA (mm):"] + ["  " + x for x in _descr_geo(g)])
    r.righe.append(f"  Qu analitico {qu_mod.qu_coax_quadro(g.f0, g.W * 1e-3, g.d * 1e-3, qu_mod.SIGMA[mat]):.0f} "
                   f"({mat}); il gap e' una stima, le iride vanno dalle curve K: COMB MODELLO K")
    r.dati = {"geo": g}
    return r


def _set(st: Stato, a: list[str]) -> Risposta:
    g = _serve_geo(st)
    if len(a) >= 3 and a[0].upper() == "IRIS":
        i = int(_num(a[1])) - 1
        if not 0 <= i < len(g.iris):
            raise ValueError(f"iride {i + 1} inesistente (1..{len(g.iris)})")
        g.iris[i] = _num(a[2])
    elif len(a) == 2 and a[0] in _CAMPI_GEO:
        setattr(g, a[0], _num(a[1]))
    else:
        raise ValueError("COMB SET nome valore  (" + ", ".join(sorted(_CAMPI_GEO)) + ")  |  COMB SET IRIS i valore")
    return Risposta(["  " + x for x in _descr_geo(g)])


def _modello(st: Stato, a: list[str]) -> Risposta:
    g = _serve_geo(st)
    kind = (a[0] if a else "").upper()
    if kind == "K":
        p = geo_mod.modello_k(g)
        guida = "SWEEP iris <min> <max> 5 COMBK <f0_GHz>   poi COMB CURVA K"
    elif kind == "QEX":
        p = geo_mod.modello_qex(g)
        guida = "SWEEP tap_h <min> <max> 5 COMBQEX <f0_GHz>   poi COMB CURVA QEX"
    elif kind in ("FILTRO", "FILTROT"):
        p = geo_mod.filtro_completo(g, porte_accordo=(kind == "FILTROT"))
        guida = ("RUN (una simulazione per porta eccitata: ECCITA solo " + str(geo_mod.porte_da_eccitare(g.n)) +
                 ")  poi COMB TUNE") if kind == "FILTROT" else "RUN"
    else:
        raise ValueError("COMB MODELLO K | QEX | FILTRO | FILTROT")
    return Risposta([f"MODELLO {p.name.upper()}: {len(p.primitives)} PRIMITIVE, {len(p.ports)} PORTE", "  " + guida],
                    progetto=p, dati={"eccitare": geo_mod.porte_da_eccitare(g.n) if kind == "FILTROT" else None})


def _curva(st: Stato, a: list[str], studio) -> Risposta:
    kind = (a[0] if a else "").upper()
    if kind not in ("K", "QEX"):
        raise ValueError("COMB CURVA K | QEX")
    if studio is None or not getattr(studio, "points", None):
        raise ValueError("nessuno studio: prima SWEEP con metrica COMBK / COMBQEX")
    metrica = "COMBK" if kind == "K" else "COMBQEX"
    if getattr(getattr(studio, "goal", None), "metric", metrica) != metrica:
        raise ValueError(f"l'ultimo studio non usa {metrica}")
    pts = [p for p in studio.points if not getattr(p, "error", None) and np.isfinite(p.value)]
    nomi = {n for p in pts for n in p.params}
    if len(nomi) != 1:
        raise ValueError("la curva richiede lo sweep di un solo parametro")
    nome = nomi.pop()
    cur = CurvaProgetto("K(iris)" if kind == "K" else "Qex(presa)", nome, kind)
    for p in pts:
        cur.aggiungi(p.params[nome], p.value)
    cur.adatta()
    if kind == "K":
        st.curva_k = cur
    else:
        st.curva_q = cur
    return Risposta([f"CURVA {cur.nome}: {len(pts)} PUNTI  {nome} = {cur.coef[0]:.5g} + {cur.coef[1]:.5g} {kind}"
                     f" + {cur.coef[2]:.5g} {kind}^2   SCARTO MAX {cur.residuo_max():.4f}"], dati={"curva": cur})


def _iris(st: Stato, a: list[str]) -> Risposta:
    pv, g = _serve_pv(st), _serve_geo(st)
    if st.curva_k is None:
        raise ValueError("prima COMB CURVA K")
    k = pv.progetto.k
    g.iris = [st.curva_k.valore(x) for x in k]
    return Risposta(["IRIDE (mm) PER K: " + "  ".join(f"{x:.5f}->{w:.2f}" for x, w in zip(k, g.iris))],
                    dati={"iris": list(g.iris)})


def _presa(st: Stato, a: list[str]) -> Risposta:
    pv, g = _serve_pv(st), _serve_geo(st)
    if st.curva_q is None:
        raise ValueError("prima COMB CURVA QEX")
    g.tap_h = st.curva_q.valore(pv.progetto.qex)
    return Risposta([f"PRESA: Qex {pv.progetto.qex:.2f} -> altezza {g.tap_h:.2f} MM"], dati={"tap_h": g.tap_h})


def _s_completa(S, n):
    ecc = [j for j in range(n + 2) if not np.isnan(S[:, :, j]).any()]
    if not ecc:
        raise ValueError("nessuna porta eccitata nei risultati")
    if len(ecc) < n + 2:
        return completa_s_simmetrica(S[:, :, ecc], ecc, geo_mod.specchio_porte(n), unitaria=True)
    return proietta_unitaria(S)      # FDTD senza perdite: reciprocita' e unitarieta' ripristinate


def _rifinisci(st: Stato, risultati) -> Risposta:
    """Dal run di FILTROT: tara con port tuning, estrae K_i e Qex della risposta 2x2 e sposta iridi e presa
    in modo che K e Qex reali raggiungano quelli di progetto (correzione moltiplicativa sulle curve)."""
    pv, g = _serve_pv(st), _serve_geo(st)
    if st.curva_k is None or st.curva_q is None:
        raise ValueError("servono le curve (COMB CURVA K e COMB CURVA QEX, oppure COMB CARICA)")
    if risultati is None:
        raise ValueError("nessun risultato: RUN del modello FILTROT (o CARICA)")
    f, S, _z0 = risultati
    n = g.n
    if S.shape[1] != n + 2:
        raise ValueError(f"servono {n + 2} porte (modello FILTROT): il run ne ha {S.shape[1]}")
    S = _s_completa(S, n)
    sp, pr = pv.progetto.spec, pv.progetto
    r = port_tuning(f, S, list(range(2, n + 2)), sp.f1, sp.f2)
    larg = sp.f2 - sp.f1
    fit = adatta_accoppiamenti(f, r.s, pr.f0, pr.qex, list(pr.k), sp.f1 - larg * 0.4, sp.f2 + larg * 0.4)
    righe = [f"RL TARATO {r.rl_db:.1f} DB   FIT: f0 {fit.f0 / 1e6:.1f} MHZ  Qex {fit.qex:.2f} (richiesto {pr.qex:.2f})  "
             f"scarto {fit.scarto:.3f}"]
    nuovi = []
    for i, (kd, kf) in enumerate(zip(pr.k, fit.k)):
        kt = kd * min(1.4, max(0.7, kd / kf))
        righe.append(f"  K{i + 1}{i + 2}: misurato {kf:.5f} richiesto {kd:.5f} -> obiettivo {kt:.5f}")
        nuovi.append(kt)
    try:
        iris = [st.curva_k.valore(x) for x in nuovi]
        qt = pr.qex * min(1.4, max(0.7, pr.qex / fit.qex))
        tap = st.curva_q.valore(qt)
    except Exception as e:                # noqa: BLE001
        raise ValueError(f"correzione fuori dal campo delle curve ({e}): rifare lo SWEEP attorno ai valori nuovi")
    righe.append("  IRIDI (mm): " + "  ".join(f"{a:.2f}->{b:.2f}" for a, b in zip(g.iris, iris)))
    righe.append(f"  PRESA (mm): {g.tap_h:.2f}->{tap:.2f}   (Qex obiettivo {qt:.2f})")
    g.iris, g.tap_h = list(iris), tap
    righe.append("  APPLICATI: COMB MODELLO FILTROT, RUN, COMB TUNE, COMB RIFINISCI finche' K e Qex coincidono.")
    return Risposta(righe, dati={"iris": list(iris), "tap_h": tap, "k_fit": fit.k, "qex_fit": fit.qex})


def _tune(st: Stato, risultati) -> Risposta:
    pv, g = _serve_pv(st), _serve_geo(st)
    if risultati is None:
        raise ValueError("nessun risultato: RUN del modello FILTROT (o CARICA)")
    f, S, _z0 = risultati
    n = g.n
    if S.shape[1] != n + 2:
        raise ValueError(f"servono {n + 2} porte (modello FILTROT): il run ne ha {S.shape[1]}")
    S = _s_completa(S, n)
    sp = pv.progetto.spec
    r = port_tuning(f, S, list(range(2, n + 2)), sp.f1, sp.f2)
    righe = [f"PORT TUNING: RL {r.rl_db:.1f} DB in banda (specifica {sp.rl_db:g})",
             "  CONDENSATORE SULLE PORTE (fF) E GAP CORRETTO (mm):"]
    raggio = g.d / 2
    nuovi = []
    for i, c in enumerate(r.capacita):
        gi = g.gap_di(i)
        c0 = geo_mod.cap_disco(raggio, gi)
        try:
            gn = geo_mod.gap_per_capacita(c0 + c, raggio)
        except Exception:                # noqa: BLE001
            gn = float("nan")
        if not math.isnan(gn):
            gn = round(gn / PASSO_GAP) * PASSO_GAP     # quantizzato: gap quasi uguali non devono creare celle da pochi micron
        nuovi.append(gn)
        righe.append(f"    R{i + 1}: {c * 1e15:+8.1f} fF   GAP {gi:.3f} -> {gn:.3f}")
    if any(math.isnan(x) for x in nuovi):
        righe.append("  Correzione fuori campo su qualche risonatore: gap non applicati.")
    else:
        g.gaps = list(nuovi)
        righe.append("  Gap per risonatore APPLICATI: rigenera il modello (COMB MODELLO FILTROT), RUN e ripeti TUNE "
                     "finche' la correzione e' vicina a 0 fF.")
    return Risposta(righe, dati={"capacita": r.capacita, "rl_db": r.rl_db, "gap": nuovi})


def _accorda(st: Stato, risultati) -> Risposta:
    """Da un run del modello K (porte sul gap, solo la porta 1 eccitata, struttura simmetrica) ricava K e la
    capacita' da aggiungere/togliere su ogni gap per portare la risonanza a f0; corregge `geo.gap`."""
    from .estrazione import k_da_ammettenze
    pv, g = _serve_pv(st), _serve_geo(st)
    if risultati is None:
        raise ValueError("nessun risultato: RUN del modello K (COMB MODELLO K), poi COMB ACCORDA")
    f, S, _z0 = risultati
    if S.shape[1] != 2 or S.shape[2] != 2:
        raise ValueError("serve un run del modello K (2 porte)")
    s11, s21 = S[:, 0, 0], S[:, 1, 0]
    if np.isnan(s11).any() or np.isnan(s21).any():
        raise ValueError("la porta 1 non risulta eccitata nel run")
    S2 = np.zeros((len(f), 2, 2), complex)
    S2[:, 0, 0] = S2[:, 1, 1] = s11
    S2[:, 0, 1] = S2[:, 1, 0] = s21
    f0 = pv.progetto.f0
    ky = k_da_ammettenze(np.asarray(f), S2, f0)
    raggio = g.d / 2
    c_ora = geo_mod.cap_disco(raggio, g.gap)
    c_nuova = c_ora + ky.c_accordo
    righe = [f"K MISURATO {ky.k:.5f} (modi a {ky.f_pari / 1e6:.1f} e {ky.f_dispari / 1e6:.1f} MHZ dopo l'accordo a "
             f"{f0 / 1e6:.1f} MHZ)   K12 RICHIESTO {pv.progetto.k[0]:.5f}",
             f"CAPACITA' DA AGGIUNGERE SU OGNI GAP: {ky.c_accordo * 1e15:+.1f} fF (gap attuale {c_ora * 1e15:.0f} fF "
             f"da formula)"]
    if c_nuova <= 0:
        raise ValueError("correzione superiore alla capacita' del gap: riduci theta (TH) o la lunghezza dei risonatori")
    gap_n = geo_mod.gap_per_capacita(c_nuova, raggio)
    righe.append(f"GAP {g.gap:.3f} -> {gap_n:.3f} MM (applicato)")
    g.gap = gap_n
    if ky.k < 0.5 * pv.progetto.k[0]:
        righe.append(f"ATTENZIONE: K troppo basso ({ky.k / pv.progetto.k[0] * 100:.0f}% del richiesto) con l'iride "
                     "attuale: allarga l'iride (SWEEP iris ... COMBK) o riduci SETTO / avvicina i risonatori.")
    return Risposta(righe, dati={"k": ky.k, "c_accordo": ky.c_accordo, "gap": gap_n})


def _salva(st: Stato, a: list[str]) -> Risposta:
    import json
    from dataclasses import asdict
    if st.pv is None:
        raise ValueError("niente da salvare: prima COMB SINTESI")
    nome = a[0] if a else "combline.json"
    dati = {"sintesi": st.args_sintesi, "theta0": st.theta0, "materiale": st.materiale, "qu": st.qu_obiettivo,
            "geo": asdict(st.geo) if st.geo else None,
            "curva_k": json.loads(st.curva_k.to_json()) if st.curva_k else None,
            "curva_q": json.loads(st.curva_q.to_json()) if st.curva_q else None}
    with open(nome, "w", encoding="utf-8") as fh:
        json.dump(dati, fh, indent=1)
    return Risposta([f"SALVATO {nome}"])


def _carica(st: Stato, a: list[str]) -> Risposta:
    import json
    nome = a[0] if a else "combline.json"
    try:
        with open(nome, encoding="utf-8") as fh:
            d = json.load(fh)
    except OSError as e:
        raise ValueError(f"file non leggibile: {e}") from None
    r = _sintesi(st, d["sintesi"])
    st.theta0, st.materiale, st.qu_obiettivo = d["theta0"], d["materiale"], d["qu"]
    st.args_sintesi = list(d["sintesi"])
    st.geo = Geo(**d["geo"]) if d.get("geo") else None
    st.curva_k = CurvaProgetto.from_json(json.dumps(d["curva_k"])) if d.get("curva_k") else None
    st.curva_q = CurvaProgetto.from_json(json.dumps(d["curva_q"])) if d.get("curva_q") else None
    r.righe.insert(0, f"CARICATO {nome}")
    if st.geo:
        r.righe += ["GEOMETRIA:"] + ["  " + x for x in _descr_geo(st.geo)]
    return r


def _stato(st: Stato) -> Risposta:
    r = Risposta()
    if st.pv is None:
        return Risposta(["NESSUN FILTRO: COMB SINTESI f1 f2 ..."])
    r.righe += pv_riga(st)
    if st.geo is not None:
        r.righe += ["GEOMETRIA:"] + ["  " + x for x in _descr_geo(st.geo)]
    r.righe.append("CURVE: K " + ("OK" if st.curva_k else "-") + "   QEX " + ("OK" if st.curva_q else "-"))
    return r


def pv_riga(st: Stato) -> list[str]:
    p = st.pv.progetto
    return [f"FILTRO N={p.n}  F0 {p.f0 / 1e6:.2f} MHZ  BW {p.bw * 100:.3f}%  QEX {p.qex:.2f}  "
            f"{'SPECIFICA OK' if st.pv.verifica.ok else 'SPECIFICA NON RISPETTATA'}"]


def esegui(st: Stato, a: list[str], progetto: Project | None = None, risultati=None, studio=None) -> Risposta:
    """Esegue un comando `COMB`. Solleva ValueError con il messaggio d'uso se qualcosa non va."""
    if not a:
        return Risposta(AIUTO)
    cmd, rest = a[0].upper(), a[1:]
    if cmd == "SINTESI":
        return _sintesi(st, rest)
    if cmd == "GEO":
        return _geo(st, rest)
    if cmd == "SET":
        return _set(st, rest)
    if cmd == "MODELLO":
        return _modello(st, rest)
    if cmd == "CURVA":
        return _curva(st, rest, studio)
    if cmd == "IRIS":
        return _iris(st, rest)
    if cmd == "PRESA":
        return _presa(st, rest)
    if cmd == "RIFINISCI":
        return _rifinisci(st, risultati)
    if cmd == "TUNE":
        return _tune(st, risultati)
    if cmd == "SALVA":
        return _salva(st, rest)
    if cmd == "CARICA":
        return _carica(st, rest)
    if cmd == "ACCORDA":
        return _accorda(st, risultati)
    if cmd in ("STATO", "INFO"):
        return _stato(st)
    raise ValueError("COMB SINTESI | GEO | SET | MODELLO | CURVA | IRIS | PRESA | ACCORDA | TUNE | STATO")
