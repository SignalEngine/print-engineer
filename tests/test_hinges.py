"""assembly.json "hinges": the refusals, and sweep.py's turn check with a good control and a seeded defect each."""
import json, math

import manifold3d as mf
import pytest
import trimesh

from print_engineer import design, hold, sweep
from tests.test_eng import assembly, box, cli, parts

# base: z -4..0 with its top under the flap. flap: 30 mm long, hinged along y at x=0, z=0; sign -1 lifts it.
HINGE = {"on": "body.stl", "point": [0, 10, 0], "axis": "y", "sign": -1, "limit": 100}
STOP = dict(stop=box(10, 14, 0, 20, 8, 12))


def flap(extra=(), hinge=HINGE, steps=None, **options):
    meshes = dict(body=box(0, 40, 0, 20, -4, 0), flap=box(0, 30, 0, 20, 0, 2))
    meshes.update(extra)
    d = parts(**meshes)
    names = [f"{n}.stl" for n in meshes]
    assembly(d, steps or [names[:1], names[1:]], fixed=["body.stl"], hinges={"flap.stl": hinge}, **options)
    return d


def turned(d, checks=()):
    rows = sweep.run(d, checks)
    assert [r for r in rows if "at_deg" in r] == rows[-1:], rows
    return rows[-1]


def test_rotation_is_right_handed():
    # the fixtures below rely on it: +y by 90 degrees takes +x to -z
    low, high = mf.Manifold.cube([1, 0.1, 0.1]).rotate([0, 90, 0]).bounding_box()[2::3]
    assert (round(low, 6), round(high, 6)) == (-1, 0)


def test_a_flap_that_clears_passes():
    r = turned(flap())
    assert (r["status"], r["part"], r["at_mm"], r["at_deg"], r["why"]) == ("PASS", "flap.stl (hinge)", None, None, "")


def test_a_block_in_the_path_is_a_jam_that_names_it_and_the_angle():
    r = turned(flap(STOP))
    assert r["status"] == "FAIL" and "flap.stl into stop.stl, outside every flex box" in r["why"], r
    # flap top face reaches the block's corner (14, 8) at atan(8/14) - atan(2/16) = 22.6 deg
    assert 22.6 <= float(r["why"].split("jams at ")[1].split(" deg")[0]) <= 23.2, r


def test_the_wrong_sign_drives_the_flap_into_the_base():
    r = turned(flap(hinge=dict(HINGE, sign=1)))
    assert r["status"] == "FAIL" and "flap.stl into body.stl" in r["why"], r


def test_the_end_stop_at_the_limit_is_not_a_jam():
    # the flap's back reaches x = -2 at exactly 90 deg; the wall stands 0.003 mm into that
    wall = dict(wall=box(-4, -1.997, 0, 20, 10, 20))
    assert turned(flap(wall, hinge=dict(HINGE, limit=90)))["status"] == "PASS"
    r = turned(flap(wall, hinge=dict(HINGE, limit=91)))
    assert r["status"] == "FAIL" and "into wall.stl" in r["why"], r


def latch(part, low, high, thickness, length, more={"bend_axis": "x"}):
    """A post and nub the flap's tip has to pass, with one flex entry on `part`."""
    body = trimesh.boolean.union([box(0, 40, 0, 20, -4, 0), box(31, 33, 0, 20, -4, 4), box(29.5, 31.5, 0, 20, 2.2, 3)])
    flex = [{"part": part, "box": [low, high], "length_mm": length, "thickness_mm": thickness, "width_mm": 5,
             "material": "PLA", "layers": "along", "repeated": False, **more}]
    return flap(dict(body=body), flex=flex)


