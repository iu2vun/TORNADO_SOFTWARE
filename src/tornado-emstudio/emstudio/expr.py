"""Valutatore sicuro di espressioni aritmetiche per i parametri del progetto.

Ammette numeri, nomi (parametri e costanti), + - * / // % **, parentesi, e poche funzioni.
Niente attributi, indici o chiamate arbitrarie: l'espressione non puo' eseguire codice.
"""
from __future__ import annotations

import ast
import math
import operator
from typing import Any

CONSTANTS = {"pi": math.pi, "e": math.e, "c0": 299792458.0, "GHz": 1e9, "MHz": 1e6, "kHz": 1e3,
             "mm": 1.0, "um": 1e-3, "inch": 25.4}
FUNCS = {"sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan, "atan": math.atan,
         "acos": math.acos, "asin": math.asin, "exp": math.exp, "log": math.log, "log10": math.log10,
         "abs": abs, "min": min, "max": max, "round": round, "radians": math.radians}
_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow}
_UN = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def names_in(text: str) -> set[str]:
    """Nomi (non funzioni) usati dall'espressione."""
    tree = ast.parse(text.strip().lstrip("="), mode="eval")
    calls = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    return {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} - calls


def evaluate(text: str, names: dict[str, float] | None = None) -> float:
    """Valuta `text` (con o senza '=' iniziale). ValueError con messaggio chiaro se non va."""
    env = dict(CONSTANTS)
    env.update(names or {})
    src = text.strip().lstrip("=").strip()
    if not src:
        raise ValueError("espressione vuota")
    try:
        tree = ast.parse(src, mode="eval")
    except SyntaxError:
        raise ValueError(f"espressione non valida: {text!r}") from None

    def ev(n: ast.AST) -> Any:
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
            return n.value
        if isinstance(n, ast.Name):
            if n.id not in env:
                raise ValueError(f"nome sconosciuto: {n.id!r} (PARAM per definirlo)")
            return env[n.id]
        if isinstance(n, ast.BinOp) and type(n.op) in _BIN:
            a, b = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Pow) and (abs(b) > 100 or abs(a) > 1e100):
                raise ValueError(f"potenza troppo grande in {text!r}")
            return _BIN[type(n.op)](a, b)
        if isinstance(n, ast.UnaryOp) and type(n.op) in _UN:
            return _UN[type(n.op)](ev(n.operand))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in FUNCS and not n.keywords:
            return FUNCS[n.func.id](*[ev(a) for a in n.args])
        raise ValueError(f"elemento non ammesso nell'espressione: {text!r}")
    try:
        v = float(ev(tree))
    except (ZeroDivisionError, OverflowError, TypeError) as e:
        raise ValueError(f"errore di calcolo in {text!r}: {e}") from None
    if not math.isfinite(v):
        raise ValueError(f"risultato non finito in {text!r}")
    return v


def resolve_params(params: dict[str, Any], overrides: dict[str, float] | None = None) -> dict[str, float]:
    """Valuta i parametri nell'ordine di definizione (ciascuno puo' usare i precedenti);
    `overrides` sostituisce il valore di un parametro (sweep/ottimizzazione)."""
    out: dict[str, float] = {}
    for k, v in params.items():
        if overrides and k in overrides:
            out[k] = float(overrides[k])
        elif isinstance(v, (int, float)):
            out[k] = float(v)
        else:
            out[k] = evaluate(str(v), out)
    for k, v in (overrides or {}).items():
        out.setdefault(k, float(v))
    return out
