"""Screw rows (references/screw-rows.json): every number is typed here again from the plan's sources, so a changed row goes red."""
import ast
import copy
import json
import math
import re
import runpy
import subprocess
import sys
import types
from pathlib import Path

import manifold3d as mf
import numpy as np
import pytest
import trimesh

from print_engineer import check, design, guide, orca, probe, screws, slop, test_pieces
from print_engineer.parts import nut_trap, screw_boss

ROOT = Path(__file__).resolve().parents[1]

CLEARANCE = {"M2": (2.2, 2.4, 2.6), "M2.5": (2.7, 2.9, 3.1), "M3": (3.2, 3.4, 3.6), "M4": (4.3, 4.5, 4.8),
             "M5": (5.3, 5.5, 5.8), "M6": (6.4, 6.6, 7.0), "M8": (8.4, 9.0, 10.0)}
INSERTS = {"cnck-m2x3": ("M2", 3.2, 3.0, 3.6), "cnck-m3x5.7": ("M3", 4.0, 5.7, 4.6),
           "cnck-m4x8.1": ("M4", 5.7, 8.1, 6.3), "cnck-m5x9.5": ("M5", 6.5, 9.5, 7.1)}


def test_rows_have_no_table_errors():
    assert screws.ROWS and screws.table_errors(screws.ROWS) == []
    assert all(r["source"] and r["rank"] and r["label"] for r in screws.ROWS)


def test_rows_table_errors_names_a_blank_source_and_a_duplicate():
    rows = copy.deepcopy(screws.ROWS)
    rows[0]["source"] = " "
    rows.append(copy.deepcopy(rows[1]))
    errors = screws.table_errors(rows)
    assert len(errors) == 2 and "has no source" in errors[0] and "duplicate" in errors[1], errors


@pytest.mark.parametrize("key,word", [("rank", "rank"), ("kind", "kind"), ("label", "label")])
def test_rows_table_errors_names_an_unknown_word(key, word):
    rows = copy.deepcopy(screws.ROWS)
    rows[0][key] = "velcro"
    assert any(f"unknown {word} 'velcro'" in e for e in screws.table_errors(rows))


def test_rows_clearance_is_iso_273():
    assert {r["size"] for r in screws.ROWS if r["kind"] == "clearance"} == set(CLEARANCE)
    for size, values in CLEARANCE.items():
        assert tuple(screws.clearance(size, t) for t in ("fine", "medium", "coarse")) == values
        assert screws.clearance(size) == values[1]


def test_rows_inserts():
    assert {r["product"] for r in screws.ROWS if r["kind"] == "insert-hole"} == set(INSERTS)
    for product, (size, hole, length, od) in INSERTS.items():
        got_hole, depth, got_od, row = screws.insert(product)
        assert (row["size"], got_hole, got_od) == (size, hole, od) and depth == pytest.approx(length + 1)


def test_rows_nut_and_candidates():
    thickness, trap, _ = screws.nut("M3")
    assert (thickness, trap) == (2.4, 3.0)
    assert screws.candidates("nut-pocket-candidate", "M3") == [5.456, 6.0]
    assert screws.candidates("pilot-candidate", "M3") == [1.8, 2.4, 2.791]


def test_rows_pullout():
    row = screws.pullout("insert", "M3", "PLA", 3.2)
    assert row["values"]["force_n"] / screws.SAFETY_FACTOR == pytest.approx(139.8, abs=0.1)
    assert screws.pullout("self-tap", "M3", "PLA", 1.8)["values"]["force_n"] == 265
    assert screws.pullout("nut", "M3", "PLA")["values"]["force_n"] == 834
    assert all(r["label"] == "anecdote" and r["extra"]["n"] == 2 for r in screws.ROWS if r["kind"] == "pullout")


@pytest.mark.parametrize("args", [("insert", "M3", "PLA", 4.0), ("insert", "M3", "PLA"), ("insert", "M4", "PLA", 3.2),
                                  ("insert", "M3", "PETG", 3.2), ("self-tap", "M3", "PLA", 2.4), ("nut", "M4", "PLA")])
def test_rows_pullout_applies_only_to_what_was_tested(args):
    assert screws.pullout(*args) is None


def test_rows_pullout_hole_tolerance():
    assert screws.pullout("insert", "M3", "PLA", 3.25) and not screws.pullout("insert", "M3", "PLA", 3.26)


@pytest.mark.parametrize("call,names", [(lambda: screws.clearance("M7"), "M7"), (lambda: screws.clearance("M3", "snug"), "snug"),
                                        (lambda: screws.insert("ruthex-m3"), "ruthex-m3"), (lambda: screws.nut("M4"), "M4"),
                                        (lambda: screws.candidates("pilot-candidate", "M4"), "M4")])
