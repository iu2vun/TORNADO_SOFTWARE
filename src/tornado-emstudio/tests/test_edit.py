import pytest

from emstudio import edit
from emstudio.generate import generate_script
from emstudio.mesh import generate_mesh
from emstudio.model import Material, Project


def _run(p, line, sel=0):
    t = line.split()
    return edit.apply(p, t[0], t[1:], sel)


def _line_from_scratch() -> Project:
    p = Project(name="a_mano")
    p.materials = [Material("PEC", "pec")]
    for ln in ("MAT sub DIEL 4.3 0.02",
               "BOX sub 0 -9 0 30 9 1.55 substrato",
               "RETT PEC 0 -9 30 9 0",
               "RETT PEC 0 -1.5 30 1.5 1.55",
               "PORTA MSL 1 0 -1.5 0 7.5 1.5 1.55 x z PEC 5 2",
               "PORTA MSL 2 30 -1.5 0 22.5 1.5 1.55 x z PEC",
               "BC PML_8 PML_8 PML_8 PML_8 PEC PML_8",
               "PAD 0 0 A A 0 A",
               "FREQ_SKIP"):
        if ln == "FREQ_SKIP":
            p.frequency.start, p.frequency.stop = 0.1e9, 3e9
            continue
        _run(p, ln)
    return p


def test_build_valid_project_from_scratch():
    p = _line_from_scratch()
    assert p.validate() == []
    s = generate_script(p)
    assert "AddMSLPort(0" in s and "AddPolygon" in s
    m = generate_mesh(p)
    assert len(m["x"]) > 5 and m["z"][0] == 0.0


def test_material_replace_and_in_use():
    p = _line_from_scratch()
    assert "AGGIORNATO" in _run(p, "MAT sub DIEL 3.5")[0]
    assert p.material("sub").eps_r == 3.5
    with pytest.raises(ValueError, match="in uso"):
        _run(p, "DEL M sub")
    _run(p, "MAT aria2 DIEL 1.2")
    assert "ELIMINATO" in _run(p, "DEL M aria2")[0]


def test_cond_and_kinds():
    p = Project()
    _run(p, "MAT rame COND 5.8e7")
    _run(p, "MAT pec PEC")
    assert p.material("rame").kappa == 5.8e7 and p.material("pec").kind == "pec"
    with pytest.raises(ValueError, match="tipo materiale"):
        _run(p, "MAT x BOH")


def test_primitives_all_kinds():
    p = Project()
    _run(p, "MAT pec PEC")
    _, sel = _run(p, "CIL pec 0 0 0 0 0 5 1.5 palo")
    assert sel == 1
    _run(p, "SFERA pec 5 5 5 2")
    _run(p, "POLI pec z 1 0.5 0 0 4 0 2 3 tri")
    assert [x.kind for x in p.primitives] == ["cylinder", "sphere", "polygon"]
    assert p.primitives[2].name == "tri" and len(p.primitives[2].points) == 3
    with pytest.raises(ValueError, match="almeno 3 vertici"):
        _run(p, "POLI pec z 1 0 0 0 1 1")


def test_move_copy_delete_with_selection():
    p = Project()
    _run(p, "MAT pec PEC")
    _run(p, "BOX pec 0 0 0 1 1 1 a")
    _, sel = _run(p, "RETT pec 0 0 2 2 0.5")
    assert sel == 2
    _, sel = _run(p, "MUOVI 1 10 0 0", sel)
    assert p.primitives[0].p1 == [10, 0, 0]
    _run(p, "MUOVI 0 0 3", sel)                      # selezionata (2): poligono
    assert p.primitives[1].elevation == 3.5
    _, sel = _run(p, "COPIA 1 0 5 0", sel)
    assert sel == 3 and p.primitives[2].p1 == [10, 5, 0] and p.primitives[2].name == "a_copia"
    msg, sel = _run(p, "DEL", sel)
    assert len(p.primitives) == 2 and sel == 2
    with pytest.raises(ValueError, match="nessuna primitiva selezionata"):
        _run(p, "DEL", 0)
    with pytest.raises(ValueError, match="inesistente"):
        _run(p, "MUOVI 9 1 1 1")


def test_port_replace_move_delete_renumber():
    p = _line_from_scratch()
    _run(p, "PORTA LUMPED 1 0 0 0 0 0 1 z 75")
    assert p.sorted_ports()[0].kind == "lumped" and p.sorted_ports()[0].impedance == 75
    _run(p, "MUOVI P2 1 0 0")
    assert p.sorted_ports()[1].start[0] == 31
    _run(p, "DEL P 1")
    assert [x.number for x in p.ports] == [1]
    with pytest.raises(ValueError, match="inesistente"):
        _run(p, "DEL P 7")


def test_rect_waveguide_port():
    p = Project()
    _run(p, "PORTA WG 1 0 0 0 0 10 22.86 x 22.86 10.16 te10")
    pt = p.ports[0]
    assert pt.kind == "rect_wg" and pt.mode == "TE10" and pt.wg_a == 22.86


def test_bc_pad_excita_unita_nome():
    p = Project()
    _run(p, "BC TUTTI PEC")
    _run(p, "BC zmax pml")
    assert p.boundary.types == ["PEC"] * 5 + ["PML_8"]
    _run(p, "BC PEC PMC MUR PML_12 PEC PEC")
    assert p.boundary.types[3] == "PML_12"
    with pytest.raises(ValueError, match="non valida"):
        _run(p, "BC TUTTI PML_2")
    assert "AUTO" in _run(p, "PAD 0 0 a a 5 5")[0] and p.boundary.padding == [0, 0, None, None, 5, 5]
    _run(p, "ECCITA 2 1")
    assert p.excitation.f0 == 2e9 and p.excitation.fc == 1e9
    _run(p, "ECCITA AUTO")
    assert p.excitation.f0 is None
    _run(p, "UNITA um")
    assert p.unit == 1e-6
    _run(p, "NOME mio progetto")
    assert p.name == "mio_progetto"


@pytest.mark.parametrize("line,frag", [
    ("BOX pec 0 0 0 1", "uso: BOX"),
    ("BOX boh 0 0 0 1 1 1", "inesistente"),
    ("BOX pec 0 0 a 1 1 1", "numerico|sconosciuto"),
    ("RETT pec 0 0 1 1 0 0 q", "asse"),
    ("PORTA XYZ 1 0 0 0 1 1 1 x", "tipo porta"),
    ("PORTA MSL 1 0 0 0 1 1 1 x z", "uso: PORTA"),
    ("UNITA parsec", "unita"),
])
def test_errors(line, frag):
    p = Project()
    p.materials = [Material("pec", "pec")]
    with pytest.raises(ValueError, match=frag):
        _run(p, line)


def test_decimal_comma():
    p = Project()
    _run(p, "MAT d DIEL 4,3")
    assert p.material("d").eps_r == 4.3
