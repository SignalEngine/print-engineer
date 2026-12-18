"""Fix round 1 (review-gate r1): the screw check reads the join LOCALLY, and no typed number or field is trusted unchecked."""
import json
import subprocess
import sys

import manifold3d as mf
import pytest

from print_engineer import check, design, guide, screws
from test_screws import BASE, INSERT, NUT, ROOT, SELF_TAP, block, lid_example, nut_trap, run_lid, screw_boss, solid

LONG_NUT = {**NUT, "screw_length": 16}


def judge(build, params, a, b, move=(0, 0, 0), **mate):
    """Cut both parts with the library's cutters, then move the head part (world axes) and judge."""
    j = build(params)
    row = {**j["mates"][0], **mate}
    return screws.check_mate(design.cut(a, solid(j["clearance_cutter"])).translate(move), design.cut(b, solid(j["cutter"])),
                             {k: v for k, v in row.items() if v is not None})


HEAD, THREAD = block((-10, -10, 0), (10, 10, 3)), block((-10, -10, -12), (10, 10, 0))


def down(build, params, **mate):
    return judge(build, params, HEAD, THREAD, **mate)


# ---- A: the join is read at the screw ---------------------------------------------------------------------------------
@pytest.mark.parametrize("build,params,mate,words", [
    (screw_boss.build, SELF_TAP, {"screw_length": 3.1, "load_n": 66}, "thread engagement"),
    (screw_boss.build, SELF_TAP, {"screw_length": 60}, "screw comes out of"),
    (screw_boss.build, INSERT, {"screw_length": 1}, "screw reaches"),
    (screw_boss.build, INSERT, {"screw_length": 60}, "screw goes"),
    (nut_trap.build, NUT, {"screw_length": 8}, "screw 8 mm ends"),
], ids=["tap-short", "tap-long", "insert-short", "insert-long", "nut-short"])
def test_a_screw_that_does_not_join_fails(build, params, mate, words):
    ok, text, _ = down(build, params, **mate)
    assert not ok and words in text, text


def test_the_nut_join_that_is_possible_passes():
    ok, text, _ = down(nut_trap.build, LONG_NUT)
    assert ok, text


@pytest.mark.parametrize("build,params", [(screw_boss.build, SELF_TAP), (screw_boss.build, INSERT), (nut_trap.build, LONG_NUT)])
def test_parts_that_do_not_meet_fail(build, params):
    ok, text, _ = down(build, params, move=(0, 0, 10))              # the lid floats 10 mm above the box
    assert not ok and "do not meet at the screw (gap 10 mm)" in text, text
    for far in (30, -30):    # 30 mm away is past the screw's reach, on the wrong side too: check.run turns this into a FAIL line
        with pytest.raises(ValueError, match="no material round the screw axis"):
            down(build, params, move=(0, 0, far))


@pytest.mark.parametrize("build,params", [(screw_boss.build, SELF_TAP), (screw_boss.build, INSERT), (nut_trap.build, LONG_NUT)])
def test_a_missing_screw_length_fails_without_a_traceback(build, params):
    j = build(params)
    row = {k: v for k, v in j["mates"][0].items() if k != "screw_length"}
    ok, text, _ = screws.check_mate(design.cut(HEAD, solid(j["clearance_cutter"])), design.cut(THREAD, solid(j["cutter"])), row)
    assert not ok and text.startswith("screw_length missing"), text


def test_a_hollow_head_part_reads_its_wall_at_the_joint():
    head = HEAD + block((-10, -10, 20), (10, 10, 23))                # a top wall 20 mm higher (world; the screw goes down)
    j = screw_boss.build(SELF_TAP)
    access = mf.Manifold.cylinder(6, 3, 3, 64).translate((0, 0, 19))
    ok, text, _ = screws.check_mate(design.cut(head, solid(j["clearance_cutter"]), access), design.cut(THREAD, solid(j["cutter"])),
                                    j["mates"][0])
    assert ok, text