@pytest.mark.parametrize(("part", "low", "high"), [
    ("body.stl", [29, -1, 2], [31.5, 21, 3.5]),
    # a box on the hinged part is in the closed position: up there the overlap reaches z 3, above this box
    ("flap.stl", [28, -1, -1], [31, 21, 2.1]),
    ("flap.stl", [28, -1, -1], [30, 21, 2.1]),      # flush with the flap's own tip
])
def test_a_latch_inside_a_flex_box_is_judged_by_its_strain(part, low, high):
    r = turned(latch(part, low, high, thickness=1, length=30))
    assert r["status"] == "PASS" and r["at_mm"] is None and 0 < r["at_deg"] < 15 and 0.2 < r["depth_mm"] < 1, r
    r = turned(latch(part, low, high, thickness=2, length=4))
    assert r["status"] == "FAIL" and f"over its strain limit at {r['at_deg']} deg" in r["why"], r


def test_a_latch_a_hinge_bends_needs_its_bend_axis():
    r, = sweep.run(latch("body.stl", [29, -1, 2], [31.5, 21, 3.5], thickness=1, length=30, more={}))
    assert r["status"] == "FAIL" and "flex on body.stl: a hinge bends it, give its \"bend_axis\"" in r["why"], r


def test_check_prints_the_worst_angle_in_degrees():
    d = latch("body.stl", [29, -1, 2], [31.5, 21, 3.5], thickness=1, length=30)
    with open(f"{d}/mates.json", "w") as f:
        json.dump([], f)
    out = cli(d)[1]
    line = next(line for line in out.splitlines() if "sweep flap.stl (hinge)" in line)
    assert "worst_at=" in line and "deg range=0-100deg depth=" in line, line


def test_a_glued_knob_turns_with_the_flap_and_can_jam():
    extra = dict(knob=box(10, 14, 20, 26, 0, 2), stop=box(10, 14, 22, 24, 8, 12))
    assert turned(flap(extra))["status"] == "PASS"       # not glued: the knob stays, nothing reaches the block
    r = turned(flap(extra, glued=[["knob.stl", "flap.stl"]]))
    assert r["part"] == "flap.stl+knob.stl (hinge)" and r["status"] == "FAIL" and "knob.stl into stop.stl" in r["why"], r


def _screw(a, b, kind="screw", at=(0, 5, 0), axis="+y"):
    """A passing mate result; the default place is on the hinge line."""
    return {"kind": kind, "status": "PASS", "a": f"{a}.stl", "b": f"{b}.stl", "at": list(at), "axis": axis}


def test_a_passing_snap_does_not_stop_the_turn():
    snap = [{"kind": "snap", "status": "PASS", "a": "flap.stl", "b": "body.stl"}]
    assert turned(flap(), snap)["status"] == "PASS"
    d = flap(dict(label=box(50, 55, 0, 5, 0, 5)))
    clip = [{"kind": "snap", "status": "PASS", "a": "label.stl", "b": "flap.stl"}]
    rows = sweep.run(d, clip)
    assert [(r["part"], r["status"]) for r in rows] == [("flap.stl (hinge)", "PASS"), ("flap.stl (hinge)", "NOTE")]
    assert "label.stl is clipped to flap.stl" in rows[-1]["why"] and "a passing `glue` mate" in rows[-1]["why"]
    solids, _, a, _ = hold._read(d)
    assert sweep.bodies(list(solids), a, clip)["label.stl"] == {"label.stl"} and a["snaps"] == []


@pytest.mark.parametrize(("lid", "words"), [
    ([], "glued or snapped to flap.stl, which turns"),
    ([_screw("flap", "body", "snap")], "glued or snapped to the fixed body"),
    ([_screw("flap", "body")], "glued or snapped to the fixed body"),       # the pivot
])
def test_a_slider_may_not_borrow_its_stop_from_a_part_that_turns(lid, words):
    extra = dict(knob=box(10, 14, 20, 26, 0, 2), slider=box(50, 55, 0, 5, 0, 5))
    d = flap(extra, glued=[["knob.stl", "flap.stl"]], motion={"slider.stl": {"axis": "x", "travel": 3}})
    for part in ("flap", "knob"):
        r, = sweep.run(d, [*lid, _screw("slider", part, "snap")])
        assert r["status"] == "FAIL" and "slider.stl: a moving part is " + words in r["why"], r


