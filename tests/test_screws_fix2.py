"""Fix round 2 (review-gate r2): sector probes for hole size and wall, a bounded read, access paths, one validate()."""
import json
import time

import manifold3d as mf
import pytest

from print_engineer import check, design, guide, screws
from test_screws import INSERT, NUT, SELF_TAP, block, run_lid, screw_boss, nut_trap, solid
from test_screws_join import HEAD, LONG_NUT, THREAD


def judge(j, head, thread, **row):
    return screws.check_mate(design.cut(head, solid(j["clearance_cutter"])), thread, {**j["mates"][0], **row})


def plates(axis, head_t, thread_t, half=20):
    """Head part and thread part as plain blocks, joint plane at 0, for a screw going down (-z) or along +x."""
    if axis == "-z":
        return block((-half, -half, 0), (half, half, head_t)), block((-half, -half, -thread_t), (half, half, 0))
    return block((-head_t, -half, -half), (0, half, half)), block((0, -half, -half), (thread_t, half, half))


def bore(axis, d, lo, hi):
    """A round bore of diameter d, hi - lo long, going into the thread part."""
    return screws.rod(d, -hi, -lo) if axis == "-z" else mf.Manifold.cylinder(hi - lo, d / 2, d / 2, 64).rotate((0, 90, 0)).translate((lo, 0, 0))


# ---- A: size and wall -------------------------------------------------------------------------------------------------
def test_a_bore_too_big_for_a_self_tap_pilot_fails():
    j = screw_boss.build({**SELF_TAP, "hole_mm": 2.85})
    ok, text, _ = judge(j, HEAD, design.cut(THREAD, bore("-z", 3.10, 0, 5)))
    assert not ok and "pilot hole too big in box.stl" in text, text
    assert judge(j, HEAD, design.cut(THREAD, bore("-z", 2.85, 0, 5)))[0]


def test_a_bore_too_big_for_an_insert_fails():
    j = screw_boss.build({**INSERT, "hole_mm": 4.4, "hole_source": "my strip"})
    for wide in (4.80, 4.55):
        ok, text, _ = judge(j, HEAD, design.cut(THREAD, bore("-z", wide, 0, 6.7)))
        assert not ok and "insert hole too big" in text, (wide, text)
    assert judge(j, HEAD, design.cut(THREAD, bore("-z", 4.4, 0, 6.7)))[0]


@pytest.mark.parametrize("axis", ["-z", "+x"])
@pytest.mark.parametrize("size,clearance,hole,length,head_t", [("M8", "medium", 5, 16, 3), ("M6", "coarse", 3.5, 12, 3)])
def test_a_big_screw_clearance_hole_passes_both_ways_up(axis, size, clearance, hole, length, head_t):
    params = {"head_part": "a", "thread_part": "b", "material": "PLA", "size": size, "method": "self-tap", "hole_mm": hole,
              "hole_source": "my strip", "at": (0, 0, 0), "axis": axis, "screw_length": length, "head_thickness": head_t,
              "boss_height": 20, "clearance": clearance}
    j = screw_boss.build(params)
    a, b = plates(axis, head_t, 20)
    ok, text, _ = screws.check_mate(design.cut(a, solid(j["clearance_cutter"])), design.cut(b, solid(j["cutter"])), j["mates"][0])
    assert ok, text


# ---- B: a bounded read ------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("length", [True, 0, -1, float("nan"), float("inf"), "8", 301])
def test_screw_length_must_be_a_number_to_300(length):
    j = screw_boss.build(SELF_TAP)
    ok, text, _ = judge(j, HEAD, design.cut(THREAD, solid(j["cutter"])), screw_length=length)
    assert not ok and "screw_length must be a number over 0 and at most 300 mm" in text, text
    assert "screw_length must be" in screws.validate({**j["mates"][0], "screw_length": length})


def test_a_part_100000_mm_long_is_read_locally():
    j = screw_boss.build(SELF_TAP)
    far = 100000
    head = HEAD + block((-10, -10, far), (10, 10, far + 3))
    thread = THREAD + block((-10, -10, -far - 3), (10, 10, -far))
    head = design.cut(head, solid(j["clearance_cutter"]), screws.rod(6.0, far - 1, far + 4))   # head-sized: the far plate sits on the head's way in
    thread = design.cut(thread, solid(j["cutter"]), screws.rod(1.8, -far - 4, -far + 1))
    start = time.time()
    ok, text, _ = screws.check_mate(head, thread, j["mates"][0])
    assert ok, text
    assert time.time() - start < 10


# ---- C: the way in ----------------------------------------------------------------------------------------------------
def sealed(head):
    """Close a head part's cavity: four side walls and a roof 20 mm above."""
    walls = [block((-10, -10, 3), (10, -9, 23)), block((-10, 9, 3), (10, 10, 23)),
             block((-10, -10, 3), (-9, 10, 23)), block((9, -10, 3), (10, 10, 23))]
    return head + block((-10, -10, 20), (10, 10, 23)) + walls[0] + walls[1] + walls[2] + walls[3]