def test_a_nut_pocket_in_a_flange_with_a_floor_below_passes():
    thread = THREAD + block((-10, -10, -22), (10, 10, -20))          # a floor 8 mm below the flange's far face
    j = nut_trap.build(LONG_NUT)
    below = mf.Manifold.cylinder(6, 3.4, 3.4, 64).translate((0, 0, -23))      # wide enough for the nut to go through
    ok, text, _ = screws.check_mate(design.cut(HEAD, solid(j["clearance_cutter"])), design.cut(thread, solid(j["cutter"]), below),
                                    j["mates"][0])
    assert ok, text


def test_lid_floating_above_the_box_fails(tmp_path):
    lid_example().draw(tmp_path)
    import trimesh
    lid = trimesh.load(tmp_path / "lid.stl")
    lid.apply_translation((0, 0, 20))
    lid.export(tmp_path / "lid.stl")
    r = check.run(str(tmp_path))
    assert r["status"] == "FAIL" and all(c["status"] == "FAIL" for c in r["checks"]), r["checks"]


@pytest.mark.parametrize("length", [1, 60])
def test_lid_with_a_wrong_screw_length_fails(tmp_path, length):
    lid_example().draw(tmp_path)
    mates = json.loads((tmp_path / "mates.json").read_text())
    for m in mates:
        m["screw_length"] = length
    (tmp_path / "mates.json").write_text(json.dumps(mates))
    assert check.run(str(tmp_path))["status"] == "FAIL"


# ---- B: hole shape and wall ---------------------------------------------------------------------------------------------
def wall_text(ok_text):
    return "wall under 0.8 mm" in ok_text or "too big" in ok_text or "too small" in ok_text


def test_a_round_hole_where_the_nut_goes_fails():
    j = nut_trap.build(LONG_NUT)
    thread = design.cut(THREAD, screws.rod(3.4, -13, 1), screws.rod(5.6, -3, 1))      # pocket 3 deep, round, 5.6 across
    ok, text, _ = screws.check_mate(design.cut(HEAD, solid(j["clearance_cutter"])), thread, j["mates"][0])
    assert not ok and "nut pocket" in text, text


def test_an_insert_in_two_mm_of_plastic_fails():
    thin = block((-10, -10, -2), (10, 10, 0))
    j = screw_boss.build(INSERT)
    ok, text, _ = screws.check_mate(design.cut(HEAD, solid(j["clearance_cutter"])), design.cut(thin, solid(j["cutter"])), j["mates"][0])
    assert not ok and wall_text(text), text


def test_a_stepped_insert_hole_fails():
    j = screw_boss.build(INSERT)
    stepped = design.cut(THREAD, screws.rod(4.0, -0.5, 0.1), screws.rod(9, -6.7, -0.5))
    ok, text, _ = screws.check_mate(design.cut(HEAD, solid(j["clearance_cutter"])), stepped, j["mates"][0])
    assert not ok and "wall under 0.8 mm" in text, text


def test_a_thin_boss_wall_and_a_slot_fail():
    j = screw_boss.build(INSERT)
    thin = design.cut(screws.rod(4.2, -10, 0), solid(j["cutter"]))
    ok, text, _ = screws.check_mate(design.cut(HEAD, solid(j["clearance_cutter"])), thin, j["mates"][0])
    assert not ok and "wall under 0.8 mm" in text, text
    slot = mf.Manifold.cube((3.4, 16, 4), True).translate((0, 0, 1.5))
    ok, text, _ = screws.check_mate(design.cut(HEAD, slot), design.cut(THREAD, solid(j["cutter"])), j["mates"][0])
    assert not ok and "clearance hole" in text, text


@pytest.mark.parametrize("build,params,words", [
    (screw_boss.build, {**INSERT, "boss_height": 2}, "boss_height"),
    (nut_trap.build, {**LONG_NUT, "pocket_depth_mm": 2.0, "pocket_depth_source": "strip"}, "pocket_depth"),
    (nut_trap.build, {**LONG_NUT, "pocket_mm": 3.4}, "pocket_mm"),
])
def test_typed_numbers_out_of_range_are_refused_by_the_builders(build, params, words):
    with pytest.raises(ValueError) as e:
        build(params)
    assert words in str(e.value) and "\n" not in str(e.value)