def test_a_screwed_knob_turns_with_the_flap_and_can_jam():
    extra = dict(knob=box(10, 14, 20, 26, 0, 2), stop=box(10, 14, 22, 24, 8, 12))
    r = turned(flap(extra), [_screw("knob", "flap")])
    assert r["part"] == "flap.stl+knob.stl (hinge)" and r["status"] == "FAIL" and "knob.stl into stop.stl" in r["why"], r


def test_a_screw_to_the_part_it_turns_on_is_the_pivot():
    rows = sweep.run(flap(), [_screw("flap", "body")])
    assert [r["status"] for r in rows] == ["PASS", "NOTE"] and "read as the pivot" in rows[1]["why"], rows


def test_a_pivot_screw_through_a_glued_ear_is_the_pivot():
    extra = dict(ear=box(-2, 2, 20, 22, 0, 2), post=box(-2, 2, 22, 24, -4, 2))
    glued = [["ear.stl", "flap.stl"], ["post.stl", "body.stl"]]
    for pair in (("ear", "post"), ("post", "ear"), ("ear", "body"), ("flap", "post")):
        rows = sweep.run(flap(extra, glued=glued), [_screw(*pair)])
        assert [r["status"] for r in rows] == ["PASS", "NOTE"] and "read as the pivot" in rows[1]["why"], (pair, rows)
    r, = sweep.run(flap(extra, glued=glued), [_screw("ear", "post", at=(1, 21, 0), axis="-z")])
    assert r["status"] == "FAIL" and "joined to" in r["why"], r
    r, = sweep.run(flap(extra, glued=[["ear.stl", "flap.stl"], ["ear.stl", "body.stl"]]), [_screw("ear", "body")])
    assert r["status"] == "FAIL", r


@pytest.mark.parametrize(("at", "axis"), [
    ((25, 10, 2), "-z"),            # through the flap into the base: screwed shut
    ((0, 10, 0), "-z"),             # over the line, but across it
    ((0.2, 10, 0), "+y"), ((0, 10, -0.2), "-y"),        # along it, but beside it
])
def test_a_screw_off_the_hinge_line_holds_it_shut(at, axis):
    r, = sweep.run(flap(), [_screw("flap", "body", at=at, axis=axis)])
    assert r["status"] == "FAIL" and "flap.stl: hinged, but joined to body.stl" in r["why"], r


def test_a_pivot_screw_beside_one_off_the_line_holds_it_shut():
    r, = sweep.run(flap(), [_screw("flap", "body"), _screw("body", "flap", at=(25, 10, 2), axis="-z")])
    assert r["status"] == "FAIL" and "joined to body.stl" in r["why"], r


def test_a_pivot_screw_through_a_screwed_on_ear_is_the_pivot():
    extra = dict(ear=box(-2, 2, 20, 22, 0, 2), post=box(-2, 2, 22, 24, -4, 2))
    fixing = [_screw("ear", "flap", at=(1, 21, 1), axis="-z"), _screw("post", "body", at=(1, 23, -3), axis="-z")]
    r, note = sweep.run(flap(extra), [*fixing, _screw("ear", "post")])
    assert r["status"] == "PASS" and r["part"] == "ear.stl+flap.stl (hinge)" and "read as the pivot" in note["why"], r
    r, = sweep.run(flap(extra), [*fixing, _screw("ear", "post", at=(1, 21, 0), axis="-z")])
    assert r["status"] == "FAIL" and "joined to" in r["why"], r


