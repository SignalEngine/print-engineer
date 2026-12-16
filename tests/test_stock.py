"""Item 3: cut stock (a length of filament) is declared in assembly.json, checked to be a rod, and never printed."""
import json

import pytest
import trimesh

from print_engineer import check, guide, jobs, printable
from print_engineer.design import Assembly
from print_engineer.test_pieces import pin_coupon
from tests.test_eng import joint_folder


def rod(length=10.0, diameter=1.75):
    return trimesh.creation.cylinder(radius=diameter / 2, height=length, sections=64)


def write(tmp_path, meshes, stock, print_parts=None):
    for name, m in meshes.items():
        m.export(tmp_path / name)
    (tmp_path / "assembly.json").write_text(json.dumps({"steps": [{"add": list(meshes)}], "stock": stock}))
    (tmp_path / "print.json").write_text(json.dumps({"parts": print_parts or {}}))
    return str(tmp_path)


def test_a_filament_rod_is_stock_and_reports_its_length(tmp_path):
    f = write(tmp_path, {"pin.stl": rod(47.4)}, {"pin.stl": {"diameter": 1.75}})
    assert jobs.stock(f) == {"pin.stl": pytest.approx(47.4)}
    assert jobs.note(47.4) == "cut 47.4 mm of 1.75 mm filament"


@pytest.mark.parametrize("mesh,stock,words", [
    (trimesh.creation.box((20, 20, 20)), {"diameter": 1.75}, "not a round 1.75 mm rod"),
    (rod(10, 3.0), {"diameter": 3.0}, "only 1.75 mm filament"),
    (rod(1.9), {"diameter": 1.75}, "shorter than 2 mm"),
    (trimesh.creation.box((1.75, 1.75, 10)), {"diameter": 1.75}, "not a straight round rod"),
    (rod(10), {"diameter": 1.75, "note": "x"}, "write"),
])
def test_anything_else_labelled_stock_is_refused(tmp_path, mesh, stock, words):
    f = write(tmp_path, {"pin.stl": mesh}, {"pin.stl": stock})
    with pytest.raises(ValueError, match=words):
        jobs.stock(f)


def test_the_refusal_states_what_was_measured(tmp_path):
    f = write(tmp_path, {"pin.stl": trimesh.creation.box((20, 20, 20))}, {"pin.stl": {"diameter": 1.75}})
    with pytest.raises(ValueError, match=r"measured diameter 20\.00 mm, volume"):
        jobs.stock(f)


def test_stock_with_a_print_entry_is_refused(tmp_path):
    f = write(tmp_path, {"pin.stl": rod()}, {"pin.stl": {"diameter": 1.75}}, {"pin.stl": {"up": [0, 0, 1]}})
    with pytest.raises(ValueError, match="remove it from print.json"):
        jobs.stock(f)


def test_check_fails_closed_on_a_cube_labelled_stock(tmp_path):
    f = write(tmp_path, {"pin.stl": trimesh.creation.box((20, 20, 20))}, {"pin.stl": {"diameter": 1.75}})
    assert check.run(f)["status"] == "FAIL"


def test_stock_still_counts_in_hold_and_is_not_printed(tmp_path, monkeypatch):
    f = joint_folder(pin_coupon())
    d = tmp_path / "p"
    d.mkdir()
    import shutil
    shutil.copytree(f, d, dirs_exist_ok=True)
    (d / "print.json").write_text(json.dumps({"parts": {"base.stl": {"up": [0, 0, 1]}, "part.stl": {"up": [0, 0, -1]}}}))
    assert check.run(str(d))["status"] == "PASS"
    assert check.run(joint_folder(pin_coupon(blocked=False)))["status"] == "FAIL"
    seen = []
    monkeypatch.setattr(printable, "check_part", lambda path, *a, **k: (seen.append(path), printable._result("", "PASS"))[1])
    monkeypatch.setattr(printable, "check_wall", lambda path: {"status": "PASS"})
    result = printable.run(str(d))
    assert list(result["parts"]) == ["base.stl", "part.stl"] and len(seen) == 2
    assert result["notes"] == ["pin.stl: cut 5.0 mm of 1.75 mm filament, not printed"]


def test_the_guide_adds_the_cut_length_to_the_step_that_adds_the_stock(tmp_path):
    steps = guide.plan(joint_folder(pin_coupon()))
    assert [s["consumables"] for s in steps][:3] == [[], ["cut 5.0 mm of 1.75 mm filament"], ["glue: part.stl to base.stl"]]


def test_the_writer_declares_stock(tmp_path):
    w = Assembly(fixed=["a.stl"])
    w.stock("pin.stl", diameter=1.75)
    w.step(["a.stl"])
    w.write(tmp_path)
    assert json.loads((tmp_path / "assembly.json").read_text())["stock"] == {"pin.stl": {"diameter": 1.75}}
    with pytest.raises(ValueError):
        w.stock("pin.stl", diameter=1.75)