def test_rows_a_missing_row_raises_one_line(call, names):
    with pytest.raises(KeyError) as e:
        call()
    assert names in e.value.args[0] and "\n" not in e.value.args[0]


def big_floats(source):
    return [n.value for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Constant) and type(n.value) is float and n.value > 50]


def test_pullout_numbers_live_in_the_json_only():
    source = Path(screws.__file__).read_text(encoding="utf-8")
    assert big_floats(source) == [] and big_floats(source + "\nF = 559.0\n") == [559.0]


# ---- library parts and the check -------------------------------------------------------------------------------------

def block(lo, hi):
    return mf.Manifold.cube([h - l for l, h in zip(lo, hi)]).translate(lo)


# head part 3 thick, thread part 12 thick, joint plane at 0, for a screw going down and one going along +x
PARTS = {"-z": (block((-10, -10, 0), (10, 10, 3)), block((-10, -10, -12), (10, 10, 0))),
         "+x": (block((-3, -10, -10), (0, 10, 10)), block((0, -10, -10), (12, 10, 10)))}
BASE = {"head_part": "lid.stl", "thread_part": "box.stl", "material": "PLA", "size": "M3", "at": (0, 0, 0), "axis": "-z",
        "screw_length": 8, "head_thickness": 3}
INSERT = {**BASE, "method": "insert", "product": "cnck-m3x5.7", "boss_height": 10}
SELF_TAP = {**BASE, "method": "self-tap", "hole_mm": 1.8, "hole_source": "my strip", "boss_height": 10}
NUT = {**BASE, "screw_length": 16, "pocket_mm": 5.6, "pocket_source": "my strip", "thread_thickness": 12}


def checked(build, params, **mate):
    """The library part cut into two plain blocks, then judged: (ok, text, notes)."""
    j = build(params)
    a, b = PARTS[params["axis"]]
    row = {**j["mates"][0], **mate}
    return screws.check_mate(design.cut(a, solid(j["clearance_cutter"])), design.cut(b, solid(j["cutter"])),
                             {k: v for k, v in row.items() if v is not None})


def solid(m):
    return mf.Manifold(mf.Mesh(np.asarray(m.vertices, np.float32), np.asarray(m.faces, np.uint32)))


@pytest.mark.parametrize("axis", ["-z", "+x"])
@pytest.mark.parametrize("build,params", [(screw_boss.build, INSERT), (screw_boss.build, SELF_TAP), (nut_trap.build, NUT)],
                         ids=["insert", "self_tap", "nut"])
def test_a_library_join_passes_both_ways_up(build, params, axis):
    ok, text, _ = checked(build, {**params, "axis": axis})
    assert ok, text


def test_boss_shape_and_hole_depth():
    boss = screw_boss.build(INSERT)
    assert boss["solids"]["boss"].extents == pytest.approx([10, 10, 10], abs=0.01)      # od 4.6 + 2 x 2.7
    assert boss["solids"]["boss"].bounds[1][2] == pytest.approx(0)
    assert boss["cutter"].bounds[0][2] == pytest.approx(-6.7)                           # insert 5.7 + 1
    pilot = screw_boss.build(SELF_TAP)
    assert pilot["solids"]["boss"].extents[0] == pytest.approx(1.8 + 2 * 2.7, abs=0.01)
    assert pilot["cutter"].bounds[0][2] == pytest.approx(-5)                            # screw 8 - head part 3


def test_a_flat_hole_is_a_teardrop_with_its_point_up():
    flat, down = (screw_boss.build({**INSERT, "axis": axis})["cutter"].bounds for axis in ("+x", "-z"))
    assert flat[1][2] == pytest.approx(2 * 2 ** 0.5, abs=0.01) and flat[0][2] == pytest.approx(-2, abs=0.01)
    assert flat[1][1] == pytest.approx(2, abs=0.01)                                     # round part: no size compensation
    assert down[1][0] == pytest.approx(2, abs=0.01)


def test_a_flat_nut_pocket_gets_a_quarter_layer():
    flat, down = (nut_trap.build({**NUT, "axis": axis})["cutter"].extents for axis in ("+x", "-z"))
    assert flat[1] == pytest.approx(5.6 + 0.2 / 4, abs=0.01) and down[1] == pytest.approx(5.6, abs=0.01)


