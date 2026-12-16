"""Build 4d: the failures benchmark round 2 found, kept as files in tests/round2/ (STL and JSON only).
Item 1: `printable` says where the supports are. The slicer tests are marked needs_orca (ORCA_SLICER set)."""
import json
import shutil
import zipfile
from pathlib import Path

import numpy as np
import pytest
import trimesh

from print_engineer import orca, printable, support_spots
from print_engineer.cli import main

ROUND2 = Path(__file__).parent / "round2"
needs_orca = pytest.mark.skipif(orca.find() is None, reason="OrcaSlicer not installed")


@pytest.fixture(autouse=True)
def _no_viewer(monkeypatch):
    monkeypatch.setenv("ENG_VIEW", "0")


def copy(name, tmp_path):
    shutil.copytree(ROUND2 / name, tmp_path / name)
    return tmp_path / name


def run(args, capsys):
    code = main(args)
    return code, capsys.readouterr().out


def printable_json(folder):
    return json.loads((Path(folder) / "printable.json").read_text())


# ---- Item 1, pure function: made-up G-code -------------------------------------------------------------------------

def gcode(layers):
    """layers: [(z, [(feature, x0, y0, x1, y1)])]; every move is one extruded line."""
    out = ["M83"]
    for z, moves in layers:
        out += [";LAYER_CHANGE", f";Z:{z}"]
        for feature, x0, y0, x1, y1 in moves:
            out += [f";TYPE:{feature}", f"G1 X{x0} Y{y0}", f"G1 X{x1} Y{y1} E1.0"]
    return "\n".join(out)


def box_under_roof(x0, x1, y, support_top, roof_z, support_from=0.2):
    """Support layers up to support_top in a strip, then one model layer at roof_z over the same strip."""
    layers, z = [], support_from
    while z <= support_top + 1e-9:
        layers.append((round(z, 2), [("Support", x0, y, x1, y)]))
        z += 0.2
    layers.append((roof_z, [("Outer wall", x0, y, x1, y)]))
    return layers


TURN = [0, -1, 0, 1, 0, 0, 0, 0, 1, 100, 50, 0]      # a 90 degree turn about z, then the shift (100, 50, 0)


def test_one_support_under_one_roof_is_found_with_the_plate_turn_undone():
    found = support_spots.spots(gcode(box_under_roof(10, 13, 5, 2.0, 2.2)), TURN)
    assert len(found) == 1 and found[0]["cells"] == 4
    # the 3MF rows are row vectors: plate x = stl y + 100, plate y = 50 - stl x; so plate x 10..14, y 5..6 is stl x 44..45, y -90..-86
    assert found[0]["low"] == pytest.approx([44, -90, 2.0]) and found[0]["high"] == pytest.approx([45, -86, 2.0])


def test_two_shelves_above_each_other_are_two_spots():
    layers = box_under_roof(10, 13, 5, 2.0, 2.2)
    layers += [(2.4, [("Outer wall", 10, 5, 13, 5)]), (2.6, [("Outer wall", 10, 5, 13, 5)])]
    layers += box_under_roof(10, 13, 5, 7.0, 7.2, support_from=5.0)
    found = support_spots.spots(gcode(layers), TURN)
    assert [s["low"][2] for s in found] == [2.0, 7.0] and all(s["cells"] == 4 for s in found)


def test_a_roof_0_8_mm_above_its_support_is_a_spot():
    layers = [(0.2, [("Support", 10, 5, 13, 5)]), (2.0, [("Support", 10, 5, 13, 5)]),
              (2.8, [("Outer wall", 10, 5, 13, 5)])]
    assert len(support_spots.spots(gcode(layers), TURN)) == 1


def test_supports_that_go_on_up_or_bed_level_or_tiny_are_not_spots():
    on_up = [(z, [("Support", 10, 5, 13, 5), ("Outer wall", 10, 5, 13, 5)]) for z in (1.0, 1.2, 1.4)]
    near_bed = box_under_roof(10, 13, 5, 0.4, 0.6)
    tiny = box_under_roof(10, 10.5, 5, 2.0, 2.2)
    for layers in (on_up, near_bed, tiny):
        assert support_spots.spots(gcode(layers), TURN) == []