def test_a_pivot_screw_through_a_clipped_on_post_or_ear_is_the_pivot():
    knob = dict(knob=box(10, 14, 20, 26, 0, 2))
    glued = [["knob.stl", "flap.stl"]]
    # the post stays with the base, so the knob glued to the flap swings into it
    d = flap(dict(knob, post=box(10, 14, 22, 24, 8, 12)), glued=glued)
    r, note = sweep.run(d, [_screw("post", "body", "snap"), _screw("flap", "post")])
    assert r["part"] == "flap.stl+knob.stl (hinge)" and r["status"] == "FAIL" and "knob.stl into post.stl" in r["why"], r
    assert "flap.stl is screwed to post.stl on the hinge line" in note["why"], note
    # an ear clipped to the flap is never turned silently: the note says so
    d = flap(dict(knob, ear=box(-2, 2, 20, 22, 0, 2)), glued=glued)
    rows = sweep.run(d, [_screw("ear", "flap", "snap"), _screw("ear", "body")])
    assert [r["status"] for r in rows] == ["PASS", "NOTE", "NOTE"], rows
    assert any("ear.stl is clipped to flap.stl but not turned" in r["why"] for r in rows), rows


def test_a_latch_or_a_label_on_both_sides_does_not_hide_the_pivot():
    label = dict(label=box(50, 55, 0, 5, 0, 5))
    both = [_screw("label", "flap", "snap"), _screw("label", "body", "snap")]
    for clips in ([_screw("flap", "body", "snap")], both):
        rows = sweep.run(flap(label), [*clips, _screw("flap", "body")])
        assert rows[0]["status"] == "PASS" and "read as the pivot" in rows[1]["why"], rows
    # a screw on the line into a part clipped to both sides: nothing says which side it stays with
    r, = sweep.run(flap(label), [*both, _screw("flap", "label")])
    assert r["status"] == "FAIL" and "clipped to both sides of the hinge" in r["why"], r


def test_a_clipped_and_screwed_knob_still_turns_with_the_flap():
    extra = dict(knob=box(10, 14, 20, 26, 0, 2), stop=box(10, 14, 22, 24, 8, 12))
    r = turned(flap(extra), [_screw("knob", "flap", "snap"), _screw("knob", "flap")])
    assert r["status"] == "FAIL" and "knob.stl into stop.stl" in r["why"], r


def test_a_glue_mate_without_a_glued_row_still_glues_the_lid_shut():
    d = flap(dict(knob=box(10, 14, 20, 26, 0, 2)), glued=[["knob.stl", "flap.stl"]])
    r, = sweep.run(d, [_screw("knob", "flap", "glue"), _screw("knob", "body", "glue")])
    assert r["status"] == "FAIL" and "flap.stl: hinged, but joined to body.stl" in r["why"], r


def test_a_glue_mate_to_a_turning_part_needs_its_glued_row():
    extra = dict(knob=box(10, 14, 20, 26, 0, 2), stop=box(10, 14, 22, 24, 8, 12))
    glue = [_screw("knob", "flap", "glue")]
    r, = sweep.run(flap(extra), glue)
    assert r["status"] == "FAIL" and "no `glued` row" in r["why"], r
    r = turned(flap(extra, glued=[["knob.stl", "flap.stl"]]), glue)
    assert r["status"] == "FAIL" and "knob.stl into stop.stl" in r["why"], r


@pytest.mark.parametrize(("kind", "words"), [("press", "pressed onto"), ("print-in-place", "linked to"), ("pivot-hold", "linked to")])
def test_a_part_held_on_the_flap_some_other_way_is_a_note(kind, words):
    d = flap(dict(knob=box(10, 14, 20, 26, 0, 2)))
    note = [r["why"] for r in sweep.run(d, [_screw("knob", "flap", kind)]) if r["status"] == "NOTE"]
    assert len(note) == 1 and f"knob.stl is {words} flap.stl but not turned with it" in note[0], note
    assert len(sweep.run(d, [_screw("body", "flap", kind)])) == 1       # a latch to the hinge's own body