@pytest.mark.parametrize("build,change,words", [
    (screw_boss.build, {**INSERT, "size": "M6"}, "no sourced insert hole for M6"),
    (screw_boss.build, {**INSERT, "size": "M8"}, "no sourced insert hole for M8"),
    (screw_boss.build, {**INSERT, "size": "M7"}, "M7"),
    (screw_boss.build, {**INSERT, "product": "ruthex"}, "M3 ruthex"),
    (screw_boss.build, {**INSERT, "product": None}, "no insert-hole row"),
    (screw_boss.build, {**INSERT, "size": "M4"}, "M4 cnck-m3x5.7"),
    (screw_boss.build, {**INSERT, "hole_mm": 4.1}, "hole_source"),
    (screw_boss.build, {**INSERT, "method": "nut"}, "nut_trap"),
    (screw_boss.build, {**INSERT, "head_thickness": None}, "head_thickness"),
    (screw_boss.build, {**INSERT, "axis": "down"}, "axis"),
    (nut_trap.build, {**NUT, "thread_thickness": 2}, "thread_thickness"),
    (nut_trap.build, {**NUT, "size": "M4"}, "M4"),
    (nut_trap.build, {**NUT, "size": "M4", "pocket_depth_mm": 4}, "pocket_depth_source"),
])
def test_bad_parameters_raise_one_line(build, change, words):
    with pytest.raises(ValueError) as e:
        build(change)
    assert words in str(e.value) and "\n" not in str(e.value)


def test_self_tap_is_never_a_default():
    for missing in ({"hole_mm": None, "hole_source": None}, {"hole_source": None}, {"hole_source": ""}):
        with pytest.raises(ValueError, match="print the fastener strip"):
            screw_boss.build({**SELF_TAP, **missing})
        ok, text, _ = checked(screw_boss.build, SELF_TAP, **missing)
        assert not ok and text == "hole not proven: print the fastener strip"
    ok, text, notes = checked(screw_boss.build, SELF_TAP)
    assert ok, text
    assert "screw lid.stl~box.stl self-tap hole 1.8 from my strip: strip result, not a published value" in notes


def test_nut_is_never_a_default():
    for missing in ({"pocket_mm": None, "pocket_source": None}, {"pocket_source": None}, {"pocket_source": ""}):
        with pytest.raises(ValueError, match="print the fastener strip"):
            nut_trap.build({**NUT, **missing})
        ok, text, _ = checked(nut_trap.build, NUT, **missing)
        assert not ok and text == "hole not proven: print the fastener strip"
    assert checked(nut_trap.build, NUT)[0]


def test_nut_other_than_m3_takes_its_depth_from_the_strip():
    m4 = {**NUT, "size": "M4", "pocket_mm": 7.2, "pocket_depth_mm": 4, "pocket_depth_source": "my strip"}
    assert checked(nut_trap.build, m4)[0]
    assert not checked(nut_trap.build, m4, pocket_depth_mm=6)[0]


@pytest.mark.parametrize("drawn,words", [
    ({"pocket_mm": 5.4}, "nut pocket too small"), ({"pocket_mm": 5.9}, "nut pocket too big in box.stl"),
    ({"thread_thickness": 10}, "nut pocket too small or missing"), ({"clearance": "fine"}, "clearance hole too small")])
def test_nut_mutation(drawn, words):
    good, bad = nut_trap.build(NUT), nut_trap.build({**NUT, **drawn})
    a, b = PARTS["-z"]
    ok, text, _ = screws.check_mate(design.cut(a, solid(good["clearance_cutter"])), design.cut(b, solid(bad["cutter"])), good["mates"][0])
    assert not ok and words in text


@pytest.mark.parametrize("hole,ok", [(3.4, False), (3.5, True), (4.2, True), (4.4, True), (4.6, False), (4.7, False)])   # r3: top = insert OD less the print error
def test_insert_override_stays_near_the_product(hole, ok):
    got, text, notes = checked(screw_boss.build, {**INSERT, "hole_mm": hole, "hole_source": "my strip"})
    assert got == ok, text
    assert screws.PUBLISHED not in notes


def test_insert_on_its_row_says_published_not_measured():
    assert screws.PUBLISHED in checked(screw_boss.build, INSERT)[2]


def test_pullout_verdicts():
    """G5 under ruling 2: no row matches an insert product yet, so an insert with a load always asks for a test piece."""
    ok, text, _ = checked(screw_boss.build, SELF_TAP, load_n=66)
    assert ok and "anecdote, n=2" in text and "SF 4 unsourced" in text
    assert not checked(screw_boss.build, SELF_TAP, load_n=67)[0]
    assert checked(nut_trap.build, NUT, load_n=208)[0] and not checked(nut_trap.build, NUT, load_n=209)[0]
    for bad in (float("nan"), -1):
        assert not checked(nut_trap.build, NUT, load_n=bad)[0]