def test_skirt_and_custom_moves_are_not_model():
    layers = box_under_roof(10, 13, 5, 2.0, 2.2)[:-1] + [(2.2, [("Skirt", 10, 5, 13, 5)])]
    assert support_spots.spots(gcode(layers), TURN) == []


def test_a_damaged_archive_gives_the_warn_line_and_raises_nothing(tmp_path):
    gc = tmp_path / "plate_1.gcode"
    gc.write_text(gcode(box_under_roof(10, 13, 5, 2.0, 2.2)))
    bad = tmp_path / "sliced.3mf"
    bad.write_bytes(b"not a zip")
    lines = support_spots.slice_lines(gc, bad)
    assert len(lines) == 1 and lines[0].startswith("WARN: support spots unknown: ")
    two = tmp_path / "two.3mf"
    with zipfile.ZipFile(two, "w") as z:
        z.writestr("3D/3dmodel.model", '<item transform="1 0 0 0 1 0 0 0 1 0 0 0"/><item transform="1 0 0 0 1 0 0 0 1 0 0 0"/>')
    assert support_spots.slice_lines(gc, two)[0].startswith("WARN: support spots unknown: ")


def test_the_lines_say_the_place_or_that_it_was_not_found():
    row = {"support_blocks_bridges_free": 5, "support_spots": [
        {"cells": 9, "low": [-29.6, 20.2, 14.0], "high": [-18.1, 22.8, 15.4], "height_mm": 15.4}] * 5}
    out = support_spots.lines("box.stl", row)
    assert out[0] == "SUPPORT box.stl: x -30..-18, y 20..23, z 14..16 (design frame), 16 mm above the bed"
    assert out[3] == "SUPPORT box.stl: and 2 more in printable.json" and out[4] == support_spots.ADVICE and len(out) == 5
    assert support_spots.lines("box.stl", {"support_blocks_bridges_free": 5}) == [
        "SUPPORT box.stl: place not found; look at the slice"]
    assert support_spots.lines("box.stl", {"support_blocks_bridges_free": None}) == []
    assert support_spots.lines("box.stl", {"support_blocks_bridges_free": 0}) == []


def test_printable_py_holds_no_new_number_for_the_spots():
    """All spot numbers and texts live in support_spots.py; tests/test_limits.py guards printable.py itself."""
    source = Path(printable.__file__).read_text()
    assert "SUPPORT" not in source and "support_spots." in source


# ---- Item 1, real slices -------------------------------------------------------------------------------------------

def spot_box(row):
    lo = np.min([s["low"] for s in row["support_spots"]], axis=0)
    hi = np.max([s["high"] for s in row["support_spots"]], axis=0)
    return lo, hi


@needs_orca
def test_lip_in_air_names_the_lip_not_a_count(tmp_path, capsys):
    folder = copy("lip-in-air", tmp_path)
    code, out = run(["printable", str(folder)], capsys)
    row = printable_json(folder)["parts"]["cable_clip.stl"]
    assert code == 1 and row["status"] == "FAIL" and row["reason"].startswith("needs supports (")
    assert len(row["support_spots"]) == 1
    lo, hi = spot_box(row)
    assert lo[0] >= -10 and hi[0] <= -5 and lo[1] >= -6 and hi[1] <= 6 and lo[2] >= 10 and hi[2] <= 14, (lo, hi)
    lines = out.splitlines()
    assert sum(l.startswith("SUPPORT cable_clip.stl: x ") for l in lines) == 1 and support_spots.ADVICE in lines