def test_the_pivot_of_one_hinge_may_not_hold_another_one_shut():
    d = flap(dict(lid2=box(0, 20, 30, 40, 0, 2), label=box(50, 55, 0, 5, 0, 5)))
    a = json.load(open(f"{d}/assembly.json"))
    a["hinges"]["lid2.stl"] = dict(HINGE, point=[0, 30, 10])
    json.dump(a, open(f"{d}/assembly.json", "w"))
    clips = [_screw("label", "flap", "snap"), _screw("label", "lid2", "snap")]
    r, = sweep.run(d, clips + [_screw("lid2", "body")])
    assert r["status"] == "FAIL" and "lid2.stl: hinged, but the screw between" in r["why"], r
    assert [x["status"] for x in sweep.run(d, clips + [_screw("flap", "body")]) if x["status"] != "NOTE"] == ["PASS", "PASS"]


def test_a_clip_on_a_glued_knob_does_not_lock_the_flap():
    extra = dict(knob=box(10, 14, 20, 26, 0, 2), label=box(50, 55, 0, 5, 0, 5))
    d = flap(extra, glued=[["knob.stl", "flap.stl"]])
    rows = sweep.run(d, [_screw("knob", "body", "snap"), _screw("knob", "label", "snap")])
    assert [(r["part"], r["status"]) for r in rows] == [
        ("flap.stl+knob.stl (hinge)", "PASS"), ("flap.stl+knob.stl (hinge)", "NOTE")], rows


@pytest.mark.parametrize(("mates", "words"), [
    ([_screw("flap", "knob"), _screw("knob", "body")], "flap.stl: hinged, but joined to body.stl"),
    ([_screw("flap", "slider")], "flap.stl: hinged, but joined to slider.stl"),
    ([_screw("body", "slider")], "which is joined to a moving part: slider.stl"),
    ([_screw("body", "slider", "snap")], "which is joined to a moving part: slider.stl"),
])
def test_a_screw_or_snap_that_clashes_with_a_hinge_fails(mates, words):
    extra = dict(knob=box(10, 14, 20, 26, 0, 2), slider=box(50, 55, 0, 5, 0, 5))
    rows = sweep.run(flap(extra, motion={"slider.stl": {"axis": "x", "travel": 3}}), mates)
    assert len(rows) == 1 and rows[0]["status"] == "FAIL" and words in rows[0]["why"], rows


def test_a_folder_without_hinges_has_the_same_rows():
    d = parts(body=box(0, 40, 0, 20, -4, 0), slider=box(0, 5, 0, 5, 0, 5))
    assembly(d, [["body.stl"], ["slider.stl"]], fixed=["body.stl"], motion={"slider.stl": {"axis": "x", "travel": 3}})
    before = sweep.run(d)
    assembly(d, [["body.stl"], ["slider.stl"]], fixed=["body.stl"], motion={"slider.stl": {"axis": "x", "travel": 3}},
             hinges={})
    assert sweep.run(d) == before and "at_deg" not in before[0]


def _refuses(words, hinges, glued=(), extra=(), **rest):
    meshes = dict(body=box(0, 40, 0, 20, -4, 0), flap=box(0, 30, 0, 20, 0, 2), other=box(50, 55, 0, 5, 0, 5),
                  knob=box(10, 14, 20, 26, 0, 2))
    d = parts(**meshes)
    rest.setdefault("fixed", ["body.stl"])
    assembly(d, [["body.stl"], ["flap.stl", "other.stl", "knob.stl", *extra]], hinges=hinges, glued=list(glued), **rest)
    with pytest.raises(ValueError) as e:
        hold._read(d)
    assert words in str(e.value) and "\n" not in str(e.value), str(e.value)