@pytest.mark.parametrize("build,params", [
    (screw_boss.build, INSERT),
    (screw_boss.build, {**INSERT, "size": "M4", "product": "cnck-m4x8.1"}),
    (screw_boss.build, {**SELF_TAP, "hole_mm": 2.4}),
    (screw_boss.build, {**SELF_TAP, "material": "PETG"}),
])
def test_pullout_without_a_row_asks_for_a_test_piece(build, params):
    ok, text, notes = checked(build, {**params, "load_n": 50})
    assert ok, text
    assert "test piece required: pull coupon from examples/fastener-strip" in notes


def test_pullout_without_a_load_says_so():
    assert "screw lid.stl~box.stl pull-out not checked: no load given" in checked(screw_boss.build, INSERT)[2]


# ---- examples/screwed-lid through the real check ---------------------------------------------------------------------

def lid_example():
    return types.SimpleNamespace(**runpy.run_path(str(ROOT / "examples/screwed-lid/design.py")))     # no __pycache__ in examples/


def run_lid(folder, **broken):
    lid_example().draw(folder, **broken)
    return check.run(str(folder))


def test_mutation_none_is_green_and_the_lid_is_held(tmp_path):
    r = run_lid(tmp_path)
    assert r["status"] == "PASS" and [c["status"] for c in r["checks"]] == ["PASS"] * 4
    assert check.NOTE_UNPROVEN not in r["notes"] and len(r["notes"]) == len(set(r["notes"]))


def test_a_lid_screwed_down_cannot_be_hinged_as_well(tmp_path):
    run_lid(tmp_path)
    a = json.loads((tmp_path / "assembly.json").read_text())
    a["hinges"] = {"lid.stl": {"on": "box.stl", "point": [0, 0, 24], "axis": "y", "sign": -1, "limit": 90}}
    (tmp_path / "assembly.json").write_text(json.dumps(a))
    r = check.run(str(tmp_path))
    assert [c["status"] for c in r["checks"]] == ["PASS"] * 4 and r["status"] == "FAIL"
    assert any("lid.stl: hinged, but joined to box.stl" in w["why"] for w in r["sweep"]), r["sweep"]


def test_check_shows_a_hinge_with_a_pivot_screw(tmp_path, monkeypatch, capsys):
    """main gives the view only the kept keys of a mate row, and sweep.bodies needs the screw's place."""
    run_lid(tmp_path)
    a, mates = (json.loads((tmp_path / f).read_text()) for f in ("assembly.json", "mates.json"))
    a["hinges"] = {"lid.stl": {"on": "box.stl", "point": mates[0]["at"], "axis": mates[0]["axis"][-1], "limit": 5}}
    (tmp_path / "assembly.json").write_text(json.dumps(a))
    (tmp_path / "mates.json").write_text(json.dumps(mates[:1]))
    monkeypatch.setattr("print_engineer.view.link", lambda path: "http://localhost/x")
    check.main(str(tmp_path), view=True)
    out = capsys.readouterr().out
    assert "read as the pivot" in out and "VIEW http://localhost/x" in out and (tmp_path / "view.glb").exists(), out


def test_mutation_clearance_hole_too_small(tmp_path):
    d = lid_example()
    r = run_lid(tmp_path, lid_cutters=[screws.rod(3.2, 24, 29).translate((x, y, 0)) for x, y in d.CORNERS])
    assert r["status"] == "FAIL" and all("clearance hole too small" in c["source"] for c in r["checks"])


def test_mutation_clearance_hole_too_big(tmp_path):
    d = lid_example()
    r = run_lid(tmp_path, lid_cutters=[screws.rod(3.8, 24, 29).translate((x, y, 0)) for x, y in d.CORNERS])
    assert r["status"] == "FAIL" and all("clearance hole too big in lid.stl" in c["source"] for c in r["checks"])


def test_mutation_insert_hole_not_cut(tmp_path):
    r = run_lid(tmp_path, insert_cutters=[])
    assert r["status"] == "FAIL" and all("insert hole too small or missing" in c["source"] for c in r["checks"])


def test_mutation_screw_mates_removed_lets_the_lid_go(tmp_path):
    r = run_lid(tmp_path, mates=False)
    assert any(h["status"] == "FAIL" and h["part"] == "lid.stl" for h in r["hold"]), r["hold"]


def test_mutation_a_failed_screw_does_not_hold(tmp_path):
    r = run_lid(tmp_path, insert_cutters=[])
    assert any(h["status"] == "FAIL" and h["part"] == "lid.stl" for h in r["hold"]), r["hold"]