@needs_orca
def test_a_slot_that_opens_up_passes_and_has_no_spot(tmp_path, capsys):      # guard
    folder = copy("slot-open-up", tmp_path)
    code, out = run(["printable", str(folder)], capsys)
    row = printable_json(folder)["parts"]["cable_clip.stl"]
    assert code == 0 and row["status"] == "PASS" and "support_spots" not in row and "SUPPORT" not in out


@needs_orca
def test_side_knuckles_have_a_spot_under_each_knuckle(tmp_path, capsys):
    folder = copy("side-knuckles", tmp_path)
    run(["printable", str(folder)], capsys)
    row = printable_json(folder)["parts"]["box.stl"]
    assert row["status"] == "FAIL"
    for centre in (-24, 0, 24):
        assert any(s["low"][0] <= centre <= s["high"][0] and 18 <= s["low"][1] and s["high"][1] <= 24
                   and 12 <= s["low"][2] and s["high"][2] <= 18 for s in row["support_spots"]), (centre, row)


@needs_orca
def test_the_spot_turns_with_the_part(tmp_path, capsys):
    folder = copy("lip-in-air", tmp_path / "a")
    run(["printable", str(folder)], capsys)
    lo, hi = spot_box(printable_json(folder)["parts"]["cable_clip.stl"])
    turned = copy("lip-in-air", tmp_path / "b")
    turn = trimesh.geometry.align_vectors([0, 0, 1], [1, 0, 0])
    mesh = trimesh.load(turned / "cable_clip.stl", force="mesh")
    mesh.apply_transform(turn)
    mesh.export(turned / "cable_clip.stl")
    (turned / "print.json").write_text(json.dumps({"parts": {"cable_clip.stl": {"up": [1, 0, 0]}}}))
    run(["printable", str(turned)], capsys)
    lo2, hi2 = spot_box(printable_json(turned)["parts"]["cable_clip.stl"])
    corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
    moved = corners @ turn[:3, :3].T
    assert np.allclose(lo2, moved.min(0), atol=1.5) and np.allclose(hi2, moved.max(0), atol=1.5), (lo2, hi2, moved)


@needs_orca
def test_the_spot_is_found_on_a_printer_that_is_not_a_bambu(tmp_path, capsys):
    folder = copy("lip-in-air", tmp_path)
    code, out = run(["printable", str(folder), "--printer", "Prusa MK4S"], capsys)
    row = printable_json(folder)["parts"]["cable_clip.stl"]
    assert code == 1 and len(row["support_spots"]) == 1
    lo, hi = spot_box(row)
    assert lo[0] >= -10 and hi[0] <= -5 and lo[2] >= 10 and hi[2] <= 14, (lo, hi)


# ---- Item 2: check says why ----------------------------------------------------------------------------------------

