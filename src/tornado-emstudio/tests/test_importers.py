import math

import pytest
from shapely.geometry import Polygon

from emstudio import importers as im
from emstudio.model import Project

ezdxf = pytest.importorskip("ezdxf")


def _dxf(tmp_path, build, units=4):
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = units
    build(doc.modelspace())
    p = str(tmp_path / "t.dxf")
    doc.saveas(p)
    return p


def test_dxf_rect_with_hole_and_circle(tmp_path):
    def b(ms):
        ms.add_lwpolyline([(0, 0), (20, 0), (20, 10), (0, 10)], close=True)
        ms.add_lwpolyline([(5, 3), (9, 3), (9, 7), (5, 7)], close=True)       # buco
        ms.add_circle((30, 5), 3)
        ms.add_line((0, 0), (5, 5))                                           # ignorata
    r = im.import_dxf(_dxf(tmp_path, b))
    assert r.unit_m == 1e-3 and any("ignorate" in w for w in r.warnings)
    assert r.geom.area == pytest.approx(200 - 16 + math.pi * 9, rel=0.01)
    p = Project(unit=1e-3)
    p.materials = []
    n = im.to_primitives(r, p, "pec", elevation=1.5)
    assert n >= 3 and all(len(pr.points) >= 3 and pr.elevation == 1.5 for pr in p.primitives)
    tot = sum(Polygon(pr.points).area for pr in p.primitives)
    assert tot == pytest.approx(r.geom.area, rel=0.02)


def test_dxf_units_conversion(tmp_path):
    r = im.import_dxf(_dxf(tmp_path, lambda ms: ms.add_lwpolyline([(0, 0), (1, 0), (1, 1), (0, 1)], close=True), units=1))
    p = Project(unit=1e-3)
    im.to_primitives(r, p, "pec")
    xs = [pt[0] for pt in p.primitives[0].points]
    assert max(xs) == pytest.approx(25.4)


def test_dxf_no_units_warns(tmp_path):
    r = im.import_dxf(_dxf(tmp_path, lambda ms: ms.add_circle((0, 0), 1), units=0))
    assert any("unita'" in w for w in r.warnings)


def test_simple_parts_donut():
    donut = Polygon([(0, 0), (10, 0), (10, 10), (0, 10)], [[(3, 3), (7, 3), (7, 7), (3, 7)]])
    parts = im.simple_parts(donut)
    assert len(parts) >= 2
    assert sum(Polygon(q).area for q in parts) == pytest.approx(84, rel=1e-6)


GBR = """%FSLAX24Y24*%
%MOMM*%
%ADD10C,0.5*%
%ADD11R,2.0X1.0*%
D10*
X0Y0D02*
X100000Y0D01*
D11*
X150000Y50000D03*
G36*
X200000Y0D02*
X300000Y0D01*
X300000Y100000D01*
X200000Y100000D01*
X200000Y0D01*
G37*
%LPC*%
%ADD12C,1.0*%
D12*
X250000Y50000D03*
M02*
"""


def test_gerber(tmp_path):
    p = tmp_path / "a.gtl"
    p.write_text(GBR)
    r = im.import_gerber(str(p))
    assert r.unit_m == 1e-3
    # traccia 10 x 0.5 + pad 2x1 + regione 10x10 con foro circolare d=1
    expect = 10 * 0.5 + 0.25 * math.pi * 0.25 + 2 + (100 - math.pi * 0.25)
    assert r.geom.area == pytest.approx(expect, rel=0.05)
    b = r.geom.bounds
    assert b[2] == pytest.approx(30.0, abs=0.01)


def test_gerber_arc_and_macro_warning(tmp_path):
    p = tmp_path / "b.gbr"
    p.write_text("%FSLAX24Y24*%\n%MOMM*%\n%AMFOO*1,1,1.0,0,0*%\n%ADD10C,1.0*%\nG75*\nD10*\nX100000Y0D02*\n"
                 "G03*\nX0Y100000I-100000J0D01*\nM02*\n")
    r = im.import_gerber(str(p))
    assert any("macro" in w for w in r.warnings)
    assert r.geom.area == pytest.approx(math.pi * 10 / 2 * 1.0, rel=0.1)


def test_import_file_dispatch(tmp_path):
    with pytest.raises(ValueError):
        im.import_file("x.step")


def test_importa_command(tmp_path):
    from emstudio import edit
    from emstudio.templates import microstrip_line
    d = _dxf(tmp_path, lambda ms: ms.add_lwpolyline([(0, 0), (4, 0), (4, 2), (0, 2)], close=True))
    p = microstrip_line()
    n0 = len(p.primitives)
    msg, _ = edit.apply(p, "IMPORTA", [d, "PEC", "1.55", "ORIGINE"])
    assert "IMPORTATE 1" in msg and len(p.primitives) == n0 + 1
    assert p.primitives[-1].elevation == 1.55
    with pytest.raises(KeyError):
        edit.apply(p, "IMPORTA", [d, "boh"])
    with pytest.raises(ValueError):
        edit.apply(p, "IMPORTA", [str(tmp_path / "x.step")])