@pytest.mark.parametrize(("change", "words"), [
    ({"extra": 1}, "exactly the keys"),
    ({"limit": None}, "hinge limit"),
    ({"limit": 0}, "hinge limit"),
    ({"limit": 361}, "hinge limit"),
    ({"limit": True}, "hinge limit"),
    ({"point": [0, 0]}, "hinge point"),
    ({"point": [0, 0, True]}, "hinge point"),
    ({"point": [0, 0, math.nan]}, "hinge point"),
    ({"point": [1e9, 10, 0]}, "more than 300 mm from the part"),
    ({"point": [0, 10, -301]}, "more than 300 mm from the part"),
    ({"axis": "w"}, "hinge axis"),
    ({"sign": 0}, "hinge sign"),
    ({"sign": True}, "hinge sign"),
    ({"on": "gone.stl"}, "never added in steps"),
    ({"on": "flap.stl"}, "hinged on itself"),
])
def test_a_bad_hinge_is_refused(change, words):
    _refuses(words, {"flap.stl": dict(HINGE, **change)})


def test_a_hinge_without_a_key_and_a_list_are_refused():
    _refuses("exactly the keys", {"flap.stl": {k: v for k, v in HINGE.items() if k != "on"}})
    _refuses("hinges is an object", [])
    _refuses("never added in steps", {"gone.stl": HINGE})


@pytest.mark.parametrize(("options", "words"), [
    ({"fixed": ["body.stl", "flap.stl"]}, "also be fixed or in motion"),
    ({"motion": {"flap.stl": {"axis": "x", "travel": 1}}}, "also be fixed or in motion"),
    ({"motion": {"body.stl": {"axis": "x", "travel": 1}}, "fixed": ["other.stl"]}, "itself hinged or in motion"),
    ({"glued": [["flap.stl", "body.stl"]]}, "glued to body.stl"),
    ({"glued": [["flap.stl", "knob.stl"], ["knob.stl", "body.stl"]]}, "glued to body.stl"),
    ({"glued": [["flap.stl", "other.stl"]], "fixed": ["body.stl", "other.stl"]}, "glued to other.stl"),
    ({"glued": [["flap.stl", "other.stl"]], "motion": {"other.stl": {"axis": "x", "travel": 1}}}, "glued to other.stl"),
    ({"glued": [["body.stl", "other.stl"]], "motion": {"other.stl": {"axis": "x", "travel": 1}}}, "glued to a moving part"),
])
def test_a_hinge_that_clashes_with_a_role_or_glue_is_refused(options, words):
    _refuses(words, {"flap.stl": HINGE}, **options)


def test_a_second_hinge_may_not_chain_or_join():
    second = lambda on: {"flap.stl": HINGE, "knob.stl": dict(HINGE, on=on)}
    _refuses("itself hinged or in motion", second("flap.stl"))
    _refuses("glued to knob.stl", second("body.stl"), glued=[["flap.stl", "knob.stl"]])
    _refuses("glued to a moving part", second("body.stl"), glued=[["body.stl", "knob.stl"]])


def test_bought_and_stock_parts_may_not_be_hinged():
    d = flap(steps=[["body.stl"], ["flap.stl", {"part": "bought:sg90", "pos": [60, 0, 0], "rot": [0, 0, 0]}]])
    with open(f"{d}/assembly.json") as f:
        a = json.load(f)
    a["hinges"] = {"bought:sg90": HINGE}
    with open(f"{d}/assembly.json", "w") as f:
        json.dump(a, f)
    with pytest.raises(ValueError, match="a bought part cannot be hinged"):
        hold._read(d)
    d = flap(dict(pin=trimesh.creation.cylinder(radius=0.875, height=10).apply_translation((60, 0, 5))))
    with open(f"{d}/assembly.json") as f:
        a = json.load(f)
    a.update(stock={"pin.stl": {"diameter": 1.75}}, hinges={"pin.stl": HINGE})
    with open(f"{d}/assembly.json", "w") as f:
        json.dump(a, f)
    with pytest.raises(ValueError, match="stock cannot be hinged"):
        hold._read(d)


def test_a_cover_may_be_hinged():
    assert turned(flap(covers=["flap.stl"]))["status"] == "PASS"


def test_design_writes_hinges(tmp_path):
    a = design.Assembly(fixed=["body.stl"], hinges={"flap.stl": HINGE})
    a.step(["body.stl"], down="-z")
    a.step(["flap.stl"])
    a.write(tmp_path)
    assert json.loads((tmp_path / "assembly.json").read_text())["hinges"] == {"flap.stl": HINGE}