def box(x0, x1, y0, y1, z0, z1):
    m = trimesh.creation.box((x1 - x0, y1 - y0, z1 - z0))
    m.apply_translation(((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2))
    return m


def build(tmp_path, meshes, steps, down="-z", **rest):
    for name, m in meshes.items():
        m.export(tmp_path / name)
    body = [{"add": s, "down": down} for s in steps[:-1]] + [{"add": steps[-1]}]
    (tmp_path / "assembly.json").write_text(json.dumps({"steps": body, **rest}))
    return str(tmp_path)


def test_a_part_that_is_not_held_says_where_it_stops_and_what_holds_it(tmp_path):
    from print_engineer import check
    result = check.run(str(copy("not-held", tmp_path)))
    rows = [r for r in result["hold"] if r["status"] == "FAIL"]
    back = next(r for r in rows if r["part"] == "backrest.stl")
    assert back["why"] == "stops only after 1.1 mm at base.stl (a push is 1 mm); held in: +x, -x", back
    assert all(r["why"] for r in rows)
    assert (result["status"], len(result["hold"]), len(result["entry"]), len(rows)) == ("FAIL", 28, 5, 2)


def test_a_part_with_no_way_in_gets_all_six_directions_longest_first(tmp_path):
    from print_engineer import check
    result = check.run(str(copy("no-way-in", tmp_path)))
    row, = [r for r in result["entry"] if r["status"] == "FAIL"]
    assert row["why"] == ("no straight way in at step 4: +z 1.1 mm (backrest.stl), -y 0.8 mm (base.stl), "
                          "+x 0.5 mm (base.stl, backrest.stl), -x 0.5 mm (base.stl, backrest.stl), -z 0.3 mm (base.stl), "
                          "+y 0.3 mm (base.stl)"), row
    assert (result["status"], len(result["hold"]), len(result["entry"])) == ("FAIL", 28, 5)


def test_a_distance_is_written_as_the_sentence_needs_it():
    from print_engineer import reasons
    assert reasons.mm(0) == "0" and reasons.mm(1.0004) == "1.00" and reasons.mm(1.14) == "1.1" and reasons.mm(0.3) == "0.3"


def test_every_overlapping_pair_is_named_with_its_place(tmp_path):
    from print_engineer import hold
    folder = build(tmp_path, {"a.stl": box(0, 10, 0, 10, 0, 10), "b.stl": box(8, 18, 0, 10, 0, 10),
                              "c.stl": box(16, 26, 0, 10, 0, 10)}, [["a.stl", "b.stl", "c.stl"]], fixed=["a.stl"])
    row, = hold.run(folder)
    assert row["why"] == ("ValueError: parts overlap as modelled: a.stl and b.stl share 200.0000 mm3 at x 8.0..10.0, "
                          "y 0.0..10.0, z 0.0..10.0; b.stl and c.stl share 200.0000 mm3 at x 16.0..18.0, y 0.0..10.0, z 0.0..10.0")


def test_a_floating_cluster_says_what_holds_it(tmp_path):
    from print_engineer import hold
    folder = build(tmp_path, {"plate.stl": box(0, 10, 0, 10, 0, 2), "a.stl": box(0, 10, 0, 10, 5, 10),
                              "b.stl": box(0, 10, 0, 10, 10, 15)}, [["plate.stl", "a.stl", "b.stl"]], fixed=["plate.stl"])
    chains = [r for r in hold.run(folder) if r["direction"] == "chain"]
    assert {r["part"] for r in chains} == {"a.stl", "b.stl"}
    assert all(r["why"] == "held only by parts that do not reach the fixed part" for r in chains)


def test_a_loose_mate_names_its_loosest_axis_and_a_good_one_does_not():
    from print_engineer import slop
    cube = slop.manifold(box(-5, 5, -5, 5, -5, 5))

    def tube(gx, gy):
        return slop.manifold(trimesh.boolean.difference([box(-10, 10, -10, 10, -5, 5),
                                                         box(-5 - gx, 5 + gx, -5 - gy, 5 + gy, -6, 6)]))
    wide_x, wide_y, good = (slop.check_mate(cube, tube(*g), "slide", "PLA") for g in ((0.7, 0.2), (0.2, 0.7), (0.2, 0.2)))
    assert wide_x["status"] == wide_y["status"] == "FAIL" and (wide_x["loose_axis"], wide_y["loose_axis"]) == ("x", "y")
    assert good["status"] == "PASS" and "loose_axis" not in good
    assert slop.half_plays(cube, tube(0.7, 0.2)) == slop.half_plays(cube, tube(0.7, 0.2), axes=[])      # same numbers


def test_check_prints_and_saves_the_loose_axis(tmp_path, capsys):
    cube, wide = box(-5, 5, -5, 5, -5, 5), trimesh.boolean.difference(
        [box(-10, 10, -10, 10, -5, 5), box(-5.7, 5.7, -5.2, 5.2, -6, 6)])
    cube.export(tmp_path / "a.stl")
    wide.export(tmp_path / "b.stl")
    (tmp_path / "mates.json").write_text(json.dumps([{"a": "a.stl", "b": "b.stl", "kind": "slide", "material": "PLA"}]))
    build(tmp_path, {}, [["b.stl", "a.stl"]], fixed=["b.stl"])
    code, out = run(["check", str(tmp_path)], capsys)
    assert code == 1 and any(l.startswith("FAIL a.stl~b.stl") and l.endswith(" loosest along x - it moves more along x (0.7) than along y (0.2)") for l in out.splitlines()), out
    assert json.loads((tmp_path / "check.json").read_text())["checks"][0]["loose_axis"] == "x"


# ---- Item 3: write() refuses bad steps -----------------------------------------------------------------------------

def test_step_errors_name_every_bad_step_in_one_text():
    from print_engineer import hold
    steps = [{"add": ["a.stl"]}, {"add": ["b.stl"], "down": "z"}, {"add": ["c.stl"], "down": "-z"}]
    assert hold.step_errors(steps) == [
        'step 1 needs "down": one of ' + ", ".join(hold.DIRS) + " (which way gravity pulls during that step)",
        'step 2 needs "down": one of ' + ", ".join(hold.DIRS) + " (which way gravity pulls during that step)",
        'step 3 is the last step: remove "down" (it is judged in all directions)']
    assert hold.step_errors([{"add": ["a.stl"], "down": "-z"}, {"add": ["b.stl"]}]) == []


def _writer(steps, stock=False):
    from print_engineer.design import Assembly
    w = Assembly(fixed=["a.stl"])
    w.part("a.stl", up="+z")
    if stock:
        w.stock("a.stl", diameter=1.75)
    for add, down in steps:
        w.step(add, down=down)
    return w


def test_write_with_two_bad_steps_gives_one_error_naming_both_and_writes_nothing(tmp_path):
    w = _writer([(["a.stl"], None), (["b.stl"], "up"), (["c.stl"], "-z")])
    target = tmp_path / "out"
    with pytest.raises(ValueError) as e:
        w.write(target)
    text = str(e.value)
    assert 'step 1 needs "down"' in text and 'step 2 needs "down"' in text and "step 3 is the last step" in text
    assert text.count("; ") == 2
    assert not target.exists()


def test_write_names_a_stock_that_is_also_a_part_after_the_step_errors(tmp_path):
    with pytest.raises(ValueError) as e:
        _writer([(["a.stl"], None), (["b.stl"], None)], stock=True).write(tmp_path / "o")
    assert str(e.value).endswith("; stock a.stl: remove it from print.json") and 'step 1 needs "down"' in str(e.value)
    with pytest.raises(ValueError, match="stock a.stl: remove it from print.json"):     # the stock check stays on
        _writer([(["a.stl"], None)], stock=True).write(tmp_path / "p", include_assembly=False)
    _writer([(["a.stl"], None), (["b.stl"], None)]).write(tmp_path / "q", include_assembly=False)    # no step check


def test_hold_read_reports_all_step_errors_joined(tmp_path):
    from print_engineer import hold
    folder = build(tmp_path, {"a.stl": box(0, 1, 0, 1, 0, 1), "b.stl": box(0, 1, 0, 1, 1, 2)}, [["a.stl"], ["b.stl"]],
                   fixed=["a.stl"])
    data = json.loads((tmp_path / "assembly.json").read_text())
    data["steps"] = [{"add": ["a.stl"]}, {"add": ["b.stl"], "down": "-z"}]
    (tmp_path / "assembly.json").write_text(json.dumps(data))
    row, = hold.run(folder)
    assert row["why"].endswith('step 1 needs "down": one of ' + ", ".join(hold.DIRS)
                               + ' (which way gravity pulls during that step); step 2 is the last step: remove "down" '
                                 '(it is judged in all directions)'), row


def test_a_correct_write_is_byte_identical_to_before(tmp_path):
    w = _writer([(["a.stl"], "-z"), (["b.stl"], None)])
    w.write(tmp_path)
    assert json.loads((tmp_path / "assembly.json").read_text())["steps"] == [{"add": ["a.stl"], "down": "-z"},
                                                                              {"add": ["b.stl"]}]


# ---- review round: the fixes it asked for --------------------------------------------------------------------------

def test_the_part_named_is_the_one_hit_first_not_one_just_behind_it():
    from print_engineer import hold, reasons
    import manifold3d as mf
    m = {n: mf.Manifold(mf.Mesh(np.asarray(t.vertices, np.float32), np.asarray(t.faces, np.uint32)))
         for n, t in ((n, box(*b)) for n, b in
         {"pin": (0, 0.1, 0, 2, 0, 2), "first": (1.3, 1.35, 0, 2, 0, 2), "second": (1.48, 1.53, 0, 2, 0, 2)}.items())}
    t, names = reasons.blocked(m["pin"], {k: m[k] for k in ("first", "second")}, (1, 0, 0), 3, hold._hits,
                               hold.free_travel)
    assert names == ["first"] and abs(t - 1.2) < 0.05, (t, names)


def test_free_says_how_far_it_was_looked_for(tmp_path):
    from print_engineer import hold
    folder = build(tmp_path, {"base.stl": box(0, 20, 0, 20, 0, 2), "cap.stl": box(0, 20, 0, 20, 10, 12)},
                   [["base.stl"], ["cap.stl"]], fixed=["base.stl"])
    rows = [r for r in hold.run(folder) if r["status"] == "FAIL" and r["direction"] in hold.DIRS]
    assert rows and all(r["why"].startswith("free for at least 3 mm") for r in rows), rows


@pytest.mark.parametrize("bad", [[], {"z": 1}, 3, None])
def test_a_down_that_is_not_text_is_one_more_step_error_not_a_crash(bad):
    from print_engineer import hold
    errors = hold.step_errors([{"add": ["a"], "down": bad}, {"add": ["b"]}, {"add": ["c"], "down": "-z"}])
    assert len(errors) == 3 and errors[0].startswith("step 1 needs"), errors


def test_a_support_arc_is_followed_round_not_cut_straight():
    code = "\n".join(["M83", ";LAYER_CHANGE", ";Z:2", ";TYPE:Support", "G1 X0 Y0", "G2 X10 Y0 I5 J0 E1",
                      ";LAYER_CHANGE", ";Z:2.2", ";TYPE:Outer wall", "G1 X4 Y0", "G1 X6 Y0 E1"])
    assert support_spots.spots(code, [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0]) == []
    assert max(abs(l[1]) for l in support_spots._extrusions(code) if l[5]) > 4.9      # the arc reaches y = -5


def test_a_travel_move_moves_the_head_without_laying_support():
    code = "\n".join(["M83", ";LAYER_CHANGE", ";Z:2", ";TYPE:Support", "G1 X0 Y5", "G0 X100 Y5", "G1 X103 Y5 E1"])
    supports = [l for l in support_spots._extrusions(code) if l[5]]
    assert supports and min(min(l[0], l[2]) for l in supports) >= 100 - 1e-9, supports


def test_bad_spot_records_and_a_bad_turn_are_refused():
    good = {"cells": 3, "low": [0, 0, 1], "high": [1, 1, 1]}
    text = "\n".join(support_spots.LINE + json.dumps(s) for s in
                     [good, None, {"cells": 3, "low": [0, 0], "high": [1, 1, 1]}, {**good, "low": [2, 0, 1]},
                      {**good, "cells": True}]) + "\n" + support_spots.LINE + '{"cells": 1, "low": [NaN, 0, 0], "high": [1, 1, 1]}'
    assert support_spots.parse(text) == [good]
    with pytest.raises(ValueError):
        support_spots.spots("M83", [1, 0, 0, 0, 1, 0, 0, 0, 1, float("nan"), 0, 0])


def test_a_motion_stop_too_far_says_how_far_it_moved(tmp_path):
    from print_engineer import hold
    channel = box(0, 20, 0, 20, 0, 6).difference(box(1, 19, -1, 21, 2, 4))      # a slot 18 mm long along x
    folder = build(tmp_path, {"base.stl": channel, "slider.stl": box(2, 4, 0, 20, 2, 4)},
                   [["base.stl"], ["slider.stl"]], motion={"slider.stl": {"axis": "x", "travel": 0.5}},
                   fixed=["base.stl"])
    rows = [r for r in hold.run(folder) if r["part"] == "slider.stl" and r["direction"] == "+x"]
    assert rows and all(r["status"] == "FAIL" and r["why"] == "moves at least 2.5 mm, allowed 1.5 mm" for r in rows), rows


def test_a_comment_after_a_move_does_not_change_it():
    plain = gcode(box_under_roof(10, 13, 5, 2.0, 2.2))
    noted = plain.replace(" E1.0", " E1.0 ; nominal E0")
    assert support_spots.spots(noted, [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0]) == \
        support_spots.spots(plain, [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0]) != []


def test_relative_moves_and_a_full_circle_are_followed():
    code = "\n".join(["M83", ";Z:2", ";TYPE:Support", "G1 X10 Y5", "G91", "G1 X3 E1", "G90", "G2 I1.5 J0 E1"])
    pieces = [l for l in support_spots._extrusions(code) if l[5]]
    assert pieces[0][:4] == (10, 5, 13, 5) and max(l[2] for l in pieces[1:]) > 15.9, pieces[:2]


def test_a_part_never_hit_is_not_named():
    import manifold3d as mf
    from print_engineer import hold, reasons
    def solid(*b):
        t = box(*b)
        return mf.Manifold(mf.Mesh(np.asarray(t.vertices, np.float32), np.asarray(t.faces, np.uint32)))
    t, names = reasons.blocked(solid(0, 1, 0, 2, 0, 2), {"front": solid(3.995, 5, 0, 2, 0, 2),
                               "distant": solid(8, 9, 0, 2, 0, 2)}, (1, 0, 0), 3, hold._hits, hold.free_travel)
    assert names == ["front"], (t, names)


def test_g92_renames_the_place_without_moving_the_head():
    code = "\n".join(["M83", ";Z:2", ";TYPE:Support", "G1 X30 Y5", "G1 X33 E1", "G92 Y0", "G1 X30", "G1 Y1 E1"])
    pieces = [l for l in support_spots._extrusions(code) if l[5]]
    assert pieces == [(30, 5, 33, 5, 2, True), (30, 5, 30, 6, 2, True)], pieces


def test_an_r_arc_is_the_same_curve_as_its_i_j_twin():
    def ys(arc):
        code = "\n".join(["M83", ";Z:2", ";TYPE:Support", "G1 X0 Y0", arc])
        return [round(l[3], 6) for l in support_spots._extrusions(code)]
    assert ys("G2 X10 Y0 R5 E1") == ys("G2 X10 Y0 I5 J0 E1") and max(ys("G3 X0 Y10 R-5 E1")) > 0


def test_a_free_snapping_part_still_has_to_get_in(tmp_path):
    """review round 3: the trapped core has a stop, the knob snaps but stands free: the knob is the way in."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("way_in", Path(__file__).parent / "test_way_in.py")
    w = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(w)
    snap = [{"kind": "snap", "status": "PASS", "a": "shell.stl", "b": "knob.stl"}]
    rows = w.joined(tmp_path, w.stuck_core_free_knob(), [["shell.stl"], ["core.stl", "knob.stl"]], snap,
                    motion={"core.stl": {"axis": "x", "travel": 0.5}})
    assert rows == [("core.stl", "NOTE"), ("knob.stl", "NOTE")]


def test_a_travel_after_a_retract_in_absolute_e_is_not_support():
    code = "\n".join(["M82", ";Z:2", ";TYPE:Support", "G92 E0", "G1 X0 Y0", "G1 E-0.8", "G1 X50 Y50", "G1 X53 Y50 E0.5"])
    assert [l[:4] for l in support_spots._extrusions(code)] == [(50, 50, 53, 50)]