def test_a_screw_inside_a_sealed_head_part_fails_until_the_roof_is_cut():
    j = screw_boss.build(SELF_TAP)
    thread = design.cut(THREAD, solid(j["cutter"]))
    ok, text, _ = judge(j, sealed(HEAD), thread)
    assert not ok and "no way in for the screw: lid.stl has no 5.5 mm path for the M3 head" in text, text
    access = mf.Manifold.cylinder(6, 3, 3, 64).translate((0, 0, 19))
    ok, text, _ = screws.check_mate(design.cut(sealed(HEAD), solid(j["clearance_cutter"]), access), thread, j["mates"][0])
    assert ok, text


def test_a_nut_pocket_with_a_closed_cavity_above_it_fails():
    j = nut_trap.build(LONG_NUT)
    thread = THREAD + block((-10, -10, -22), (10, 10, -20))           # a roof over the pocket, no hole
    ok, text, _ = screws.check_mate(design.cut(HEAD, solid(j["clearance_cutter"])), design.cut(thread, solid(j["cutter"])), j["mates"][0])
    assert not ok and "no way in for the nut" in text and "is narrower than the 5.6 mm pocket above it" in text, text


# ---- D: the guide uses the check's predicate ---------------------------------------------------------------------------
@pytest.mark.parametrize("length", [True, 0, -1, float("nan"), "8", 301])
def test_the_guide_skips_what_check_fails(tmp_path, length):
    run_lid(tmp_path)
    mates = json.loads((tmp_path / "mates.json").read_text())
    for m in mates:
        m["screw_length"] = length
    (tmp_path / "mates.json").write_text(json.dumps(mates))
    assert check.run(str(tmp_path))["status"] == "FAIL"
    last = guide.plan(str(tmp_path))[-1]
    assert not any("screw" in c for c in last["consumables"]) and any("left out of the hardware list" in n for n in last["notes"]), last


# ---- fix round 3 (review-gate r3) ---------------------------------------------------------------------------------------
def test_r3_a_3_00_bore_for_a_2_85_pilot_fails():
    j = screw_boss.build({**SELF_TAP, "hole_mm": 2.85})
    ok, text, _ = judge(j, HEAD, design.cut(THREAD, bore("-z", 3.00, 0, 5)))
    assert not ok and "pilot hole too big" in text, text


def test_r3_a_self_tap_hole_that_leaves_no_thread_to_cut_is_refused():
    m = {**screw_boss.build(SELF_TAP)["mates"][0], "size": "M2", "hole_mm": 1.9}     # 0.95 x 2 + 0.1 error = 2.0: nothing to cut
    assert "leaves the M2 thread under 0.02 mm to cut" in screws.validate(m)
    assert screws.validate({**m, "hole_mm": 1.85}) is None


def test_r3_an_insert_hole_at_the_insert_outside_size_is_refused():
    m = {**screw_boss.build(INSERT)["mates"][0], "hole_mm": 4.6, "hole_source": "my strip"}
    assert "outside 3.5 to 4.4 mm" in screws.validate(m)


def test_r3_a_shaft_sized_roof_hole_is_no_way_in_for_the_head():
    j = screw_boss.build(SELF_TAP)
    thread = design.cut(THREAD, solid(j["cutter"]))
    narrow = screws.rod(3.4, 15, 25)
    ok, text, _ = screws.check_mate(design.cut(sealed(HEAD), solid(j["clearance_cutter"]), narrow), thread, j["mates"][0])
    assert not ok and "no 5.5 mm path for the M3 head" in text, text


def test_r3_a_nut_entry_narrower_than_its_pocket_fails():
    j = nut_trap.build(LONG_NUT)
    thread = design.cut(THREAD + block((-10, -10, -22), (10, 10, -20)), screws.hexprism(5.56, -23, -19))
    ok, text, _ = screws.check_mate(design.cut(HEAD, solid(j["clearance_cutter"])), design.cut(thread, solid(j["cutter"])), j["mates"][0])
    assert not ok and "narrower than the" in text, text


def test_r3_a_half_mm_insert_boss_wall_fails():
    j = screw_boss.build(INSERT)
    boss = design.cut(screws.rod(5.0, -10, 0), solid(j["cutter"]))
    ok, text, _ = judge(j, HEAD, boss)
    assert not ok and "has a wall under 0.8 mm" in text, text


def test_r3_a_huge_integer_hole_size_is_one_error_not_a_crash():
    m = {**screw_boss.build(SELF_TAP)["mates"][0], "hole_mm": 10 ** 310}
    assert isinstance(screws.validate(m), str)


# ---- 0.4.0 release review: an insert screw that is too long -------------------------------------------------------------
def test_rel_an_insert_screw_longer_than_its_part_or_hole_fails():
    j = screw_boss.build(INSERT)
    thin = design.cut(block((-20, -20, -6.7), (20, 20, 0)), screws.rod(4.0, -7, 1))             # through hole, 6.7 mm part
    ok, text, _ = judge(j, HEAD, thin, screw_length=40)
    assert not ok and "it comes out" in text, text
    deep = design.cut(block((-20, -20, -20), (20, 20, 0)), screws.rod(4.0, -10, 1))             # blind hole 10 mm in a 20 mm part
    ok, text, _ = judge(j, HEAD, deep, screw_length=16)
    assert not ok and "its hole ends sooner" in text, text
    ok, text, _ = judge(j, HEAD, deep, screw_length=10)
    assert ok, text