def knuckles(open_top):
    """A lid whose barrel lies in the body: in a closed eye, or in a trough that is open at the top."""
    bore = mf.Manifold.cylinder(40, 4.2, 4.2, 48).rotate([-90, 0, 0]).translate([0, -5, 5])
    body = mf.Manifold.cube([18, 36, 18]).translate([-9, -3, -6]) - bore
    body += mf.Manifold.cube([18, 2.8, 18]).translate([-9, -3, -6]) + mf.Manifold.cube([18, 2.8, 18]).translate([-9, 30.2, -6])
    slot = mf.Manifold.cube([30, 10.6, 30]).translate([-10, 9.7, -2])    # room for the arm
    body -= slot
    if open_top:
        body -= mf.Manifold.cube([8.4, 30, 20]).translate([-4.2, 0, 5])
    body += mf.Manifold.cube([40, 36, 2]).translate([0, -3, -6])
    lid = mf.Manifold.cylinder(30, 4, 4, 48).rotate([-90, 0, 0]).translate([0, 0, 5])
    lid += mf.Manifold.cube([40, 10, 3]).translate([0, 10, 6])
    return dict(body=_mesh(body), lid=_mesh(lid))


def _mesh(m):
    m = m.to_mesh()
    return trimesh.Trimesh(m.vert_properties[:, :3], m.tri_verts)


@pytest.mark.parametrize("open_top", [False, True])
def test_the_hinge_must_hold_the_lid_once_its_clip_is_open(open_top):
    d = parts(**knuckles(open_top))
    assembly(d, [["body.stl"], ["lid.stl"]], fixed=["body.stl"],
             hinges={"lid.stl": {"on": "body.stl", "point": [0, 10, 5], "axis": "y", "sign": -1, "limit": 90}})
    clip = [dict(kind="snap", status="PASS", a="lid.stl", b="body.stl", at=[38, 15, 6], axis="+z")]
    rows = hold.run(d, clip)
    assert not [r for r in rows if r["status"] == "FAIL"]       # a snap-in hinge looks the same: a note, no FAIL
    notes = [r["why"] for r in rows if r["step"] == "lid_open"]
    assert len(notes) == open_top and all("only its clip holds it (+z)" in n for n in notes)


def test_a_hinge_with_no_hinge_parts_gets_a_note():
    rows = hold.run(flap(), [_screw("flap", "body", "snap")])
    assert ("lid_open", "NOTE") in {(r["step"], r["status"]) for r in rows}


@pytest.mark.parametrize("pressed, locked", [(["flap"], False), (["flap", "body"], True)])
def test_a_pin_pressed_into_both_sides_gets_a_note(pressed, locked):
    d = flap(dict(pin=box(-4, -2, 0, 20, -4, 2)))
    why = " ".join(r["why"] or "" for r in sweep.run(d, [_screw("pin", p, "press") for p in pressed]))
    assert ("a pin pressed into both" in why) is locked


def test_a_slide_with_a_glue_mate_to_the_body_fails():
    d = parts(body=box(0, 40, 0, 20, -4, 0), k=box(0, 10, 0, 20, 0, 2))
    assembly(d, [["body.stl"], ["k.stl"]], fixed=["body.stl"], motion={"k.stl": {"axis": "x", "travel": 10}})
    assert "glued or snapped to the fixed body" in sweep.run(d, [_screw("k", "body", "glue")])[-1]["why"]


@pytest.mark.parametrize("name", ["../outside.stl", "sub/../../outside.stl"])
def test_a_part_outside_the_folder_is_refused(name):
    d = parts(body=box(0, 40, 0, 20, -4, 0))
    assembly(d, [["body.stl"], [name]], fixed=["body.stl"])
    assert "must be in this folder" in hold.run(d)[0]["why"]
