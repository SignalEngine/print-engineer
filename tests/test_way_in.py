"""Item 1: every part needs a straight way in at its step (hold.ways_in), shown in check.json as "entry"."""
import json

import trimesh

from print_engineer import check, hold


def box(x0, x1, y0, y1, z0, z1):
    m = trimesh.creation.box((x1 - x0, y1 - y0, z1 - z0))
    m.apply_translation(((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2))
    return m


def shell():
    """A closed hollow box 20 x 20 x 20 with a 10 x 10 x 10 void inside, no opening."""
    return trimesh.boolean.difference([box(0, 20, 0, 20, 0, 20), box(5, 15, 5, 15, 5, 15)])


def build(tmp_path, meshes, steps, **rest):
    for name, m in meshes.items():
        m.export(tmp_path / name)
    body = [{"add": s, "down": "-z"} for s in steps[:-1]] + [{"add": steps[-1]}]
    (tmp_path / "assembly.json").write_text(json.dumps({"steps": body, **rest}))
    return str(tmp_path)


def test_an_open_box_and_its_lid_have_a_way_in(tmp_path):
    folder = build(tmp_path, {"b.stl": box(0, 20, 0, 20, 0, 10), "lid.stl": box(0, 20, 0, 20, 10, 12)},
                   [["b.stl"], ["lid.stl"]], fixed=["b.stl"])
    rows = hold.ways_in(folder, [])
    assert [r["status"] for r in rows] == ["PASS", "PASS"]


def test_a_part_sealed_in_a_cavity_has_no_way_in(tmp_path):
    folder = build(tmp_path, {"shell.stl": shell(), "core.stl": box(6, 14, 6, 14, 6, 14)},
                   [["shell.stl"], ["core.stl"]], fixed=["shell.stl"])
    rows = [r for r in hold.ways_in(folder, []) if r["status"] != "PASS"]
    assert [(r["status"], r["part"], r["step"]) for r in rows] == [("FAIL", "core.stl", 2)]
    assert rows[0]["why"] == (
        "no straight way in at step 2: +z 1.2 mm (shell.stl), -z 1.2 mm (shell.stl), +x 1.2 mm (shell.stl), -x 1.2 mm (shell.stl), +y 1.2 mm (shell.stl), -y 1.2 mm (shell.stl)")


def test_a_part_with_no_exit_and_a_passing_snap_is_a_note(tmp_path):
    folder = build(tmp_path, {"shell.stl": shell(), "core.stl": box(6, 14, 6, 14, 6, 14)},
                   [["shell.stl"], ["core.stl"]], fixed=["shell.stl"])
    snap = [{"kind": "snap", "status": "PASS", "a": "shell.stl", "b": "core.stl"}]
    rows = [r for r in hold.ways_in(folder, snap) if r["status"] != "PASS"]
    assert [(r["status"], r["why"]) for r in rows] == [("NOTE", "goes in by flexing its snap: not checked")]


def test_a_moving_part_that_is_not_removable_gets_a_note_and_a_removable_one_fails(tmp_path):
    meshes = {"shell.stl": shell(), "core.stl": box(6, 14, 6, 14, 6, 14)}
    for removable, status, why in ((False, "NOTE", "goes in past its own stop: not checked"),
                                   (True, "FAIL",
                                   "no straight way in at step 2: +z 1.2 mm (shell.stl), -z 1.2 mm (shell.stl), +x 1.2 mm (shell.stl), -x 1.2 mm (shell.stl), +y 1.2 mm (shell.stl), -y 1.2 mm (shell.stl)")):
        folder = build(tmp_path, meshes, [["shell.stl"], ["core.stl"]], fixed=["shell.stl"],
                       motion={"core.stl": {"axis": "z", "travel": 1, "removable": removable}})
        rows = [r for r in hold.ways_in(folder, []) if r["status"] != "PASS"]
        assert [(r["status"], r["why"]) for r in rows] == [(status, why)]


def test_no_assembly_json_gives_no_rows(tmp_path):
    assert hold.ways_in(str(tmp_path), []) == []


def test_a_clear_exit_is_not_refused_for_a_rounding_error(tmp_path, monkeypatch):
    solid = hold.slop.load(str(_save(tmp_path, box(0, 10, 0, 10, 0, 2))))
    wall = hold.slop.load(str(_save(tmp_path, box(0, 10, 0, 10, -4, -1), "w.stl")))
    far = hold.clear(solid, {"w": wall}, hold.DIRS["+z"])
    monkeypatch.setattr(hold, "free_travel", lambda *a: far - 0.000004)
    assert hold.exits(solid, {"w": wall})["+z"] == far


def _save(tmp_path, mesh, name="s.stl"):
    mesh.export(tmp_path / name)
    return tmp_path / name


def test_check_json_has_entry_rows_and_the_check_fails_on_them(tmp_path):
    folder = build(tmp_path, {"shell.stl": shell(), "core.stl": box(6, 14, 6, 14, 6, 14)},
                   [["shell.stl"], ["core.stl"]], fixed=["shell.stl"])
    (tmp_path / "mates.json").write_text(json.dumps(
        [{"a": "shell.stl", "b": "core.stl", "kind": "slide", "material": "PLA"}]))
    result = check.run(folder)
    assert result["status"] == "FAIL"
    assert [r["status"] for r in result["entry"]] == ["PASS", "FAIL"]


PAIR = [{"kind": "print-in-place", "a": "core.stl", "b": "knob.stl", "material": "PLA"}]


def joined(tmp_path, meshes, steps, checks=(), **rest):
    folder = build(tmp_path, meshes, steps, fixed=[steps[0][0]], **rest)
    (tmp_path / "mates.json").write_text(json.dumps(PAIR))
    return [(r["part"], r["status"]) for r in hold.ways_in(folder, checks) if r["step"] == 2]


def sealed_pair():
    """core and knob print joined; both sit inside the closed shell."""
    return {"shell.stl": shell(), "core.stl": box(6, 10, 6, 14, 6, 14), "knob.stl": box(11, 14, 6, 14, 6, 14)}


def stuck_core_free_knob():
    """core is closed in by the shell; knob stands outside it."""
    return {"shell.stl": shell(), "core.stl": box(6, 14, 6, 14, 6, 14), "knob.stl": box(25, 30, 0, 5, 0, 5)}


def test_a_joined_part_does_not_borrow_its_partners_motion_or_snap(tmp_path):
    motion = {"knob.stl": {"axis": "x", "travel": 0.5}}
    snap = [{"kind": "snap", "status": "PASS", "a": "shell.stl", "b": "knob.stl"}]
    for order in (["core.stl", "knob.stl"], ["knob.stl", "core.stl"]):
        both = [(p, "FAIL") for p in order]
        assert joined(tmp_path, sealed_pair(), [["shell.stl"], order], motion=motion) == both
        assert joined(tmp_path, sealed_pair(), [["shell.stl"], order], snap) == both


def test_a_joined_unit_gets_the_note_in_either_order_when_only_the_snapping_or_moving_part_is_held(tmp_path):
    motion = {"core.stl": {"axis": "x", "travel": 0.5}}
    snap = [{"kind": "snap", "status": "PASS", "a": "shell.stl", "b": "core.stl"}]
    for order in (["core.stl", "knob.stl"], ["knob.stl", "core.stl"]):
        both = [(p, "NOTE") for p in order]
        assert joined(tmp_path, stuck_core_free_knob(), [["shell.stl"], order], motion=motion) == both
        assert joined(tmp_path, stuck_core_free_knob(), [["shell.stl"], order], snap) == both


def test_each_joined_part_uses_its_own_excuse(tmp_path):
    """core snaps in and has no straight way; knob outside has a motion, and a free way in of its own."""
    snap = [{"kind": "snap", "status": "PASS", "a": "shell.stl", "b": "core.stl"}]
    for removable in (False, True):
        rows = joined(tmp_path, stuck_core_free_knob(), [["shell.stl"], ["core.stl", "knob.stl"]], snap,
                      motion={"knob.stl": {"axis": "x", "travel": 0.5, "removable": removable}})
        assert rows == [("core.stl", "NOTE"), ("knob.stl", "NOTE")]
    sealed = joined(tmp_path, sealed_pair(), [["shell.stl"], ["core.stl", "knob.stl"]], snap,
                    motion={"knob.stl": {"axis": "x", "travel": 0.5, "removable": True}})
    assert sealed == [("core.stl", "FAIL"), ("knob.stl", "FAIL")]


def test_a_sealed_joined_unit_fails_when_every_part_has_an_excuse(tmp_path):
    """review round 2: core snaps, knob has a stop, both sealed in the shell: nothing really gets in."""
    snap = [{"kind": "snap", "status": "PASS", "a": "shell.stl", "b": "core.stl"}]
    rows = joined(tmp_path, sealed_pair(), [["shell.stl"], ["core.stl", "knob.stl"]], snap,
                  motion={"knob.stl": {"axis": "x", "sign": -1, "travel": 0.5}})
    assert rows == [("core.stl", "FAIL"), ("knob.stl", "FAIL")]