def test_mutation_holes_at_the_wrong_place(tmp_path):
    run_lid(tmp_path)
    mates = json.loads((tmp_path / "mates.json").read_text())
    for m in mates:
        m["at"][0] += 5
    (tmp_path / "mates.json").write_text(json.dumps(mates))
    r = check.run(str(tmp_path))
    assert r["status"] == "FAIL" and all(c["status"] == "FAIL" for c in r["checks"])


def test_screw_mate_reaches_the_guide_and_the_probe(tmp_path):
    run_lid(tmp_path)
    step = guide.plan(str(tmp_path))[-1]
    assert step["tools"] == ["screwdriver", "soldering iron + insert tip"]
    assert step["consumables"] == ["4 x M3 x 8 screw", "4 x cnck-m3x5.7 insert"]
    assert "screw join: hole rows from screw-rows.json" in probe.markdown(str(tmp_path), probe.probe(str(tmp_path)))


# ---- the fastener strip ----------------------------------------------------------------------------------------------

def test_strip_holds_every_m3_row_value():
    holes = test_pieces.strip_holes()
    assert len(holes) == len(set(holes)) == 24
    sizes = {what: [d for w, d in holes if w == what] for what, _ in holes}
    assert all(d == sorted(d) for d in sizes.values())
    assert sizes["insert"] == [4.0, 4.1, 4.2, 4.3, 4.4] and sizes["pilot"] == [1.8, 2.4, 2.791]
    assert sizes["clearance"] == [3.2, 3.4, 3.6]
    assert {5.45, 5.456, 5.5, 5.95, 6.0} <= set(sizes["nut pocket"]) and len(sizes["nut pocket"]) == 13
    names = {"insert-hole": "insert", "pilot-candidate": "pilot", "clearance": "clearance", "nut-pocket-candidate": "nut pocket"}
    for r in screws.ROWS:
        if r["size"] == "M3" and r["kind"] in names:
            wanted = [r["values"]["hole"]] if r["kind"] == "insert-hole" else r["values"].values()
            assert set(wanted) <= set(sizes[names[r["kind"]]]), r


def test_strip_holes_are_where_they_should_be():
    """The same two-cylinder probe as the check, on every hole of the exported file; and a boss wall of plate round each."""
    plate = slop.load(ROOT / "examples/fastener-strip/strip.stl")
    assert np.allclose(plate.bounding_box(), (-65, -22.5, 0, 65, 22.5, 12), atol=1e-3)
    depth = {"insert": 6.7, "pilot": 10, "clearance": 12, "nut pocket": 3}
    for i, (what, d) in enumerate(test_pieces.strip_holes()):
        x, y = -55 + 10 * (i % 12), 13 if i < 12 else -9.5
        hole = plate.translate((-x, -y, 0))
        assert screws._hole_problem(hole, "strip", what, d, 12 - depth[what], 12, what == "nut pocket") is None
        if depth[what] < 12 and what != "nut pocket":
            assert (hole ^ screws.rod(1, 0, 11.9 - depth[what])).volume() > 1       # blind, as deep as asked
    # an insert is 4.6 across: 10 mm between centres leaves two walls of 2.7
    assert test_pieces.STRIP_PITCH >= 4.6 + 2 * screws.BOSS_WALL_MM


@pytest.mark.skipif(orca.find() is None, reason="OrcaSlicer not installed")
@pytest.mark.parametrize("defect,blocks", [(None, False), ("ledge", True), ("flat pocket", True)])
def test_strip_needs_no_supports_and_a_bad_one_does(tmp_path, defect, blocks):
    solid_ = slop.load(ROOT / "examples/fastener-strip/strip.stl")
    if defect == "ledge":
        solid_ += block((65, -5, 5), (75, 5, 6))
    if defect == "flat pocket":     # the biggest pocket, lying down with a flat side as its roof
        corner = 6 / 2 / math.cos(math.pi / 6)
        solid_ -= mf.Manifold.cylinder(20, corner, corner, 6).rotate((0, 0, 30)).rotate((0, 90, 0)).translate((50, 2, 5))
    m = solid_.to_mesh()
    trimesh.Trimesh(np.array(m.vert_properties)[:, :3], np.array(m.tri_verts)).export(tmp_path / "strip.stl")
    r = subprocess.run([sys.executable, ROOT / "print_engineer/slice_gate.py", tmp_path / "strip.stl", "--supports", "tree"],
                       capture_output=True, text=True)
    count = int(re.search(r"support feature blocks: (\d+)", r.stdout).group(1))
    assert (count > 0) == blocks, r.stdout
