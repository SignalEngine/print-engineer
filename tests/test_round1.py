"""Item 7: the failures benchmark round 1 found, kept as files in tests/round1/ (STL and JSON only).
These designs passed the checks they now fail, or failed the one they now pass. The controls must keep passing."""
import json
import shutil
import tempfile
from pathlib import Path

import pytest
import manifold3d as mf
import trimesh

from print_engineer import bought, check, design, orca
from print_engineer.cli import main

ROUND1 = Path(__file__).parent / "round1"
needs_orca = pytest.mark.skipif(orca.find() is None, reason="OrcaSlicer not installed")


@pytest.fixture(autouse=True)
def _no_viewer(monkeypatch):
    monkeypatch.setenv("ENG_VIEW", "0")


def copy(name, tmp_path):
    shutil.copytree(ROUND1 / name, tmp_path / name)
    return tmp_path / name


def edit(path, change):
    data = json.loads(path.read_text())
    change(data)
    path.write_text(json.dumps(data))


def run(args, capsys):
    code = main(args)
    return code, capsys.readouterr().out


@needs_orca
def test_phone_stand_panel_and_leg_print_as_one_job_that_is_too_big(tmp_path, capsys):
    folder = copy("joined-too-big", tmp_path)
    code, out = run(["printable", str(folder)], capsys)
    assert code == 1 and any(l.startswith("FAIL panel.stl+leg.stl") and "job size 339.1 x 84.0 x 13.6 mm" in l
                             for l in out.splitlines()), out


def test_phone_stand_with_both_mates_sliding_has_no_way_in(tmp_path, capsys):
    folder = copy("joined-too-big", tmp_path)
    edit(folder / "mates.json", lambda mates: [m.update(kind="slide") for m in mates])
    code, out = run(["check", str(folder)], capsys)
    assert code == 1 and "no straight way in" in out


def test_a_tool_that_lies_in_the_empty_inside_of_a_box_is_not_a_cut():
    """The drawer unit: a plain open box, then a tool placed in the hollow it already has."""
    def block(size, z):
        return mf.Manifold.cube(size, True).translate([0, 0, z])

    unit = design.cut(block((40, 30, 20), 0), block((36, 26, 16), 2))      # an open box: the cut took material
    with pytest.raises(ValueError, match="cut 1 removed nothing"):
        design.cut(unit, block((20, 10, 5), 5))                            # the tool lies in the empty inside


def test_hinge_box_pin_declared_as_stock_is_held_and_not_judged_as_printed(tmp_path, capsys):
    folder = copy("cut-pin", tmp_path)
    edit(folder / "assembly.json", lambda a: a.update(stock={"pin.stl": {"diameter": 1.75}}))
    edit(folder / "print.json", lambda p: p["parts"].pop("pin.stl"))
    code, out = run(["check", str(folder)], capsys)
    assert code == 0, out
    rows = json.loads((folder / "check.json").read_text())["hold"]
    assert any(r["part"] == "lid.stl" and "pin.stl" in r["held_by"] for r in rows)
    if orca.find():
        code, out = run(["printable", str(folder)], capsys)
        assert code == 0 and "NOTE pin.stl: cut 47.4 mm of 1.75 mm filament, not printed" in out, out


def test_a_twenty_millimetre_cube_declared_as_stock_fails(tmp_path, capsys):
    folder = copy("cut-pin", tmp_path)
    trimesh.creation.box((20, 20, 20)).export(folder / "pin.stl")
    edit(folder / "assembly.json", lambda a: a.update(stock={"pin.stl": {"diameter": 1.75}}))
    edit(folder / "print.json", lambda p: p["parts"].pop("pin.stl"))
    code, out = run(["check", str(folder)], capsys)
    assert code == 1 and "stock pin.stl" in out


def pi_board(tmp_path, monkeypatch, offset):
    monkeypatch.setenv("PRINT_ENGINEER_BOUGHT", str(tmp_path / "registry.json"))
    bought.add("test-board", [20, 20, 1], "caliper", "test fixture", [["upper plug", "12", "20", "4.5", *offset]])
    folder = copy("blocked-port", tmp_path)
    edit(folder / "assembly.json", lambda a: a["steps"][0]["add"].append(
        {"part": "bought:test-board", "pos": [0, 0, 12], "rot": [0, 0, 0]}))
    return folder


def test_pi_case_upper_plug_is_blocked_by_the_box(tmp_path, monkeypatch, capsys):
    folder = pi_board(tmp_path, monkeypatch, ["1", "44", "6.9"])
    code, out = run(["check", str(folder)], capsys)
    rows = [r for r in json.loads((folder / "check.json").read_text())["hold"] if "keep-out" in str(r.get("why"))]
    assert code == 1 and any("blocked by box.stl" in r["why"] for r in rows), out


def test_pi_case_lower_port_control_is_not_blocked(tmp_path, monkeypatch, capsys):
    folder = pi_board(tmp_path, monkeypatch, ["1", "44", "-1.6"])
    run(["check", str(folder)], capsys)
    rows = json.loads((folder / "check.json").read_text())["hold"]
    assert any(r["part"] == "lid.stl" for r in rows)      # the check got as far as judging the parts
    assert not [r for r in rows if "blocked by" in str(r.get("why"))]


@pytest.mark.parametrize("name", ["good-sliding-lid", "good-one-part"])
def test_controls_still_pass(name, tmp_path, capsys):
    code, out = run(["check", str(copy(name, tmp_path))], capsys)
    assert code == 0 and out.rstrip().splitlines()[-1].startswith("PASS"), out


@needs_orca
@pytest.mark.parametrize("name", ["good-sliding-lid", "good-one-part"])
def test_controls_still_print(name, tmp_path, capsys):
    code, out = run(["printable", str(copy(name, tmp_path))], capsys)
    assert code == 0, out
