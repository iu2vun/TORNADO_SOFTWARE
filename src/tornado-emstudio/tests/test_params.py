import pytest

from emstudio import edit
from emstudio.expr import evaluate, names_in, resolve_params
from emstudio.generate import generate_script
from emstudio.mesh import generate_mesh
from emstudio.model import Material, Project


def _run(p, line, sel=0):
    t = line.split()
    return edit.apply(p, t[0], t[1:], sel)


@pytest.mark.parametrize("text,val", [
    ("2+3*4", 14), ("=2**3", 8), ("sqrt(16)+pi*0", 4), ("-(3-5)", 2), ("2.5*2", 5),
    ("max(1,2,3)", 3), ("c0/(2*GHz)", 299792458 / 2e9), ("w*2", None),
])
def test_evaluate(text, val):
    if val is None:
        assert evaluate(text, {"w": 2.5}) == 5.0
    else:
        assert evaluate(text) == pytest.approx(val)


@pytest.mark.parametrize("bad", ["__import__('os')", "(1).real", "[1,2]", "a.b", "1/0", "open('x')",
                                 "lambda: 1", "x", "", "2 +", "10**10**10", "'ciao'"])
def test_evaluate_rejects(bad):
    with pytest.raises((ValueError, RecursionError)):
        evaluate(bad)


def test_names_in():
    assert names_in("=w/2 + sqrt(l) * pi") == {"w", "l", "pi"}


def test_resolve_params_order_and_overrides():
    p = {"w": 2.0, "l": "w*3", "a": "l+1"}
    assert resolve_params(p) == {"w": 2.0, "l": 6.0, "a": 7.0}
    r = resolve_params(p, {"w": 10})
    assert r["l"] == 30.0 and r["a"] == 31.0
    with pytest.raises(ValueError, match="sconosciuto"):
        resolve_params({"a": "b+1", "b": 2})          # b usato prima di essere definito


def _param_project() -> Project:
    p = Project(name="par")
    p.materials = [Material("PEC", "pec")]
    for ln in ("PARAM w 3", "PARAM l =w*10", "PARAM h 1.55",
               "MAT sub DIEL 4.3",
               "BOX sub 0 -w 0 l w h",
               "RETT PEC 0 -w/2 l w/2 h",
               "PORTA LUMPED 1 0 -w/2 h 0 w/2 h+0.001 z",
               "PORTA LUMPED 2 l -w/2 h l w/2 h+0.001 z"):
        _run(p, ln)
    return p


def test_expressions_kept_and_resolved():
    p = _param_project()
    assert p.primitives[0].p2 == ["l", "w", "h"]            # espressioni conservate come testo
    r = p.resolved()
    assert r.primitives[0].p2 == [30.0, 3.0, 1.55]
    assert r.params["l"] == 30.0
    assert p.validate() == []
    assert p.used_params() == {"w", "l", "h"}


def test_override_changes_geometry_and_mesh():
    p = _param_project()
    r = p.resolved({"w": 6})
    assert r.primitives[0].p2[0] == 60.0
    m1, m2 = generate_mesh(p), generate_mesh(r)
    assert m2["x"][-1] > m1["x"][-1]


def test_generate_script_has_numbers_only():
    s = generate_script(_param_project())
    assert "30.0" in s and "w/2" not in s and "w*10" not in s and "h+0.001" not in s


def test_bad_expression_reported_by_validate():
    p = _param_project()
    p.params["w"] = "zzz*2"
    errs = p.validate()
    assert len(errs) == 1 and "zzz" in errs[0]


def test_unknown_name_refused_at_edit_time():
    p = Project()
    _run(p, "MAT pec PEC")
    with pytest.raises(ValueError, match="sconosciuto"):
        _run(p, "BOX pec 0 0 0 q 1 1")


def test_move_expression_field():
    p = _param_project()
    _run(p, "MUOVI 1 5 0 0")
    assert p.primitives[0].p1[0] == "(0.0)+(5)" or "5" in str(p.primitives[0].p1[0])
    assert p.resolved().primitives[0].p1[0] == 5.0


def test_param_command_list_delete_reserved():
    p = _param_project()
    msg, _ = _run(p, "PARAM")
    assert "l = w*10" in msg and "(30)" in msg
    _run(p, "PARAM DEL h")
    assert "h" not in p.params
    with pytest.raises(ValueError, match="riservato"):
        _run(p, "PARAM pi 3")
    with pytest.raises(ValueError, match="inesistente"):
        _run(p, "PARAM DEL nonce")


def test_json_roundtrip_keeps_expressions(tmp_path):
    p = _param_project()
    f = str(tmp_path / "p.json")
    p.save(f)
    q = Project.load(f)
    assert q.params == p.params and q.primitives[0].p2 == ["l", "w", "h"]