def test_a_pocket_not_wider_than_its_clearance_hole_or_too_shallow_fails_the_check():
    j = nut_trap.build(LONG_NUT)
    for change in ({"pocket_mm": 3.3}, {"pocket_depth_mm": 2.0, "pocket_depth_source": "strip"}):
        ok, text, _ = screws.check_mate(design.cut(HEAD, solid(j["clearance_cutter"])), design.cut(THREAD, solid(j["cutter"])),
                                        {**j["mates"][0], **change})
        assert not ok, change


# ---- C: a malformed mate is a FAIL line, never a traceback --------------------------------------------------------------
@pytest.mark.parametrize("kind,style", [("screw", "insert"), ("glue", "insert"), ("glue", "screw")])
def test_a_mate_with_a_list_for_a_part_name_is_a_fail_line(tmp_path, kind, style):
    run_lid(tmp_path)
    mates = json.loads((tmp_path / "mates.json").read_text())
    mates[0]["a"] = ["lid.stl"]
    mates[0]["kind"] = kind
    (tmp_path / "mates.json").write_text(json.dumps(mates))
    (tmp_path / "print-engineer.json").write_text(json.dumps({"join": style, "around": []}))
    r = check.run(str(tmp_path))
    assert r["status"] == "FAIL" and r["checks"][0]["name"].startswith("mate 0")


def test_the_guide_does_not_crash_on_a_screw_mate_without_screw_length(tmp_path):
    run_lid(tmp_path)
    mates = json.loads((tmp_path / "mates.json").read_text())
    del mates[0]["screw_length"]
    (tmp_path / "mates.json").write_text(json.dumps(mates))
    assert check.run(str(tmp_path))["checks"][0]["status"] == "FAIL"
    guide.plan(str(tmp_path))


# ---- D, E ---------------------------------------------------------------------------------------------------------------
def test_the_strip_design_makes_its_out_folder(tmp_path):
    out = tmp_path / "new" / "dir"
    r = subprocess.run([sys.executable, str(ROOT / "examples/fastener-strip/design.py"), str(out)], capture_output=True, text=True)
    assert r.returncode == 0 and (out / "strip.stl").exists(), r.stderr


def test_the_guide_counts_the_screws_and_the_inserts(tmp_path):
    run_lid(tmp_path)
    assert guide.plan(str(tmp_path))[-1]["consumables"] == ["4 x M3 x 8 screw", "4 x cnck-m3x5.7 insert"]


# ---- brain ruling: self-tap hole range, nut pocket wider than the clearance hole ----------------------------------------
@pytest.mark.parametrize("hole,ok", [(1.5, True), (1.8, True), (2.85, True), (3.4, False), (9, False), (1.4, False)])
def test_self_tap_hole_range(hole, ok):
    params = {**SELF_TAP, "hole_mm": hole}
    if not ok:
        with pytest.raises(ValueError, match="self-tap hole_mm"):
            screw_boss.build(params)
    j = screw_boss.build({**SELF_TAP, "hole_mm": hole if ok else 1.8})     # cut the hole the row names, so only the range is tested
    row = {**j["mates"][0], "hole_mm": hole}
    got, text, _ = screws.check_mate(design.cut(HEAD, solid(j["clearance_cutter"])), design.cut(THREAD, solid(j["cutter"])), row)
    assert got == ok and ("outside" in text) == (not ok), text


def test_a_nut_pocket_must_be_over_half_a_mm_wider_than_the_clearance_hole():
    with pytest.raises(ValueError, match="pocket_mm"):
        nut_trap.build({**LONG_NUT, "pocket_mm": 3.9})
    j = nut_trap.build(LONG_NUT)
    ok, text, _ = screws.check_mate(design.cut(HEAD, solid(j["clearance_cutter"])), design.cut(THREAD, solid(j["cutter"])),
                                    {**j["mates"][0], "pocket_mm": 3.9})
    assert not ok and "wider than the clearance hole" in text
