"""Tests of the checks. Run: python -m pytest -q
Each check has a good control and a seeded defect that must go RED."""
import json, os, shutil, subprocess, sys, tempfile, time, unittest, unittest.mock
import numpy as np
import trimesh

os.environ["ENG_VIEW"] = "0"    # every check run below: no viewer server
HERE = os.path.dirname(os.path.abspath(__file__))
from print_engineer import bought, bridges, check, fits, hold, orca, printable, slop, sweep, view  # noqa: E402
from print_engineer import strength  # noqa: E402
from print_engineer import probe  # noqa: E402
from print_engineer.parts import cable_channel, catch, cradle, dovetail, glue_key, pin, pivot  # noqa: E402
from print_engineer.test_pieces import pin_coupon  # noqa: E402
from print_engineer.parts import mesh as parts_mesh  # noqa: E402

needs_orca = unittest.skipIf(orca.find() is None, "OrcaSlicer not installed")
CLI = [sys.executable, "-B", "-m", "print_engineer.cli"]


def block_and_hole(gap):
    """A 10 mm cube in a square tube, `gap` mm per side."""
    a = trimesh.creation.box((10, 10, 10))
    hole = trimesh.creation.box((10 + 2 * gap, 10 + 2 * gap, 30))
    b = trimesh.boolean.difference([trimesh.creation.box((20, 20, 10)), hole])
    return a, b


def stopped_tube(gap):
    """The tube of block_and_hole with end stops 5 mm above and below the cube: out of slop's 3 mm search, so the mate
    reads the same as in the open tube."""
    cavity = trimesh.creation.box((10 + 2 * gap, 10 + 2 * gap, 20))
    return trimesh.boolean.difference([trimesh.creation.box((20, 20, 22)), cavity])


def folder(gap=0.25, kind="slide", material="PLA", mates=None):
    d = tempfile.mkdtemp()
    a, b = block_and_hole(gap)[0], stopped_tube(gap)
    a.export(f"{d}/a.stl")
    b.export(f"{d}/b.stl")
    if mates is None:
        mates = [{"a": "a.stl", "b": "b.stl", "kind": kind, "material": material}]
    with open(f"{d}/mates.json", "w") as f:
        json.dump(mates, f)
    assembly(d, [["b.stl", "a.stl"]], fixed=["b.stl"], motion={"a.stl": {"axis": "z", "travel": 5}})
    return d


def assembly(d, steps, down="-z", **rest):
    """Every step but the last carries `down`."""
    steps = [{"add": s, "down": down} for s in steps[:-1]] + [{"add": steps[-1]}]
    with open(f"{d}/assembly.json", "w") as f:
        json.dump({"steps": steps, **rest}, f)


def glue_mates(d, *pairs):
    with open(f"{d}/mates.json", "w") as f:
        json.dump([{"a": a, "b": b, "kind": "glue", "material": "PLA"} for a, b in pairs], f)


def box(x0, x1, y0, y1, z0, z1):
    m = trimesh.creation.box((x1 - x0, y1 - y0, z1 - z0))
    m.apply_translation(((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2))
    return m


def parts(**meshes):
    d = tempfile.mkdtemp()
    for name, m in meshes.items():
        m.export(f"{d}/{name}.stl")
    return d


def pin_set(cap_gap=0.15):
    """plate z 0..10 with a hole and a counterbore from the top; pin head sits in the counterbore; cap lies on the plate."""
    plate = trimesh.boolean.difference([box(-10, 10, -10, 10, 0, 10), box(-2.2, 2.2, -2.2, 2.2, -1, 11),
                                        box(-4.2, 4.2, -4.2, 4.2, 6, 11)])
    pin = trimesh.boolean.union([box(-2, 2, -2, 2, 0, 7), box(-4, 4, -4, 4, 6.2, 9.8)])
    return parts(plate=plate, pin=pin, cap=box(-10, 10, -10, 10, 10 + cap_gap, 12 + cap_gap))


def rail(stop_at):
    """a 10 mm slider in a square tube along x; end walls leave `stop_at` mm of run each way."""
    tube = trimesh.boolean.difference([box(-40, 40, -8, 8, -8, 8), box(-5 - stop_at, 5 + stop_at, -5.2, 5.2, -5.2, 5.2)])
    return parts(tube=tube, slider=box(-5, 5, -5, 5, -5, 5))


def failed(rows):
    return {(r["step"], r["part"], r["direction"]) for r in rows if r["status"] == "FAIL"}


def why(rows):
    return " ".join(r.get("why", "") for r in rows)


def cli(d):
    r = subprocess.run([*CLI, "check", d], capture_output=True, text=True)
    with open(f"{d}/check.json") as f:
        return r.returncode, r.stdout, json.load(f)


class Fits(unittest.TestCase):
    def test_insert_note_skips_moving_fits(self):
        # review-gate P3: a slide- or rotate-only design with join style "insert" got the insert/screw NOTE
        # review-gate P3 x2: but a moving fit that names insert or screw itself keeps the NOTE
        for style, mates, noted in (("insert", [{"kind": "rotate"}, {"kind": "slide"}], False),
                                    ("insert", [{"kind": "rotate"}, {"kind": "glue"}], True),
                                    ("glue", [{"kind": "rotate", "join": "insert"}], True),
                                    ("glue", [{"kind": "slide", "join": "screw"}], True)):
            d = tempfile.mkdtemp()
            with open(f"{d}/print-engineer.json", "w") as f:
                json.dump({"join": style, "around": []}, f)
            with open(f"{d}/mates.json", "w") as f:
                json.dump([dict(m, a="a.stl", b=f"b{i}.stl", material="PLA") for i, m in enumerate(mates)], f)
            kinds = (style, mates)
            self.assertEqual(check.NOTE_UNPROVEN in check.notes(d), noted, kinds)

    def test_real_table_is_clean(self):
        self.assertEqual(fits.table_errors(fits.ROWS), [])

    def test_seeded_unsourced_row_is_caught(self):
        bad = fits.ROWS + [fits.Row("slide", "TPU", 0.3, 0.45, "", "published")]
        self.assertTrue(fits.table_errors(bad))

    def test_seeded_row_whose_own_gap_sits_on_its_limit_is_caught(self):
        # round 3: gap 0.3 + error 0.1 = limit 0.4, so a sloped face reading 0.406 failed the table's own value
        errors = fits.table_errors(fits.ROWS + [fits.Row("slide", "TPU", 0.3, 0.4, "x", "published")])
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("within 0.04 of its loose limit", errors[0])

    def test_headroom_is_checked_on_any_iterable_and_against_the_runtime_printer_error(self):
        late = fits.Row("slide", "TPU", 0.3, 0.4, "x", "published")
        self.assertTrue(fits.table_errors(iter(fits.ROWS + [late])))
        tiny = fits.Row("printer-error", "PLA", 0.001, None, "x", "published")      # not the ('printer-error', 'any') row
        self.assertTrue(fits.table_errors([tiny] + fits.ROWS + [late]))
        self.assertEqual(fits.table_errors([r for r in fits.ROWS if r.kind != "printer-error"]), ["no ('printer-error', 'any') row"])

    def test_seeded_duplicate_row_is_caught(self):
        self.assertTrue(fits.table_errors(fits.ROWS + [fits.ROWS[0]]))

    def test_seeded_unknown_rank_is_caught(self):
        self.assertTrue(fits.table_errors(fits.ROWS + [fits.Row("slide", "TPU", 0.3, 0.45, "x", "guess")]))

    def test_gap_gives_value_and_source(self):
        gap, source = fits.gap("rotate", "PETG-CF")
        self.assertAlmostEqual(gap, (2.3 - 1.75) / 2)
        self.assertIn("pin", source)
        self.assertEqual(fits.gap("glue", "PLA")[0], 0.15)
        self.assertEqual(fits.gap("print-in-place", "PLA")[0], 0.71)
        self.assertEqual(fits.printer_error(), 0.1)

    def test_missing_rows_raise(self):
        for kind, material in (("press", "PLA"), ("snap", "PLA"), ("slide", "TPU"), ("nope", "PLA")):
            with self.assertRaises(KeyError):
                fits.gap(kind, material)


class Lint(unittest.TestCase):
    def lint(self, src):
        path = os.path.join(tempfile.mkdtemp(), "m.py")
        with open(path, "w") as f:
            f.write(src)
        return fits.lint(path)

    def test_hand_typed_clearances_are_flagged(self):
        hits = self.lint("FIT = 0.25\nCLR, W = 0.3, 5.0\nrow_gap = 0.2\nBACKLASH: float = 0.4\n")
        self.assertEqual([(h[0], h[1]) for h in hits], [(1, "FIT"), (2, "CLR"), (3, "row_gap"), (4, "BACKLASH")])

    def test_table_values_and_other_floats_are_quiet(self):
        self.assertEqual(self.lint("from print_engineer import fits\nFIT = fits.gap('slide', 'PLA')[0]\nWALL = 2.4\nN_FITS = 3\n"), [])


class Slop(unittest.TestCase):
    def mate(self, gap, kind="slide", material="PLA"):
        a, b = block_and_hole(gap)
        return slop.check_mate(slop.manifold(a), slop.manifold(b), kind, material)

    def test_good_mate_passes_with_numbers(self):
        r = self.mate(0.25)
        self.assertEqual((r["status"], r["gap"], r["tight"], r["loose"], r["limit_min"], r["limit_max"]),
                         ("PASS", 0.25, 0.15, 0.35, 0.05, 0.45))
        self.assertTrue(r["source"])

    def test_seeded_tight_mate_fails(self):
        self.assertEqual(self.mate(0.1)["status"], "FAIL")

    def test_seeded_loose_mate_fails(self):
        self.assertEqual(self.mate(0.37)["status"], "FAIL")

    def test_each_kind_limits(self):
        for kind, ok, tight, loose in (("glue", 0.1, 0.08, 0.22), ("slide", 0.15, 0.13, 0.37),
                                       ("rotate", 0.3, 0.13, 0.37), ("print-in-place", 0.309, 0.28, 0.77)):
            self.assertEqual(self.mate(ok, kind)["status"], "PASS", kind)
            self.assertEqual(self.mate(tight, kind)["status"], "FAIL", kind)
            self.assertEqual(self.mate(loose, kind)["status"], "FAIL", kind)

    def test_overlap_is_gap_zero_and_fails(self):
        r = self.mate(-0.2, "glue")
        self.assertEqual((r["status"], r["gap"]), ("FAIL", 0.0))

    def test_missing_row_fails(self):
        r = self.mate(0.25, "press")
        self.assertEqual(r["status"], "FAIL")
        self.assertIn("no fit row", r["source"])

    def test_shrink_and_grow_move_each_face(self):
        m = slop.manifold(trimesh.creation.box((10, 10, 10)))
        for solid, side in ((slop.shrink(m, 0.1), 9.8), (slop.grow(m, 0.1), 10.2)):
            box = solid.bounding_box()
            self.assertAlmostEqual(box[3] - box[0], side, places=4)


class PinHole(unittest.TestCase):
    """Known answer from an A1 print in PETG-CF: a 1.75 pin seized in a 2.0 hole and turns in a 2.3 hole."""
    def mate(self, hole, offset=0.0, kind="rotate", material="PETG-CF"):
        pin = slop.manifold(trimesh.creation.cylinder(radius=1.75 / 2, height=10, sections=128)).translate((offset, 0, 0))
        plate = trimesh.boolean.difference([trimesh.creation.box((10, 10, 4)),
                                            trimesh.creation.cylinder(radius=hole / 2, height=10, sections=128)])
        return slop.check_mate(pin, slop.manifold(plate), kind, material)

    def test_seized_2_0_hole_fails(self):
        r = self.mate(2.0)
        self.assertEqual(r["status"], "FAIL", r)
        self.assertLess(r["tight"], r["limit_min"])

    def test_working_2_3_hole_passes(self):
        r = self.mate(2.3)
        self.assertEqual(r["status"], "PASS", r)

    def test_off_centre_loose_hole_fails(self):
        # review-gate P2: a 3.0 hole is 0.625/side; pin 0.45 off-centre made the smallest gap read 0.175 (PASS)
        r = self.mate(3.0, offset=0.45)
        self.assertEqual(r["status"], "FAIL", r)
        self.assertGreater(r["loose"], 0.7, r)

    def test_working_hole_with_pin_on_the_wall_passes(self):
        r = self.mate(2.3, offset=0.27)
        self.assertEqual(r["status"], "PASS", r)

    def test_non_mate_kind_fails_not_raises(self):
        self.assertEqual(self.mate(2.3, kind="printer-error", material="any")["status"], "FAIL")


class Check(unittest.TestCase):
    def test_good_folder_exits_0_with_json(self):
        code, out, data = cli(folder())
        self.assertEqual((code, data["status"]), (0, "PASS"), out)
        self.assertEqual(set(data["checks"][0]), {"name", "a", "b", "kind", "material", "gap", "tight", "loose",
                                                  "limit_min", "limit_max", "status", "source"})
        self.assertIn("PASS a.stl~b.stl", out)

    def test_seeded_loose_mate_exits_1(self):
        code, _, data = cli(folder(gap=0.6))
        self.assertEqual((code, data["status"], data["checks"][0]["status"]), (1, "FAIL", "FAIL"))

    def test_seeded_missing_row_exits_1(self):
        self.assertEqual(cli(folder(kind="snap"))[0], 1)

    def test_one_bad_mate_fails_the_whole_run(self):
        good = {"a": "a.stl", "b": "b.stl", "kind": "slide", "material": "PLA"}
        code, _, data = cli(folder(mates=[good, dict(good, kind="print-in-place")]))
        self.assertEqual((code, [c["status"] for c in data["checks"]]), (1, ["PASS", "FAIL"]))

    def test_zero_mates_exits_1(self):
        self.assertEqual(cli(folder(mates=[]))[0], 1)

    def test_missing_mates_json_exits_2(self):
        r = subprocess.run([*CLI, "check", tempfile.mkdtemp()], capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stderr), (2, "mates.json: missing\n"))

    def test_unloadable_meshes_exit_1(self):
        for content in (None, b"not a mesh", "open"):
            d = folder()
            if content is None:
                os.remove(f"{d}/a.stl")
            elif content == "open":                       # not watertight
                m = trimesh.creation.box((10, 10, 10))
                m.update_faces(range(1, len(m.faces)))
                m.export(f"{d}/a.stl")
            else:
                with open(f"{d}/a.stl", "wb") as f:
                    f.write(content)
            code, out, data = cli(d)
            self.assertEqual((code, data["status"]), (1, "FAIL"), out)

    def test_malformed_mate_entry_exits_1(self):
        self.assertEqual(cli(folder(mates=[{"a": "a.stl"}]))[0], 1)

    def test_lint_warns_but_does_not_fail(self):
        d = folder()
        with open(f"{d}/model.py", "w") as f:
            f.write("FIT = 0.25\n")
        code, out, _ = cli(d)
        self.assertEqual(code, 0, out)
        self.assertIn("WARN lint model.py:1 FIT = 0.25", out)

    def test_run_is_importable(self):
        self.assertEqual(check.run(folder())["status"], "PASS")


class Hold(unittest.TestCase):
    def pinned(self, mate=True, cap_gap=0.15, **changes):
        d = pin_set(cap_gap)
        glue_mates(d, *([("cap.stl", "plate.stl")] if mate else [("pin.stl", "plate.stl")]))
        a = dict(fixed=["plate.stl"], glued=[["cap.stl", "plate.stl"]])
        a.update(changes)
        assembly(d, [["plate.stl"], ["pin.stl"], ["cap.stl"]], **a)
        return check.run(d)["hold"]

    def test_pin_under_a_glued_cap_passes(self):
        rows = self.pinned()
        self.assertEqual(failed(rows), set(), rows)
        pin = {(r["step"], r["direction"]): r["held_by"] for r in rows if r["part"] == "pin.stl"}
        self.assertEqual(pin[(3, "+z")], ["cap.stl+plate.stl"])
        self.assertIn(("covers_off", "-z"), pin)
        self.assertEqual(set(rows[0]), {"step", "part", "direction", "travel", "held_by", "status"})

    # A: only the down push is judged at an intermediate step
    def test_intermediate_step_judges_only_down(self):
        d = pin_set()
        assembly(d, [["plate.stl"], ["pin.stl"], ["cap.stl"]], fixed=["plate.stl"], covers=["cap.stl"])
        rows = hold.run(d)
        self.assertEqual({r["direction"] for r in rows if r["step"] == 2}, {"-z"})
        self.assertEqual({k for k in failed(rows) if k[1] == "pin.stl"}, {("covers_off", "pin.stl", "+z")})

    def test_cap_removed_pin_is_free_up(self):
        d = pin_set()
        assembly(d, [["plate.stl"], ["pin.stl"]], fixed=["plate.stl"])
        self.assertEqual(failed(hold.run(d)), {(2, "pin.stl", "+z"), ("covers_off", "pin.stl", "+z")})

    def test_part_free_in_the_down_direction_fails_that_step(self):
        d = pin_set()
        assembly(d, [["plate.stl"], ["pin.stl"], ["cap.stl"]], down="+z", fixed=["plate.stl"])
        self.assertIn((2, "pin.stl", "+z"), failed(hold.run(d)))

    def test_intermediate_step_without_a_valid_down_fails(self):
        for first in ({"add": ["plate.stl"]}, {"add": ["plate.stl"], "down": "z"}):
            d = pin_set()
            with open(f"{d}/assembly.json", "w") as f:
                json.dump({"steps": [first, {"add": ["pin.stl"]}], "fixed": ["plate.stl"]}, f)
            self.assertIn("down", why(hold.run(d)), first)

    # B: only the fixed body is an end stop on a motion axis
    def test_another_moving_part_is_not_an_end_stop(self):
        d = rail(stop_at=7.5)                                   # the tube alone lets the slider run 7.5 each way
        box(8.2, 10.2, -2, 2, -2, 2).export(f"{d}/partner.stl")  # slider is x -4..4: this would stop +x at 4.2
        assembly(d, [["tube.stl", "slider.stl", "partner.stl"]], fixed=["tube.stl"],
                 motion={"slider.stl": {"axis": "x", "travel": 5}})
        self.assertIn((1, "slider.stl", "+x"), failed(hold.run(d)))

    # C: pushes use the printed (shrunk) size
    def test_sliver_contact_at_cad_size_does_not_hold(self):
        for overlap, held in ((0.15, False), (0.5, True)):      # printer error 0.1 per surface eats 0.2
            d = parts(base=box(0, 10, 0, 10, 0, 5), block=box(10.4, 20, 10 - overlap, 20, 0, 5))
            assembly(d, [["base.stl", "block.stl"]], fixed=["base.stl"])
            row = [r for r in hold.run(d) if r["part"] == "block.stl" and r["direction"] == "-x"][0]
            self.assertEqual(row["status"], "PASS" if held else "FAIL", (overlap, row))

    # D: no self-declared passes
    def test_stopped_tube_reads_the_same_mate_as_the_open_tube(self):
        for gap, kind in ((0.25, "slide"), (0.6, "slide"), (0.3, "slide"), (0.4, "print-in-place")):
            a, open_tube = block_and_hole(gap)
            got = [slop.check_mate(slop.manifold(a), slop.manifold(b), kind, "PLA")
                   for b in (open_tube, stopped_tube(gap))]
            self.assertEqual(got[0], got[1], (gap, kind))

    def test_one_fixed_body_only(self):
        for fixed in ([], ["plate.stl", "cap.stl"]):
            d = pin_set()
            assembly(d, [["plate.stl", "pin.stl", "cap.stl"]], fixed=fixed)
            self.assertIn("one fixed body", why(hold.run(d)), fixed)

    def test_glued_pair_without_a_passing_glue_mate_fails(self):
        for rows in (self.pinned(mate=False), self.pinned(cap_gap=0.6)):
            self.assertIn("no passing glue mate", why(rows))

    def test_one_part_with_two_roles_fails(self):
        move = {"axis": "x", "travel": 1}
        for roles in (dict(fixed=["plate.stl"], motion={"plate.stl": move}),
                      dict(fixed=["plate.stl", "cap.stl"], covers=["cap.stl"]),
                      dict(fixed=["plate.stl"], covers=["cap.stl"], motion={"cap.stl": move})):
            d = pin_set()
            assembly(d, [["plate.stl", "pin.stl", "cap.stl"]], **roles)
            self.assertIn("more than one role", why(hold.run(d)), roles)

    def test_floating_cluster_fails_on_chain(self):
        d = pin_set()
        shell = trimesh.boolean.difference([box(20, 32, -6, 6, -6, 6), box(21.8, 30.2, -4.2, 4.2, -4.2, 4.2)])
        shell.export(f"{d}/shell.stl")
        box(22, 30, -4, 4, -4, 4).export(f"{d}/core.stl")
        assembly(d, [["plate.stl", "shell.stl", "core.stl"]], fixed=["plate.stl"])
        rows = hold.run(d)
        self.assertEqual({r["part"] for r in rows if r["status"] == "FAIL" and r["direction"] == "chain"},
                         {"shell.stl", "core.stl"}, rows)

    def rail_run(self, stop_at, travel):
        d = rail(stop_at)
        assembly(d, [["tube.stl", "slider.stl"]], fixed=["tube.stl"], motion={"slider.stl": {"axis": "x", "travel": travel}})
        return hold.run(d)

    def test_motion_within_travel_passes_without_a_holder(self):
        rows = self.rail_run(stop_at=6, travel=6)
        self.assertEqual(failed(rows), set(), rows)
        x = [r for r in rows if r["direction"] == "+x"][0]
        self.assertEqual(x["held_by"], [])
        self.assertAlmostEqual(x["travel"], 6.2, delta=0.05)      # printed size: +0.1 per surface

    def test_motion_past_travel_plus_1_fails(self):
        self.assertEqual({(p, d) for _, p, d in failed(self.rail_run(stop_at=7.5, travel=6))},
                         {("slider.stl", "+x"), ("slider.stl", "-x")})

    def removable_run(self, back_wall=True, opening_stop=False, **extra):
        """a 10 mm lid in a channel along y, open at the front (-y); the back wall stops it 0.2 mm behind."""
        front = -5.2 if opening_stop is True else -35 if opening_stop == "far" else -50
        back = 10.2 if back_wall == "5mm-away" else 5.2 if back_wall else 50
        tube = trimesh.boolean.difference([box(-8, 8, -40, 40, -8, 8),
                                           box(-5.2, 5.2, front, back, -5.2, 5.2)])
        d = parts(tube=tube, lid=box(-5, 5, -5, 5, -5, 5))
        assembly(d, [["tube.stl", "lid.stl"]], fixed=["tube.stl"],
                 motion={"lid.stl": {"axis": "y", "travel": 45, "sign": -1, **extra}})
        return d

    def test_a_removable_lid_slides_out_with_a_note_and_stops_at_the_back(self):
        rows = hold.run(self.removable_run(removable=True))
        self.assertEqual(failed(rows), set(), rows)
        notes = [(r["step"], r["direction"], r["why"]) for r in rows if r["status"] == "NOTE"]
        self.assertEqual(notes, [(1, "-y", "removable by design")])
        back = [r for r in rows if r["direction"] == "+y"]
        self.assertEqual(len(back), 1)
        self.assertTrue(back[0]["status"] == "PASS" and back[0]["travel"] < 1, back)

    def test_the_same_lid_without_removable_fails_on_its_way_out(self):
        self.assertEqual(failed(hold.run(self.removable_run())), {(1, "lid.stl", "-y"), ("covers_off", "lid.stl", "-y")})

    def test_a_removable_lid_with_nothing_behind_it_still_fails(self):
        rows = hold.run(self.removable_run(back_wall=False, removable=True))
        self.assertEqual(failed(rows), {(1, "lid.stl", "+y")})

    def test_a_removable_lid_with_its_back_stop_moved_5_mm_away_fails(self):
        rows = hold.run(self.removable_run(back_wall="5mm-away", removable=True))
        self.assertIn((1, "lid.stl", "+y"), failed(rows))

    def test_a_removable_lid_that_cannot_come_out_fails(self):
        rows = hold.run(self.removable_run(opening_stop=True, removable=True))
        self.assertIn((1, "lid.stl", "-y"), failed(rows))
        self.assertIn("removable part cannot come out", why(rows))

    def test_a_removable_lid_in_a_channel_closed_far_ahead_fails(self):
        rows = hold.run(self.removable_run(opening_stop="far", removable=True, travel=10))
        self.assertIn((1, "lid.stl", "-y"), failed(rows))
        self.assertIn("removable part cannot come out", why(rows))

    def test_a_removable_lid_catches_a_tab_between_travel_samples(self):
        channel = trimesh.boolean.difference([
            box(-8, 8, -40, 40, -8, 8), box(-5.3, 5.3, -41, 5.3, -5.3, 5.3),
        ])
        housing = trimesh.boolean.union([channel, box(5, 5.8, -20.38, -20.08, -3, 3)])
        lid = trimesh.boolean.union([
            box(-5, 4.65, -5, 5, -5, 5), box(4.5, 5.25, -0.27, 0.03, -3, 3),
        ])
        d = parts(housing=housing, lid=lid)
        assembly(d, [["housing.stl", "lid.stl"]], fixed=["housing.stl"],
                 motion={"lid.stl": {"axis": "y", "travel": 10, "sign": -1, "removable": True}})
        rows = hold.run(d)
        self.assertIn((1, "lid.stl", "-y"), failed(rows))
        self.assertIn("removable part cannot come out", why(rows))

    def test_removal_tolerance_applies_per_pose(self):
        outer = slop.manifold(box(-8, 8, -40, 40, -8, 8))
        wide = slop.manifold(box(-5.2, 5.2, -12, 5.2, -5.2, 5.2))
        narrow = slop.manifold(box(-5.2, 4.799995, -41, -11, -5.2, 5.2))
        housing = slop.shrink(outer - (wide + narrow), fits.printer_error())
        lid = slop.shrink(slop.manifold(box(-5, 5, -5, 5, -5, 5)), fits.printer_error())
        self.assertTrue(hold._comes_out(lid, {"housing": housing}, hold.DIRS["-y"]))

    def test_exhausted_removal_search_reports_an_unverified_exit(self):
        d = self.removable_run(removable=True)
        with unittest.mock.patch.object(hold, "REMOVAL_INTERVAL_BUDGET", 0):
            rows = hold.run(d)
        self.assertIn((1, "lid.stl", "-y"), failed(rows))
        self.assertIn(hold.REMOVAL_INCONCLUSIVE, why(rows))
        self.assertNotIn("removable part cannot come out", why(rows))

    def test_joined_body_keeps_identical_removable_motion(self):
        motion = {"axis": "y", "travel": 1, "sign": -1, "removable": True}
        solids = {
            "a": slop.manifold(box(0, 1, 0, 1, 0, 1)),
            "b": slop.manifold(box(1, 2, 0, 1, 0, 1)),
        }
        for join in ("glued", "snaps"):
            config = {"glued": [], "snaps": [], "fixed": [], "covers": [],
                      "motion": {"a": motion.copy(), "b": motion.copy()}}
            config[join] = [["a", "b"]]
            body, = hold._bodies(solids, config, solids).values()
            self.assertEqual(body[2], motion)

    def test_pin_held_only_by_a_removable_lid_fails_covers_off(self):
        d = pin_set()
        assembly(d, [["plate.stl"], ["pin.stl"], ["cap.stl"]], fixed=["plate.stl"],
                 motion={"cap.stl": {"axis": "x", "travel": 20, "removable": True}})
        rows = hold.run(d)
        self.assertIn(("covers_off", "pin.stl", "+z"), failed(rows))

    def test_removable_must_be_true_or_false(self):
        result = check.run(self.removable_run(removable="yes"))
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("removable is true or false", why(result["sweep"]))
        self.assertIn(("covers_off", "lid.stl", "-y"), failed(result["hold"]))     # "yes" is not true: no NOTE

    def test_modelled_overlap_fails_before_any_push(self):
        d = parts(a=box(0, 10, 0, 10, 0, 10), b=box(5, 15, 0, 10, 0, 10))
        assembly(d, [["a.stl", "b.stl"]], fixed=["a.stl"])
        rows = hold.run(d)
        self.assertEqual([r["status"] for r in rows], ["FAIL"])
        self.assertIn("overlap as modelled", why(rows))

    def test_cover_glued_to_non_cover_fails(self):
        rows = self.pinned(covers=["cap.stl"])
        self.assertIn("cover cannot be glued", why(rows))

    def test_two_different_motions_in_one_glued_body_fail(self):
        rows = self.pinned(fixed=["pin.stl"],
                           motion={"cap.stl": {"axis": "x", "travel": 1}, "plate.stl": {"axis": "y", "travel": 1}})
        self.assertIn("motion", why(rows))
        self.assertTrue(failed(rows))

    def test_bad_assembly_files_fail(self):
        good = {"steps": [{"add": ["plate.stl", "pin.stl"]}], "fixed": ["plate.stl"]}
        for bad in ("{not json", [], {"fixed": []}, {"steps": []}, dict(good, fixed=["ghost.stl"]),
                    dict(good, covers=["cap.stl"]), dict(good, glued=[["pin.stl", "cap.stl"]]),
                    dict(good, motion={"cap.stl": {"axis": "x", "travel": 1}}),
                    dict(good, motion={"pin.stl": {"axis": "w", "travel": 1}}),
                    dict(good, motion={"pin.stl": {"axis": "x"}}),
                    dict(good, steps=[{"add": ["plate.stl", "gone.stl"]}]),
                    dict(good, steps=[{"add": ["plate.stl", "pin.stl", "pin.stl"]}]),
                    dict(good, covres=[])):
            d = pin_set()
            with open(f"{d}/assembly.json", "w") as f:
                f.write(bad if isinstance(bad, str) else json.dumps(bad))
            rows = hold.run(d)
            self.assertEqual([(r["part"], r["status"]) for r in rows], [("assembly.json", "FAIL")], bad)


class Bought(unittest.TestCase):
    def seat(self, name="sg90", gap=0.2, rot=(0, 0, 0), size=(23, 12.2, 29), twice=False):
        x, y, z = (v / 2 + gap for v in size)
        shell = trimesh.boolean.difference([box(-x - 2, x + 2, -y - 2, y + 2, -z - 2, z + 2), box(-x, x, -y, y, -z, z)])
        d = parts(shell=shell)
        obj = {"part": f"bought:{name}", "pos": [0, 0, 0], "rot": list(rot)}
        assembly(d, [["shell.stl"], [obj] * (2 if twice else 1)], fixed=["shell.stl"])
        return hold.run(d)

    def test_seated_part_passes(self):
        rows = self.seat()
        self.assertEqual(failed(rows), set(), rows)
        self.assertEqual({r["part"] for r in rows}, {"bought:sg90"})

    def test_floating_part_fails(self):
        self.assertIn((2, "bought:sg90", "+x"), failed(self.seat(gap=3)))

    def test_rot_is_world_x_then_y_then_z(self):
        # (23, 12.2, 29) -> X90 -> (23, 29, 12.2) -> Z90 -> (29, 23, 12.2); any other order gives another box
        self.assertEqual(failed(self.seat(rot=(90, 0, 90), size=(29, 23, 12.2))), set())

    def test_bad_names_fail(self):
        for kw, text in (({"name": "nope"}, "unknown"), ({"name": "waveshare-ups-3s"}, "measure it first"),
                         ({"twice": True}, "twice")):
            self.assertIn(text, why(self.seat(**kw)), kw)

    def test_real_registry_is_clean_and_seeded_from_datasheets(self):
        reg = bought.load()
        self.assertEqual(bought.errors(reg), [])
        self.assertEqual({n: p["size"] for n, p in reg["parts"].items()},
                         {"joyit-zy12pdn": [31.5, 15, 14], "fe-urt2": [55.8, 39, 11.5], "sg90": [23, 12.2, 29],
                          "sts3215": [45.4, 24.8, 39.6], "xiao-esp32s3": [22.48, 17.78, 4.46],
                          "respeaker-lite": [83.6, 34.0, 10.94], "usb-c-plug": [31.5, 12.4, 6.6]})
        self.assertEqual({p["source"] for p in reg["parts"].values()}, {"datasheet", "step"})
        self.assertEqual(set(reg["caliper"]), {"waveshare-ups-3s", "holder-3x18650", "fe-urt2", "joyit-zy12pdn"})

    def test_usb_c_plug_keepout_only_where_the_socket_position_is_published(self):
        reg = bought.load()
        self.assertEqual({n: [(k["name"], k["size"], k["offset"], k["source"]) for k in p["keepout"]]
                          for n, p in reg["parts"].items() if p.get("keepout")},
                         {"xiao-esp32s3": [("usb-c-plug", [31.5, 12.4, 6.6], [26.99, -0.01, 0.13], "step")]})
        # a board whose socket position nobody published cannot be placed until it is measured
        for name in ("fe-urt2", "joyit-zy12pdn"):
            with self.assertRaisesRegex(ValueError, "measure it first"):
                bought.box(name, [0, 0, 0], [0, 0, 0], reg)

    def test_seeded_bad_registry_rows_are_caught(self):
        good = {"size": [1, 2, 3], "source": "caliper", "ref": "x"}
        self.assertEqual(bought.errors({"parts": {"p": good}, "caliper": {}}), [])
        for bad in (dict(good, source="infer"), dict(good, ref=""), {"source": "step", "ref": "x"},
                    dict(good, size=[1, 2]), dict(good, size=[1, 2, 0]), dict(good, size=[1, 2, "3"])):
            self.assertTrue(bought.errors({"parts": {"p": bad}, "caliper": {}}), bad)
        self.assertTrue(bought.errors({"parts": {}, "caliper": {"p": {"measure": "x"}}}))
        self.assertTrue(bought.errors({"parts": {}}))
        self.assertTrue(bought.errors([]))

    def test_caliper_list_prints_one_line_each(self):
        r = subprocess.run([sys.executable, "-B", "-m", "print_engineer.bought", "--caliper-list"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(r.stdout.strip().splitlines()), len(bought.load()["caliper"]))
        self.assertIn("waveshare-ups-3s", r.stdout)


class Wiring(unittest.TestCase):
    def test_good_folder_has_a_hold_array(self):
        code, _, data = cli(folder())
        self.assertEqual((code, {r["status"] for r in data["hold"]}), (0, {"PASS"}))

    def test_hold_failure_fails_the_run(self):
        d = folder()
        assembly(d, [["a.stl", "b.stl"]], fixed=["b.stl"])        # the cube drops out of the tube
        code, out, data = cli(d)
        self.assertEqual((code, data["status"], data["checks"][0]["status"]), (1, "FAIL", "PASS"), out)
        self.assertIn("FAIL hold", out)

    def test_missing_assembly_json_exits_2(self):
        d = folder()
        os.remove(f"{d}/assembly.json")
        r = subprocess.run([*CLI, "check", d], capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stderr), (2, "assembly.json: missing\n"))
        self.assertEqual(check.run(d)["hold"][0]["part"], "assembly.json")     # run() still fails it as a row

    def test_all_print_in_place_needs_no_assembly(self):
        d = folder(gap=0.4, kind="print-in-place")
        os.remove(f"{d}/assembly.json")
        code, out, data = cli(d)
        self.assertEqual((code, data["hold"]), (0, []), out)

    def test_one_other_mate_brings_the_requirement_back(self):
        pip = {"a": "a.stl", "b": "b.stl", "kind": "print-in-place", "material": "PLA"}
        d = folder(gap=0.3, mates=[pip, dict(pip, kind="slide")])
        os.remove(f"{d}/assembly.json")
        self.assertEqual(check.run(d)["hold"][0]["status"], "FAIL")

    def test_bad_registry_fails_every_run(self):
        real, bought.PATH = bought.PATH, os.path.join(tempfile.mkdtemp(), "r.json")
        try:
            with open(bought.PATH, "w") as f:
                json.dump({"parts": {"p": {"size": [1, 1, 1], "source": "infer", "ref": "x"}}, "caliper": {}}, f)
            result = check.run(folder())
            self.assertEqual(result["status"], "FAIL")
            self.assertIn("infer", why(result["hold"]))
        finally:
            bought.PATH = real


def glued_checks(*pairs):
    """Passing glue mates, as hold.run receives them."""
    return [{"a": f"{a}.stl", "b": f"{b}.stl", "kind": "glue", "status": "PASS"} for a, b in pairs]


class GlueByStep(unittest.TestCase):
    """Glue and anchoring come from the parts present at the step, never from the finished assembly."""

    def test_chain_glued_so_far_is_held_at_that_step(self):
        d = parts(f=box(0, 10, 0, 10, 0, 2), a=box(0, 10, 0, 10, -2.15, -0.15), b=box(0, 10, 0, 10, -4.3, -2.3))
        assembly(d, [["f.stl"], ["a.stl"], ["b.stl"]], fixed=["f.stl"], glued=[["a.stl", "f.stl"], ["b.stl", "a.stl"]])
        rows = hold.run(d, glued_checks(("a", "f"), ("b", "a")))
        self.assertEqual([r for r in rows if r["status"] != "PASS"], [])

    def test_part_not_yet_joined_to_the_fixed_part_does_not_stop_a_slider(self):
        d = parts(f=box(0, 10, 20, 30, 0, 10), s=box(0, 10, 0, 10, 0, 10), a=box(12, 14, 0, 10, 0, 10),
                  b=box(12, 14, 10.15, 19.85, 0, 10))
        assembly(d, [["f.stl", "s.stl"], ["a.stl"], ["b.stl"]], down="+x", fixed=["f.stl"],
                 glued=[["f.stl", "b.stl"], ["b.stl", "a.stl"]], motion={"s.stl": {"axis": "x", "travel": 5}})
        rows = hold.run(d, glued_checks(("f", "b"), ("b", "a")))
        s, = [r for r in rows if r["step"] == 2 and r["part"] == "s.stl" and r["direction"] == "+x"]
        self.assertEqual((s["status"], s["travel"]), ("FAIL", 7), why(rows))

    def test_travel_over_the_bed_size_is_refused(self):
        for travel, refused in ((300, False), (300.1, True), (10000, True)):
            d = pin_set()
            assembly(d, [["plate.stl", "pin.stl", "cap.stl"]], fixed=["plate.stl"],
                     motion={"pin.stl": {"axis": "z", "travel": travel}})
            self.assertEqual("at most 300" in why(hold.run(d)), refused, travel)


class OneFixedBodyPerStep(unittest.TestCase):
    def test_two_separate_fixed_bodies_fail_that_step(self):
        d = parts(f=box(0, 10, 0, 10, 0, 2), g=box(40, 50, 0, 10, 0, 2), x=box(10.15, 39.85, 0, 10, 0, 2))
        assembly(d, [["f.stl", "g.stl"], ["x.stl"]], fixed=["f.stl", "g.stl"],
                 glued=[["f.stl", "x.stl"], ["x.stl", "g.stl"]])
        bad = [r for r in hold.run(d, glued_checks(("f", "x"), ("x", "g"))) if r["status"] != "PASS"]
        self.assertEqual([(r["step"], r["direction"]) for r in bad], [(1, "fixed")], why(bad))


class FirstContact(unittest.TestCase):
    """A part 1.25 thick, 0.5 short of a 0.75 wall: contact runs from 0.5 to 2.5 mm of slide, then ends."""

    def parts(self):
        box = lambda x, size: slop.manifold(trimesh.creation.box((size, 4, 4)).apply_translation((x + size / 2, 0, 0)))
        return box(0, 1.25), box(1.75, 0.75)

    def test_slop_travel_stops_at_a_thin_wall(self):
        part, wall = self.parts()
        self.assertAlmostEqual(slop.travel(part, wall, (1, 0, 0)), 0.5, delta=0.01)
        self.assertIsNone(slop.travel(part, wall, (-1, 0, 0)))

    def test_hold_free_travel_stops_at_a_thin_wall(self):
        part, wall = self.parts()
        self.assertAlmostEqual(hold.free_travel(part, {"wall": wall}, (1, 0, 0), 8), 0.5, delta=0.01)
        self.assertEqual(hold.free_travel(part, {"wall": wall}, (-1, 0, 0), 8), 8)


def t_shape():
    """Bar at z 20..24 on a stem: as modelled the bar overhangs; up = -z puts the bar on the bed."""
    return trimesh.boolean.union([box(-4, 4, -4, 4, 0, 20.01), box(-20, 20, -4, 4, 20, 24)])


def print_folder(up=(0, 0, 1), supports=(), mesh=None, entries=None):
    d = parts(t=t_shape() if mesh is None else mesh)
    data = {"parts": {"t.stl": {"up": list(up)}} if entries is None else entries, "supports": list(supports)}
    with open(f"{d}/print.json", "w") as f:
        json.dump(data, f)
    return d


class Printable(unittest.TestCase):
    def run_cli(self, d):
        r = subprocess.run([*CLI, "printable", d], capture_output=True, text=True)
        with open(f"{d}/printable.json") as f:
            return r.returncode, r.stdout, json.load(f)

    def fake_slicer(self, body):
        """Swap slice_gate.py for a script, to reach the failure paths without a slicer."""
        path = os.path.join(tempfile.mkdtemp(), "fake.py")
        with open(path, "w") as f:
            f.write(body)
        self.addCleanup(setattr, printable, "SLICE_GATE", printable.SLICE_GATE)
        printable.SLICE_GATE = path

    # real slicer
    @needs_orca
    def test_bar_on_the_bed_passes(self):
        code, out, data = self.run_cli(print_folder(up=(0, 0, -1)))
        part = data["parts"]["t.stl"]
        self.assertEqual((code, data["status"], part["status"], part["support_blocks"]), (0, "PASS", "PASS", 0), out)
        self.assertAlmostEqual(part["bed_contact_mm2"], 320, delta=1)
        self.assertEqual(set(part), {"status", "support_blocks", "bed_contact_mm2", "reason", "bridge_max_mm",
                                     "support_blocks_bridges_free"})

    @needs_orca
    def test_seeded_overhang_fails_and_listed_support_passes_with_reason(self):
        code, out, data = self.run_cli(print_folder())
        part = data["parts"]["t.stl"]
        self.assertEqual((code, data["status"]), (1, "FAIL"), out)
        self.assertGreater(part["support_blocks"], 0)
        self.assertGreaterEqual(part["bed_contact_mm2"], 25)           # the support blocks are the only defect
        listed = print_folder(supports=[{"part": "t.stl", "reason": "bar overhang is wanted"}])
        code, out, data = self.run_cli(listed)
        self.assertEqual((code, data["parts"]["t.stl"]["reason"]), (0, "bar overhang is wanted"), out)
        self.assertIn("bar overhang is wanted", out)

    # fake slicer
    def test_seeded_small_bed_contact_fails(self):
        self.fake_slicer("print('support feature blocks: 0')")
        for side, status in ((6, "PASS"), (4, "FAIL")):                # 36 and 16 mm2
            result = printable.run(print_folder(mesh=box(0, side, 0, side, 0, 10)))
            self.assertEqual(result["parts"]["t.stl"]["status"], status, result)
        self.assertIn("bed contact", result["parts"]["t.stl"]["reason"])

    def test_seeded_slicer_faults_fail_and_the_next_part_still_runs(self):
        for body, text in (("import sys; print('support feature blocks: 0'); sys.exit(1)", "exit 1"),
                           ("print('RESULT: PASS')", "support feature blocks")):
            self.fake_slicer(body)
            d = print_folder(entries={"gone.stl": {"up": [0, 0, 1]}, "t.stl": {"up": [0, 0, 1]}})
            result = printable.run(d)
            self.assertEqual(result["status"], "FAIL")
            self.assertEqual(result["parts"]["gone.stl"]["status"], "FAIL")
            self.assertIn(text, result["parts"]["t.stl"]["reason"])

    def test_timeout_kills_the_slicer_children(self):
        flag = os.path.join(tempfile.mkdtemp(), "alive")
        child = f"import time; time.sleep(4); open({flag!r}, 'w').write('x')"
        self.fake_slicer(f"import subprocess, sys, time\nsubprocess.Popen([sys.executable, '-c', {child!r}])\ntime.sleep(60)")
        self.addCleanup(setattr, printable, "TIMEOUT_S", printable.TIMEOUT_S)
        printable.TIMEOUT_S = 1
        start = time.time()
        result = printable.run(print_folder())
        self.assertIn("timeout", result["parts"]["t.stl"]["reason"])
        self.assertLess(time.time() - start, 30)
        time.sleep(5)
        self.assertFalse(os.path.exists(flag))

    def test_seeded_timeout_is_one_budget_for_both_scripts(self):
        self.fake_slicer("import time; time.sleep(2); print('support feature blocks: 0')")
        slow = os.path.join(tempfile.mkdtemp(), "verify.py")
        with open(slow, "w") as f:
            f.write("import time; time.sleep(2); print('bed contact: 100 mm^2')")
        for name, value in (("VERIFY", slow), ("TIMEOUT_S", 3)):
            self.addCleanup(setattr, printable, name, getattr(printable, name))
            setattr(printable, name, value)
        self.assertIn("timeout", printable.run(print_folder())["parts"]["t.stl"]["reason"])

    def test_seeded_bad_inputs_fail(self):
        self.fake_slicer("print('support feature blocks: 0')")
        self.assertEqual(printable.run(parts(t=t_shape()))["status"], "FAIL")          # no print.json
        self.assertEqual(printable.run(print_folder(entries={}))["status"], "FAIL")    # nothing to check
        for bad in ({"up": [0, 0, 0]}, {"up": [0, 1]}, {}):
            self.assertEqual(printable.run(print_folder(entries={"t.stl": bad}))["status"], "FAIL", bad)
        for bad in ({"part": "t.stl", "reason": " "}, {"part": "typo.stl", "reason": "x"}):
            self.assertEqual(printable.run(print_folder(supports=[bad]))["status"], "FAIL", bad)

    def test_seeded_no_span_under_tree_supports_fails_closed(self):
        self.fake_slicer("import sys; print('support feature blocks:', 0 if '--bridges-free' in sys.argv else 7)")
        self.addCleanup(setattr, printable.bridges, "spans", printable.bridges.spans)
        for found, status in (([5.0], "PASS"), ([], "FAIL"), ([5.0, 20.0], "FAIL"), ([None, 4.99], "FAIL"),
                              ([None], "FAIL")):
            printable.bridges.spans = lambda mesh: found
            part = printable.run(print_folder())["parts"]["t.stl"]
            self.assertEqual((part["status"], part["support_blocks"], part["support_blocks_bridges_free"]),
                             (status, 7, 0), part)
            if not found:
                self.assertIn("no bridge span measured (fail closed)", part["reason"])
            if None in found:
                self.assertIn("not a measurable two-end bridge (fail closed)", part["reason"])
                self.assertEqual(part["bridge_max_mm"], max([s for s in found if s is not None], default=None))

    def test_every_printed_part_needs_an_entry_and_bought_parts_do_not(self):
        self.fake_slicer("print('support feature blocks: 0')")
        obj = {"part": "bought:sg90", "pos": [0, 0, 0], "rot": [0, 0, 0]}
        d = print_folder()
        assembly(d, [["t.stl", obj]])
        glue_mates(d, ("t.stl", "bought:sg90"))
        self.assertEqual(printable.run(d)["status"], "PASS")
        for write in (lambda: assembly(d, [["t.stl", "lid.stl"]]), lambda: glue_mates(d, ("t.stl", "lid.stl"))):
            assembly(d, [["t.stl"]])
            glue_mates(d, ("t.stl", "t.stl"))
            write()
            result = printable.run(d)
            self.assertEqual((result["status"], result["parts"]["lid.stl"]["status"]), ("FAIL", "FAIL"), result)
        with open(f"{d}/mates.json", "w") as f:
            f.write("{not json")
        self.assertEqual(printable.run(d)["status"], "FAIL")


def slot_roof(w):
    """A box with a w mm wide x 8 tall slot right through it: a two-end bridge of span w under a 4 mm roof."""
    return trimesh.boolean.difference([box(-w / 2 - 4, w / 2 + 4, -30, 30, 0, 12), box(-w / 2, w / 2, -35, 35, -1, 8)])


class BridgeClusters(unittest.TestCase):
    def test_20k_point_grid(self):
        grid = np.array([(x * 0.2, y * 0.2, 5.0) for x in range(200) for y in range(100)])
        self.assertEqual([len(c) for c in bridges.clusters(grid, None)], [20000])
        two = np.concatenate([grid, grid + (100, 0, 0)])                       # seeded: a gap must split them
        self.assertEqual([len(c) for c in bridges.clusters(two, None)], [20000, 20000])
        self.assertEqual(bridges.clusters(np.zeros((0, 3)), None), [])
        self.assertEqual([len(c) for c in bridges.clusters(grid[:1], None)], [1])      # no pairs at all


class Bridges(unittest.TestCase):
    """Real slicer. A bridge is judged by its span, an overhang by the slicer's support count."""
    def part(self, mesh, supports=()):
        return printable.run(print_folder(mesh=mesh, supports=supports))["parts"]["t.stl"]

    @needs_orca
    def test_bridge_10_passes(self):
        part = self.part(slot_roof(10))
        self.assertEqual((part["status"], part["support_blocks_bridges_free"]), ("PASS", 0), part)
        self.assertGreater(part["support_blocks"], 0)                         # the tree count: it was the span that passed it
        self.assertTrue(8 < part["bridge_max_mm"] <= 10.4, part)

    @needs_orca
    def test_seeded_bridge_20_fails_on_span_unless_listed(self):
        part = self.part(slot_roof(20))
        self.assertEqual((part["status"], part["support_blocks_bridges_free"]), ("FAIL", 0), part)
        self.assertGreater(part["support_blocks"], 0)
        self.assertIn("mm > 10", part["reason"])
        listed = self.part(slot_roof(20), supports=[{"part": "t.stl", "reason": "long bridge is wanted"}])
        self.assertEqual((listed["status"], listed["reason"]), ("PASS", "long bridge is wanted"), listed)
        self.assertIsNone(listed["bridge_max_mm"])          # listed: not judged, so not measured (review P3)

    @needs_orca
    def test_seeded_roof_on_posts_next_to_a_short_bridge_fails(self):
        """review-gate P1 repro: a 30 mm roof on 4 corner posts (bridge_span None) must not ride on a 5 mm bridge."""
        posts = [box(x, x + 3, y, y + 3, 0, 10) for x in (0, 27) for y in (0, 27)]
        roof = slot_roof(5)
        roof.apply_translation((50, 15, 0))
        part = self.part(trimesh.boolean.union([box(0, 30, 0, 30, 10, 13), *posts, box(29, 46, 0, 3, 0, 2), roof]))
        self.assertEqual(part["status"], "FAIL", part)
        self.assertIn("fail closed", part["reason"])

    @needs_orca
    def test_seeded_cantilever_fails_on_supports(self):
        part = self.part(trimesh.boolean.union([box(0, 20, 0, 20, 0, 12), box(19.99, 35, 0, 20, 9, 12)]))
        self.assertEqual(part["status"], "FAIL", part)
        self.assertIn("supports", part["reason"])
        self.assertNotIn("mm > 10", part["reason"])
        self.assertIsNone(part.get("bridge_max_mm"))

    @needs_orca
    def test_seeded_20_degree_underside_fails_on_supports(self):
        wedge = trimesh.convex.convex_hull([(x, y, z) for x, z in ((9.99, 13), (30, 20), (9.99, 20)) for y in (0, 20)])
        part = self.part(trimesh.boolean.union([box(0, 10, 0, 20, 0, 20), wedge]))
        self.assertEqual(part["status"], "FAIL", part)
        self.assertIn("needs supports", part["reason"])
        self.assertGreater(part["support_blocks_bridges_free"], 0, part)


class Keepout(unittest.TestCase):
    PLUG = {"name": "usb-c-plug", "size": [4, 4, 10], "offset": [0, 0, 20], "source": "datasheet", "ref": "fixture"}

    def registry(self, keepout):
        self.addCleanup(setattr, bought, "PATH", bought.PATH)
        bought.PATH = os.path.join(tempfile.mkdtemp(), "r.json")
        with open(bought.PATH, "w") as f:
            json.dump({"parts": {"board": {"size": [10, 10, 10], "source": "caliper", "ref": "fixture",
                                           "keepout": keepout}}, "caliper": {}}, f)

    def seat(self, x0, x1, rot=(0, 90, 0)):
        """A board in a shell (open to +-x far enough for the plug) plus a post at x0..x1. rot Y90 turns the +z offset
        into +x, so the keep-out is x 15..25."""
        self.registry([self.PLUG])
        shell = trimesh.boolean.difference([box(-7, 7, -7, 7, -7, 7), box(-5.2, 5.2, -5.2, 5.2, -5.2, 5.2),
                                            box(5, 8, -3, 3, -3, 3)])
        d = parts(shell=shell, post=box(x0, x1, -1, 1, -1, 1))
        board = {"part": "bought:board", "pos": [0, 0, 0], "rot": list(rot)}
        assembly(d, [["shell.stl", "post.stl", board]], fixed=["shell.stl"])
        return hold.run(d)

    def test_clear_keepout_passes(self):
        self.assertNotIn("keep-out", why(self.seat(25.5, 27)))

    def test_seeded_part_in_the_keepout_fails(self):
        rows = self.seat(18, 20)
        self.assertIn("keep-out usb-c-plug blocked by post.stl", why(rows))
        self.assertNotIn("blocked by shell.stl", why(rows))

    def test_keepout_turns_with_the_part(self):
        self.assertNotIn("keep-out", why(self.seat(18, 20, rot=(0, 0, 0))))     # unrotated: the plug points +z

    def test_keepout_is_not_an_obstacle_for_pushes(self):
        self.registry([dict(self.PLUG, offset=[0, 0, 10.2])])              # sits right on top of the board
        d = parts(base=box(-5, 5, -5, 5, -7.15, -5.15))
        board = {"part": "bought:board", "pos": [0, 0, 0], "rot": [0, 0, 0]}
        assembly(d, [["base.stl", board]], fixed=["base.stl"])
        up, = [r for r in hold.run(d) if (r["step"], r["part"], r["direction"]) == (1, "bought:board", "+z")]
        self.assertEqual((up["status"], up["held_by"]), ("FAIL", []))

    def test_seeded_malformed_keepout_is_caught(self):
        good = {"parts": {"p": {"size": [1, 1, 1], "source": "caliper", "ref": "x", "keepout": [self.PLUG]}}, "caliper": {}}
        self.assertEqual(bought.errors(good), [])
        for bad in ({}, [1], [dict(self.PLUG, name="")], [dict(self.PLUG, size=[1, 1, 0])],
                    [dict(self.PLUG, offset=[0, 0])], [dict(self.PLUG, source="infer")], [dict(self.PLUG, ref="")]):
            good["parts"]["p"]["keepout"] = bad
            self.assertTrue(bought.errors(good), bad)


def chain_folder(chains, loose=0.3):
    """A yoke around a block (`loose` per side in x), the block around a core (0.2 per side in x)."""
    yoke = trimesh.boolean.difference([box(-12, 12, -8, 8, 0, 10), box(-6 - loose, 6 + loose, -5, 5, -1, 11)])
    block = trimesh.boolean.difference([box(-6, 6, -4.5, 4.5, 0, 10), box(-3.2, 3.2, -2, 2, -1, 11)])
    d = parts(yoke=yoke, block=block, core=box(-3, 3, -1.8, 1.8, 0, 10), lone=box(20, 22, 0, 2, 0, 2))
    assembly(d, [["yoke.stl", "block.stl", "core.stl", "lone.stl"]], fixed=["yoke.stl"], chains=chains)
    return d


def chain(parts_, limit=2.0, name="c", axis="x"):
    return {"name": name, "parts": [f"{p}.stl" for p in parts_], "axis": axis, "limit_mm": limit}


class StackUp(unittest.TestCase):
    def test_captured_chain_sums_the_printed_play(self):
        row, = hold.chains(chain_folder([chain(("yoke", "block", "core"))]))
        self.assertEqual(row["status"], "PASS", row)
        self.assertEqual([(p["a"], p["b"]) for p in row["pairs"]], [("yoke.stl", "block.stl"), ("block.stl", "core.stl")])
        # per pair: both sides of the CAD gap plus 0.1 off each of the two surfaces, each side
        self.assertAlmostEqual(row["pairs"][0]["play_mm"], 2 * (0.3 + 0.2), delta=0.01)
        self.assertAlmostEqual(row["pairs"][1]["play_mm"], 2 * (0.2 + 0.2), delta=0.01)
        self.assertAlmostEqual(row["play_mm"], 1.8, delta=0.02)
        self.assertEqual(set(row), {"name", "pairs", "play_mm", "limit_mm", "status"})

    def test_seeded_bad_chains_fail(self):
        for bad, text in ((chain(("yoke", "block", "core"), limit=1.7), ""), (chain(("yoke", "lone")), "not captured"),
                          (chain(("yoke", "block"), axis="z"), "not captured"), (chain(("yoke", "ghost")), "unknown"),
                          (chain(("yoke",)), "2 parts"), (chain(("yoke", "block"), axis="w"), "axis"),
                          (chain(("yoke", "block"), limit="2"), "limit_mm"), ({"name": "c"}, "")):
            row, = hold.chains(chain_folder([bad]))
            self.assertEqual(row["status"], "FAIL", bad)
            self.assertIn(text, row.get("why", ""), bad)

    def test_check_py_reports_chains_and_exits_1(self):
        for limit, code_wanted in ((2.0, 0), (0.5, 1)):
            d = folder()
            with open(f"{d}/assembly.json") as f:
                a = json.load(f)
            a["chains"] = [{"name": "xy", "parts": ["b.stl", "a.stl"], "axis": "x", "limit_mm": limit}]
            with open(f"{d}/assembly.json", "w") as f:
                json.dump(a, f)
            code, out, data = cli(d)
            self.assertEqual((code, data["chains"][0]["status"]), (code_wanted, "FAIL" if code_wanted else "PASS"), out)
        self.assertIn("FAIL chain xy", out)

    def test_chains_that_are_not_a_list_fail(self):
        self.assertEqual([r["status"] for r in hold.chains(chain_folder({"name": "c"}))], ["FAIL"])


def snap_mate(a="cap.stl", b="plate.stl", **changes):
    return dict({"a": a, "b": b, "kind": "snap", "feature": "cantilever", "length_mm": 20, "thickness_mm": 1.5,
                 "width_mm": 10, "material": "PLA", "layers": "along", "repeated": False, "deflection_mm": 1.0,
                 "force_n": None}, **changes)


class Snap(unittest.TestCase):
    def pinned(self, mates, **changes):
        """pin_set where only the cap holds the pin down, and only the mates can hold the cap."""
        d = pin_set(cap_gap=changes.pop("cap_gap", 0))   # rule 17: snap parts are modelled touching
        with open(f"{d}/mates.json", "w") as f:
            json.dump(mates, f)
        assembly(d, [["plate.stl"], ["pin.stl"], ["cap.stl"]], fixed=["plate.stl"], **changes)
        return check.run(d)

    def test_passing_snap_holds(self):
        result = self.pinned([snap_mate()])
        self.assertEqual((result["status"], failed(result["hold"])), ("PASS", set()), result)
        self.assertIn("Clip bends", result["checks"][0]["source"])

    def test_snapped_cover_still_comes_off(self):
        rows = self.pinned([snap_mate()], covers=["cap.stl"])["hold"]
        self.assertEqual(failed(rows), {("covers_off", "pin.stl", "+z")}, why(rows))

    def test_seeded_bad_snaps_fail_and_do_not_hold(self):
        missing = snap_mate()
        del missing["force_n"]
        for bad in (snap_mate(deflection_mm=8), missing, snap_mate(material="PETG-CF"), snap_mate(force_n=5),
                    snap_mate(deflection_mm=None), snap_mate(layers="flat"), snap_mate(length_mm=-20),
                    snap_mate(repeated="no"), snap_mate(a="ghost.stl"),
                    snap_mate(a="bought:ghost")):
            result = self.pinned([bad])
            self.assertEqual((result["status"], result["checks"][0]["status"]), ("FAIL", "FAIL"), bad)
            self.assertTrue([k for k in failed(result["hold"]) if k[1] == "cap.stl"], bad)

    def test_snap_between_parts_that_do_not_touch_fails_and_does_not_hold(self):
        for gap in (0.15, 50):
            result = self.pinned([snap_mate()], cap_gap=gap)
            self.assertEqual((result["status"], result["checks"][0]["status"]), ("FAIL", "FAIL"), gap)
            self.assertIn("do not touch", result["checks"][0]["source"])
            self.assertTrue([k for k in failed(result["hold"]) if k[1] == "cap.stl"], gap)

    def test_registry_and_pose_numbers_must_be_finite(self):
        for bad in (float("nan"), float("inf")):
            self.assertFalse(bought._vector([bad, 0, 0]))
            self.assertFalse(bought._vector([5, 5, bad], positive=True))

    def test_no_snap_mate_does_not_hold(self):
        rows = self.pinned([snap_mate("pin.stl", "plate.stl")])["hold"]
        self.assertTrue([k for k in failed(rows) if k[1] == "cap.stl"], rows)


def joint_folder(joint, glued=True):
    """A joint's dict written out as check.py reads it: STLs + mates.json + assembly.json, nothing added."""
    d = tempfile.mkdtemp()
    for name, mesh in joint["solids"].items():
        mesh.export(f"{d}/{name}.stl")
    with open(f"{d}/mates.json", "w") as f:
        json.dump(joint["mates"], f)
    with open(f"{d}/assembly.json", "w") as f:
        json.dump({"steps": joint["assembly"], "fixed": joint["fixed"], "glued": joint["glued"] if glued else [],
                   **({"stock": joint["stock"]} if joint.get("stock") else {})}, f)
    return d


class GlueKey(unittest.TestCase):
    def test_keyed_joint_passes_check_at_the_table_gap(self):
        joint = glue_key.build({})
        result = check.run(joint_folder(joint))
        self.assertEqual(result["status"], "PASS", result)
        row, = result["checks"]
        gap = fits.gap("glue", "PLA")[0]
        self.assertEqual((row["kind"], row["material"]), ("glue", "PLA"))
        self.assertAlmostEqual(row["loose"], gap + fits.printer_error(), delta=0.01)

    def test_cutter_makes_the_socket_in_another_part(self):
        joint = glue_key.build({})
        plain = trimesh.creation.box((30, 50, 6))
        plain.apply_translation((0, 0, -3))
        socketed = trimesh.boolean.difference([plain, joint["cutter"]])
        self.assertAlmostEqual(socketed.volume, joint["solids"]["base"].volume, delta=0.5)

    def test_seeded_missing_key_slides_free(self):
        def free(joint):
            return {direction for _, part, direction in failed(check.run(joint_folder(joint, glued=False))["hold"])
                    if part == "part.stl"}
        # dry fit: the keys hold every sideways push, only lifting off is left
        self.assertEqual(free(glue_key.build({})), {"+z"})
        self.assertEqual(free(glue_key.build({"pegs": []})), {"+x", "-x", "+y", "-y", "+z"})
        self.assertEqual(check.run(joint_folder(glue_key.build({"pegs": []})))["status"], "FAIL")

    def test_unknown_parameter_is_refused(self):
        with self.assertRaisesRegex(ValueError, "peg_diameter"):
            glue_key.build({"peg_diameter": 5})


class Pivot(unittest.TestCase):
    def run_at(self, **params):
        return check.run(joint_folder(pivot.build(params)))

    def test_passes_check_at_the_table_gap_and_is_held(self):
        result = self.run_at()
        self.assertEqual(result["status"], "PASS", result)
        row, = result["checks"]
        self.assertEqual((row["kind"], row["limit_min"], row["limit_max"]), ("pivot-hold", 0.05, 0.47))
        self.assertAlmostEqual(row["gap"], 0.2, delta=0.002)   # faceted cones read a micron under

    def test_seeded_gap_0_is_too_tight(self):
        row, = self.run_at(gap=0.0)["checks"]
        self.assertEqual(row["status"], "FAIL", row)
        self.assertLess(row["tight"], row["limit_min"])

    def test_seeded_gap_30_is_too_loose_and_25_is_not(self):
        loose, ok = self.run_at(gap=0.30)["checks"][0], self.run_at(gap=0.25)["checks"][0]
        self.assertEqual((ok["status"], loose["status"]), ("PASS", "FAIL"), (ok, loose))
        self.assertGreater(loose["loose"], loose["limit_max"])

    def test_row_is_measured_on_an_a1(self):
        row = fits.row("pivot-hold", "PLA")
        self.assertEqual((row.gap, row.loose_limit, row.rank), (0.20, 0.47, "a1"))


K3 = {"feature": "cantilever", "length_mm": 7.0, "thickness_mm": 1.6, "width_mm": 4.8, "material": "PLA",
      "layers": "along", "repeated": True, "deflection_mm": 0.945, "force_n": None}

RACEWAY = {"feature": "cantilever", "length_mm": 8.04, "thickness_mm": 0.9, "width_mm": 50, "material": "PLA",
           "layers": "across", "repeated": True, "deflection_mm": 0.85, "force_n": None}


class Proven(unittest.TestCase):
    def test_exact_k3_numbers_pass_as_proven(self):
        for row in (K3, dict(K3, length_mm=7.009)):
            ok, text = strength.check(row)
            self.assertTrue(ok, text)
            self.assertTrue(text.startswith("proven by A1 strip v2 hand test 2026-12-07"), text)
            self.assertIn("rule-of-thumb limit 1%", text)
        ok, text = strength.check(RACEWAY)
        self.assertTrue(ok and text.startswith("proven by MakerWorld 1798646"), text)

    def test_seeded_any_changed_number_goes_back_to_the_strain_rule(self):
        for changes in ({"length_mm": 6.0}, {"length_mm": 7.02}, {"thickness_mm": 1.7}, {"deflection_mm": 1.145},
                        {"material": "PETG"}, {"layers": "across"}):
            ok, text = strength.check(dict(K3, **changes))
            self.assertFalse(ok, changes)
            self.assertTrue(text.startswith("Clip bends"), text)
        for changes in ({"length_mm": 8.0}, {"deflection_mm": 0.9}, {"layers": "along", "material": "PETG"}):
            self.assertIsNone(strength.proven(dict(RACEWAY, **changes)), changes)

    def test_missing_field_is_no_match(self):
        for key in ("material", "layers", "thickness_mm", "length_mm", "deflection_mm"):
            row = dict(K3)
            del row[key]
            self.assertIsNone(strength.proven(row), key)


class CatchJoint(unittest.TestCase):
    def test_socket_and_clip_pass_with_one_proven_snap_mate(self):
        joint = catch.build({})
        result = check.run(joint_folder(joint))
        self.assertEqual(result["status"], "PASS", result)
        row, = result["checks"]
        self.assertEqual(row["kind"], "snap")
        self.assertTrue(row["source"].startswith("proven by "), row)
        self.assertIsNotNone(strength.proven(joint["mates"][0]))
        self.assertEqual(joint["mates"][0]["deflection_mm"], 0.945)   # tip half width less the mouth half width

    def test_sizes_are_the_k3_numbers(self):
        clip, socket = (catch.build({})["solids"][n] for n in ("clip", "socket"))
        for mesh, size in ((clip, (15.6, 9.89, 4.8)), (socket, (10, 15, 10))):
            for got, want in zip(mesh.extents, size):
                self.assertAlmostEqual(got, want, delta=0.001)

    def test_seeded_catch_removed_goes_hold_red(self):
        result = check.run(joint_folder(catch.build({"hook": 0.0})))
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("-x", {d for _, part, d in failed(result["hold"]) if part == "clip.stl"})


class Ranges(unittest.TestCase):
    def refused(self, build, *bad):
        for params in bad:
            with self.assertRaises(ValueError, msg=params):
                build(params)

    def test_pivot_cone_deg(self):
        self.refused(pivot.build, {"cone_deg": 0}, {"cone_deg": -1}, {"cone_deg": 45.1})
        pivot.build({"cone_deg": 45.0})

    def test_pin_length(self):
        base = {"bore": "base.stl", "blockers": ["base.stl", "part.stl"]}
        self.refused(pin.build, dict(base, length=0), dict(base, length=-5))
        pin.build(dict(base, length=0.1))

    def test_dovetail_angle_and_depth(self):
        g = {"gap": 0.18}
        self.refused(dovetail.build, dict(g, angle_deg=0), dict(g, angle_deg=60), dict(g, depth=10), dict(g, height=5))
        dovetail.build(dict(g, angle_deg=59))

    def test_glue_key_peg_inside_plate_and_socket_deeper_than_peg(self):
        self.refused(glue_key.build, {"pegs": [(13.1, 0)]}, {"pegs": [(0, -23.1)]}, {"socket_depth": 4.0})
        glue_key.build({"pegs": [(13.0, 23.0)]})


class PinJoint(unittest.TestCase):
    def test_pin_bore_is_deeper_than_the_pin(self):
        from print_engineer.parts import pin
        j = pin.build({"bore": "base.stl", "blockers": ["base.stl", "part.stl"], "length": 5.0})
        self.assertAlmostEqual(j["cutter"].bounds[0][2], j["solids"]["pin"].bounds[0][2] - pin.END_ROOM, places=3)
        self.assertAlmostEqual(j["cutter"].bounds[1][2], j["solids"]["pin"].bounds[1][2], places=3)

    def test_pin_between_two_parts_is_held(self):
        result = check.run(joint_folder(pin_coupon()))
        self.assertEqual(result["status"], "PASS", result)
        fit = next(c for c in result["checks"] if c["a"] == "pin.stl")
        self.assertEqual((fit["kind"], fit["material"]), ("rotate", "PETG-CF"))
        self.assertEqual([r["status"] for r in result["hold"] if r["part"] == "pin.stl"][-6:], ["PASS"] * 6)

    def test_seeded_blocker_removed_frees_the_pin(self):
        result = check.run(joint_folder(pin_coupon(blocked=False)))
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("+z", {d for _, part, d in failed(result["hold"]) if part == "pin.stl"})

    def test_blocking_parts_must_be_named(self):
        for params in ({}, {"bore": "base.stl", "length": 5.0},
                       {"bore": "base.stl", "length": 5.0, "blockers": ["base.stl", "base.stl"]},
                       {"bore": "base.stl", "length": 5.0, "blockers": ["part.stl", "base.stl"]}):
            with self.assertRaises(ValueError, msg=params):
                pin.build(params)


class Dovetail(unittest.TestCase):
    def free(self, result):
        return {d for _, part, d in failed(result["hold"]) if part == "rail.stl"}

    def test_slide_mate_passes_and_only_the_slide_axis_is_free(self):
        result = check.run(joint_folder(dovetail.build({"gap": 0.18})))
        self.assertEqual([c["status"] for c in result["checks"]], ["PASS"], result)
        self.assertEqual(self.free(result), {"+y", "-y"})

    def test_seeded_gap_0_and_straight_flanks_go_red(self):
        self.assertEqual(check.run(joint_folder(dovetail.build({"gap": 0.0})))["checks"][0]["status"], "FAIL")
        self.assertIn("+z", self.free(check.run(joint_folder(dovetail.build({"gap": 0.18, "angle_deg": 0.01})))))

    def test_zero_degrees_is_refused(self):
        with self.assertRaises(ValueError):
            dovetail.build({"gap": 0.18, "angle_deg": 0})

    def test_gap_has_no_default(self):
        with self.assertRaisesRegex(ValueError, "gap"):
            dovetail.build({})


class CableChannel(unittest.TestCase):
    def lid_free(self, result):
        return {d for _, part, d in failed(result["hold"]) if part == "lid.stl"}

    def test_sizes_are_the_measured_numbers(self):
        solids = cable_channel.build({})["solids"]
        for name, size in (("base", (50, 16, 9.644)), ("lid", (50, 18, 9.54))):
            for got, want in zip(solids[name].extents, size):
                self.assertAlmostEqual(got, want, delta=0.001)

    def test_lid_mate_matches_the_raceway_row_and_passes_check(self):
        joint = cable_channel.build({})
        self.assertEqual(strength.proven(joint["mates"][0])["name"], "raceway-lid")
        result = check.run(joint_folder(joint))
        self.assertEqual(result["status"], "PASS", result)
        # hold.py counts the passing snap as glued; the ends are in fact open, so the caller closes them
        lid, base = (slop.manifold(joint["solids"][n]) for n in ("lid", "base"))
        self.assertEqual([slop.travel(lid, base, d) for d in ((1, 0, 0), (-1, 0, 0))], [None, None])

    def test_lid_lifts_twice_the_play_before_the_catch(self):
        for play, params in ((0.13, {}), (0.2, {"play": 0.2})):
            solids = cable_channel.build(params)["solids"]
            lid, base = slop.manifold(solids["lid"]), slop.manifold(solids["base"])
            self.assertAlmostEqual(slop.travel(lid, base, (0, 0, 1)), 2 * play, delta=0.005)
            self.assertAlmostEqual(slop.travel(lid, base, (0, 0, -1)), 0, delta=0.005)

    def test_seeded_hook_removed_frees_the_lid_upwards(self):
        result = check.run(joint_folder(cable_channel.build({"hook": 0.0})))
        self.assertEqual(result["checks"][0]["status"], "FAIL")
        self.assertIn("+z", self.lid_free(result))

    def test_a_changed_hook_leaves_the_proven_row(self):
        mate = cable_channel.build({"hook": 0.95})["mates"][0]
        self.assertEqual(mate["deflection_mm"], 0.95)
        self.assertIsNone(strength.proven(mate))


def cradle_with_cover(notch=True):
    """The XIAO cradle under a caller's cover: a lid with a short glued skirt, notched for the plug.
    notch=False is the seeded defect: the lid fills the plug's room."""
    joint = cradle.build({"part": "xiao-esp32s3", "over": "cover.stl"})
    solid = slop.manifold(joint["solids"]["cradle"])
    x0, y0, _, x1, y1, top = solid.bounding_box()
    g = fits.gap("glue", "PLA")[0]
    lid = slop.manifold(box(x0 - g - 1.6, x1 + g + 1.6, y0 - g - 1.6, y1 + g + 1.6, top - 2, top + 1.6))
    lid -= slop.manifold(box(x0 - g, x1 + g, y0 - g, y1 + g, top - 2, top))
    for _, keep in bought.keepouts("xiao-esp32s3", joint["assembly"][1]["add"][0]["pos"], [0, 0, 0], bought.load()):
        if notch:
            lid -= keep
    joint["solids"]["cover"] = parts_mesh(lid)
    joint["mates"] = joint["mates"] + [{"a": "cover.stl", "b": "cradle.stl", "kind": "glue", "material": "PLA"}]
    joint["glued"] = [["cover.stl", "cradle.stl"]]
    return joint


class Cradle(unittest.TestCase):
    def board_free(self, result):
        return {d for _, part, d in failed(result["hold"]) if part == "bought:xiao-esp32s3"}

    def test_pocket_is_the_registry_box_plus_the_slide_gap(self):
        solids = cradle.build({"part": "xiao-esp32s3", "over": "cover.stl"})["solids"]
        for got, want in zip(solids["cradle"].extents, (26.28, 21.58, 5.96)):
            self.assertAlmostEqual(got, want, delta=0.001)
        self.assertEqual(list(solids), ["cradle"])

    def test_no_solid_inside_the_plug_keepout(self):
        solids = cradle.build({"part": "xiao-esp32s3", "over": "cover.stl"})["solids"]
        (name, keep), = bought.keepouts("xiao-esp32s3", [0, 0, 1.2 + 4.46 / 2], [0, 0, 0], bought.load())
        self.assertEqual(name, "usb-c-plug")
        solid = slop.manifold(solids["cradle"])
        self.assertLess((solid ^ keep).volume(), 1e-6)
        outer = slop.manifold(box(*[v for pair in zip(*solids["cradle"].bounds) for v in pair]))
        self.assertGreater((outer ^ keep).volume(), 10)     # the keep-out does reach into the cradle's envelope

    def test_board_is_held_with_the_cover_on(self):
        result = check.run(joint_folder(cradle_with_cover()))
        self.assertEqual(result["status"], "PASS", result)
        self.assertEqual({c["kind"] for c in result["checks"]}, {"slide", "glue"})

    def test_seeded_cover_removed_frees_the_board_upwards(self):
        joint = cradle.build({"part": "xiao-esp32s3", "over": "cover.stl"})
        self.assertEqual(joint["assembly"][-1], {"add": ["cover.stl"]})
        joint["assembly"] = [joint["assembly"][0], {"add": joint["assembly"][1]["add"]}]
        result = check.run(joint_folder(joint))
        self.assertEqual(result["status"], "FAIL")
        self.assertEqual(self.board_free(result), {"+z"})

    def test_seeded_bare_box_pocket_fails_the_slide_mate(self):
        with unittest.mock.patch.object(cradle.fits, "gap", return_value=(0.0, "seeded")):
            joint = cradle.build({"part": "xiao-esp32s3", "over": "cover.stl"})
        # no cover here: a bought mate reads the whole assembly, so every part it names must exist
        joint["assembly"] = [joint["assembly"][0], {"add": joint["assembly"][1]["add"]}]
        row = check.run(joint_folder(joint))["checks"][0]
        self.assertEqual((row["kind"], row["status"]), ("slide", "FAIL"), row)

    def test_bad_requests_are_refused(self):
        ok = {"part": "xiao-esp32s3", "over": "cover.stl"}
        for params in (dict(ok, part="fe-urt2"), dict(ok, arm_l=12), {"part": "xiao-esp32s3"},
                       dict(ok, over="board.stl"), dict(ok, over="cradle.stl")):
            with self.assertRaises(ValueError, msg=params):
                cradle.build(params)


class PosedInAssembly(unittest.TestCase):
    """A mate may name "bought:<name>": its pose is the assembly.json item with that part."""
    NAME = "bought:xiao-esp32s3"

    def test_cover_without_the_plug_notch_fails_on_the_keepout(self):
        result = check.run(joint_folder(cradle_with_cover(notch=False)))
        self.assertEqual(result["status"], "FAIL", result)
        self.assertIn("keep-out usb-c-plug blocked by cover.stl", why(result["hold"]))

    def test_cover_with_the_notch_passes_with_the_board_as_a_bought_part(self):
        d = joint_folder(cradle_with_cover())
        self.assertFalse(os.path.exists(f"{d}/board.stl"))
        result = check.run(d)
        self.assertEqual(result["status"], "PASS", result)
        self.assertEqual(result["checks"][0]["name"], f"{self.NAME}~cradle.stl")

    def test_bad_pose_is_a_failed_mate_row_naming_the_part(self):
        good = cradle_with_cover()
        item = good["assembly"][1]["add"][0]
        self.assertEqual(check.run(joint_folder(good))["checks"][0]["status"], "PASS")
        unknown = dict(item, part="bought:nosuch")
        for mated, items, why_ in ((self.NAME, [], "no assembly.json item gives its pose"),
                                   ("bought:nosuch", [unknown], "unknown bought part 'nosuch'"),
                                   (self.NAME, [{"part": self.NAME, "rot": [0, 0, 0]}], "pos must be 3 numbers"),
                                   (self.NAME, [{"part": self.NAME, "pos": item["pos"]}], "rot must be 3 numbers"),
                                   (self.NAME, [item, item], "added twice")):
            joint = cradle_with_cover()
            joint["mates"][0]["a"] = mated
            joint["assembly"][1]["add"] = items
            if not items:
                del joint["assembly"][1]
            row = check.run(joint_folder(joint))["checks"][0]
            self.assertEqual(row["status"], "FAIL", (why_, row))
            self.assertIn(why_, row["source"])
            self.assertIn(mated, row["source"])

    def test_probe_lists_the_part_and_printable_does_not_ask_to_print_it(self):
        d = joint_folder(cradle_with_cover())
        _, data, text = probe_cli(d)
        self.assertEqual(data["bought"]["xiao-esp32s3"]["source"], bought.load()["parts"]["xiao-esp32s3"]["source"])
        self.assertEqual((data["missing"], data["problems"]), ([], []))
        self.assertIn("- xiao-esp32s3: size", text)
        with open(f"{d}/print.json", "w") as f:
            json.dump({"parts": {"cradle.stl": {"up": [0, 0, 1]}}}, f)     # cover.stl left out: it must be asked for
        with unittest.mock.patch.object(printable, "check_part", return_value={"status": "PASS"}):
            parts_ = printable.run(d)["parts"]
        self.assertEqual(sorted(parts_), ["cover.stl", "cradle.stl"])
        self.assertEqual(parts_["cover.stl"]["reason"], "no entry in print.json")


def probe_cli(d):
    r = subprocess.run([*CLI, "probe", d], capture_output=True, text=True)
    with open(f"{d}/probe.json") as f:
        data = json.load(f)
    with open(f"{d}/probe.md") as f:
        return r.returncode, data, f.read()


class Probe(unittest.TestCase):
    def floating(self, core):
        """base on the bed, a hollow 20 cage (wall 2) floating above it, a cube loose inside the cage."""
        cage = trimesh.boolean.difference([box(-10, 10, -10, 10, 30, 50), box(-8, 8, -8, 8, 32, 48)])
        h = core / 2
        d = parts(base=box(-20, 20, -20, 20, 0, 10), cage=cage, core=box(-h, h, -h, h, 40 - h, 40 + h))
        with open(f"{d}/mates.json", "w") as f:
            json.dump([], f)
        assembly(d, [["base.stl"], ["cage.stl"], ["core.stl"]], fixed=["base.stl"])
        return probe_cli(d)

    def test_floating_cage_and_core_are_not_held(self):
        _, data, _ = self.floating(core=10)
        for part in ("cage.stl", "core.stl"):
            for stage in ("assembled", "covers_off"):
                moves = data["free"][part][stage]
                self.assertEqual((len(moves), moves[-1]), (7, "chain"), (part, moves))   # 6 free pushes, then the word

    def test_cluster_that_only_holds_itself_says_chain_not_held(self):
        _, data, text = self.floating(core=15.4)   # 0.3 per side: every 1 mm push is blocked by the other floater
        self.assertEqual(data["free"]["core.stl"], {"assembled": ["chain"], "covers_off": ["chain"]})
        self.assertNotIn("held", next(l for l in text.splitlines() if "core.stl" in l and "chain" in l))

    def test_fixed_and_keep_out_failures_show_as_their_word(self):
        rows = [{"step": 1, "part": "a.stl | b.stl", "direction": "fixed", "status": "FAIL"},
                {"step": None, "part": "a.stl", "direction": "keep-out", "status": "FAIL"}]
        with unittest.mock.patch.object(probe.check, "run", return_value={"hold": rows}):
            free = probe._free("unused", {"steps": [None]})
        self.assertEqual(free, {"a.stl": {"assembled": ["fixed", "keep-out"], "covers_off": ["keep-out"]},
                                "b.stl": {"assembled": ["fixed"], "covers_off": []}})

    def test_removable_note_is_listed_as_a_free_opening_direction(self):
        rows = [{"step": 1, "part": "lid.stl", "direction": "-y", "status": "NOTE",
                 "why": "removable by design"}]
        with unittest.mock.patch.object(probe.check, "run", return_value={"hold": rows}):
            free = probe._free("unused", {"steps": [None]})
        self.assertEqual(free, {"lid.stl": {"assembled": ["-y"], "covers_off": []}})

    def test_blocked_removable_opening_is_not_listed_as_free(self):
        rows = [{"step": 1, "part": "lid.stl", "direction": "-y", "status": "FAIL",
                 "why": "removable part cannot come out"}]
        with unittest.mock.patch.object(probe.check, "run", return_value={"hold": rows}):
            free = probe._free("unused", {"steps": [None]})
        self.assertEqual(free, {"lid.stl": {"assembled": [], "covers_off": []}})

    def test_probe_keeps_an_unverified_removal_visible(self):
        rows = [{"step": 1, "part": "lid.stl", "direction": "-y", "status": "FAIL",
                 "why": hold.REMOVAL_INCONCLUSIVE}]
        with unittest.mock.patch.object(probe.check, "run", return_value={"hold": rows}):
            free = probe._free("unused", {"steps": [None]})
        self.assertEqual(free, {"lid.stl": {"assembled": ["removal path unverified"], "covers_off": []}})

    def test_lists_meshes_mates_rows_and_free_directions(self):
        code, data, text = probe_cli(folder())
        self.assertEqual(code, 0)
        self.assertEqual(data["meshes"]["a.stl"], {"size": [10.0, 10.0, 10.0], "volume": 1000.0, "bodies": 1})
        mate, = data["mates"]
        self.assertEqual((mate["a"], mate["b"], mate["row"]["gap"], mate["row"]["rank"]),
                         ("a.stl", "b.stl", fits.gap("slide", "PLA")[0], "published"))
        self.assertEqual(data["free"], {"a.stl": {"assembled": [], "covers_off": []}})
        self.assertEqual(data["missing"], [])
        self.assertIn("a.stl", text)

    def test_missing_part_is_listed_and_exit_is_still_0(self):
        d = folder()
        os.remove(f"{d}/a.stl")
        code, data, text = probe_cli(d)
        self.assertEqual((code, data["missing"]), (0, ["a.stl"]))
        self.assertIn("missing: a.stl", text)
        self.assertIn("not checked", data["free"])

    def test_free_part_shows_its_free_directions(self):
        d = tempfile.mkdtemp()
        joint = glue_key.build({"pegs": []})
        for name, mesh in joint["solids"].items():
            mesh.export(f"{d}/{name}.stl")
        for name, data_ in (("mates.json", joint["mates"]),
                            ("assembly.json", {"steps": joint["assembly"], "fixed": joint["fixed"]})):
            with open(f"{d}/{name}", "w") as f:
                json.dump(data_, f)
        _, data, _ = probe_cli(d)
        self.assertEqual(data["free"]["part.stl"]["assembled"], ["+x", "-x", "+y", "-y", "+z"])

    def test_no_mates_lists_meshes_only(self):
        d = folder()
        os.remove(f"{d}/mates.json")
        code, data, text = probe_cli(d)
        self.assertEqual((code, sorted(data["meshes"]), data["mates"]), (0, ["a.stl", "b.stl"], []))
        self.assertIn("no mates declared", text)

    def test_bought_parts_show_source_and_measure_first_list(self):
        d = folder()
        with open(f"{d}/assembly.json", "w") as f:
            json.dump({"steps": [{"add": ["b.stl"], "down": "-z"},
                                 {"add": ["a.stl", {"part": "bought:sg90", "pos": [50, 0, 0], "rot": [0, 0, 0]},
                                          {"part": "bought:fe-urt2", "pos": [99, 0, 0], "rot": [0, 0, 0]}]}],
                       "fixed": ["b.stl"]}, f)
        code, data, text = probe_cli(d)
        self.assertEqual(code, 0)
        self.assertEqual(data["bought"]["sg90"]["source"], "datasheet")
        self.assertEqual(data["bought"]["fe-urt2"], {"source": None, "measure_first": "USB-C socket position"})
        self.assertEqual(set(data["caliper"]), set(bought.load()["caliper"]))
        self.assertIn("measure it first", data["free"]["not checked"])

    def test_unreadable_registry_is_reported_and_nothing_else_is_written(self):
        from print_engineer import probe
        d = folder()
        real, bought.PATH = bought.PATH, os.path.join(d, "nowhere.json")
        try:
            data = probe.probe(d)
        finally:
            bought.PATH = real
        self.assertIn("bought-parts.json", data["problems"][0])
        self.assertEqual(sorted(data["meshes"]), ["a.stl", "b.stl"])
        before = set(os.listdir(d))
        probe_cli(d)
        self.assertEqual(set(os.listdir(d)) - before, {"probe.json", "probe.md"})

    def test_broken_json_is_reported_not_raised(self):
        d = folder()
        with open(f"{d}/mates.json", "w") as f:
            f.write("{")
        code, data, _ = probe_cli(d)
        self.assertEqual(code, 0)
        self.assertTrue(data["problems"])


TRIAL = os.path.join(HERE, "fixtures", "trial")
TRAVEL = {"ref": 31.8, "arm-a": 26.0, "arm-b": 28}     # from each trial drawer.json
# The torso's floor tab, one entry for every drawer. Box measured on torso.stl by cutting z sections through the bay
# floor (z 10.64..13.04): the U-slot outline is x +-3.6, y -2.33..18.27; hook top z 14.74. Box = that outline + 0.5 mm in
# x and y, from floor bottom to 2.0 above the hook top. thickness = bay floor 2.4; L 20, w 6: drawer plan decision 5.
TAB_FLEX = {"part": "torso.stl", "box": [[-4.1, -2.83, 10.64], [4.1, 18.77, 16.74]], "length_mm": 20, "thickness_mm": 2.4,
            "width_mm": 6, "material": "PLA", "layers": "along", "repeated": True, "bend_axis": "z"}


def trial(name="ref", flex=(TAB_FLEX,), lower=0.0, **motion):
    d = tempfile.mkdtemp()
    shutil.copy(os.path.join(TRIAL, "torso.stl"), d)
    drawer = trimesh.load(os.path.join(TRIAL, name, "drawer.stl"))
    drawer.apply_translation((0, 0, -lower))
    drawer.export(f"{d}/drawer.stl")
    with open(f"{d}/mates.json", "w") as f:
        json.dump([{"a": "torso.stl", "b": "drawer.stl", "kind": "slide", "material": "PLA"}], f)
    assembly(d, [["torso.stl"], ["drawer.stl"]], down="+z", fixed=["torso.stl"], covers=[], glued=[],
             motion={"drawer.stl": {"axis": "y", "travel": TRAVEL[name], **motion}}, **({"flex": list(flex)} if flex else {}))
    return d


class TrialDrawers(unittest.TestCase):
    def test_all_three_pass_wall_and_sweep(self):
        for name in TRAVEL:
            with self.subTest(name):
                d = trial(name)
                [row] = sweep.run(d)
                wall = printable.check_wall(f"{d}/drawer.stl")
                print(f"\n{name} sweep {row}\n{name} wall {wall}")
                self.assertEqual((row["status"], wall["status"], wall["thin_count"]), ("PASS", "PASS", 0))
                self.assertGreater(row["depth_mm"], 0.1)                      # the tab was really seen
                self.assertLess(row["strain_pct"], row["limit_pct"])
        self.assertEqual(printable.check_wall(os.path.join(TRIAL, "torso.stl"))["status"], "PASS")

    def test_check_py_carries_the_sweep_rows(self):
        code, out, data = cli(trial())
        self.assertEqual([r["status"] for r in data["sweep"]], ["PASS"], out)
        self.assertIn("PASS sweep drawer.stl", out)
        code, out, data = cli(trial(flex=()))
        self.assertEqual((code, data["status"], [r["status"] for r in data["sweep"]]), (1, "FAIL", ["FAIL"]), out)
        self.assertIn("jams", out)


class NoiseGuard(unittest.TestCase):
    def test_ref_and_torso_pass_wall_on_every_seed(self):
        for path in (os.path.join(TRIAL, "torso.stl"), os.path.join(TRIAL, "ref", "drawer.stl")):
            for seed in range(10):
                wall = printable.check_wall(path, seed=seed)
                self.assertEqual((wall["status"], wall["thin_count"]), ("PASS", 0), (path, seed, wall))


class Runtime(unittest.TestCase):
    def test_drawer_sweep_and_each_wall_check_are_fast(self):
        d = trial()
        start = time.time()
        sweep.run(d)
        self.assertLess(time.time() - start, 60)
        for part in ("torso.stl", "drawer.stl"):
            start = time.time()
            printable.check_wall(f"{d}/{part}")
            self.assertLess(time.time() - start, 10, part)


class WallSpeed(unittest.TestCase):
    def test_a_million_triangle_sphere_is_checked_in_under_60_s(self):
        mesh = trimesh.creation.icosphere(subdivisions=8, radius=40)
        self.assertGreater(len(mesh.faces), 1_000_000)
        with tempfile.TemporaryDirectory() as d:
            mesh.export(f"{d}/ball.stl")
            start = time.time()
            row = printable.check_wall(f"{d}/ball.stl")
            took = time.time() - start
        self.assertEqual(row["status"], "PASS", row)
        self.assertGreater(row["counted"], 19000, row)
        self.assertAlmostEqual(row["min_mm"], 80, delta=0.5)
        self.assertLess(took, 60)     # 0.7 s alone, 16 s under a loaded suite; trimesh's own ray path takes minutes

    def test_without_embreex_the_wall_fails_and_casts_no_ray(self):
        from trimesh.ray import ray_triangle
        real = trimesh.load

        def slow(*args, **kwargs):
            mesh = real(*args, **kwargs)
            mesh.ray = ray_triangle.RayMeshIntersector(mesh)  # what trimesh picks without embreex
            return mesh

        with tempfile.TemporaryDirectory() as d:
            trimesh.creation.box((10, 10, 10)).export(f"{d}/box.stl")
            with unittest.mock.patch.object(trimesh, "load", slow):
                row = printable.check_wall(f"{d}/box.stl")
        self.assertEqual((row["status"], row["counted"], row["why"]),
                         ("FAIL", 0, "embreex not installed (pip install embreex)"), row)


class Wall(unittest.TestCase):
    def wall(self, mesh):
        return printable.check_wall(f"{parts(p=mesh)}/p.stl")

    def test_slab_and_fin_fail_and_a_solid_passes(self):
        for mesh in (box(0, 20, 0, 20, 0, 0.5), box(0, 20, 0, 0.5, 0, 1.5)):
            wall = self.wall(mesh)
            self.assertEqual(wall["status"], "FAIL", wall)
            self.assertAlmostEqual(wall["min_mm"], 0.5, places=3)
            self.assertGreaterEqual(wall["thin_count"], 5)
            self.assertEqual(len(wall["min_xyz"]), 3)
        self.assertEqual(self.wall(box(0, 20, 0, 20, 0, 0.9))["status"], "PASS")

    def test_open_mesh_and_unchecked_wall_fail(self):
        mesh = box(0, 10, 0, 10, 0, 10)
        mesh.faces = mesh.faces[1:]
        self.assertIn("not watertight", self.wall(mesh)["why"])
        tetra = trimesh.Trimesh([[0, 0, 0], [10, 0, 0], [0, 10, 0], [0, 0, 10]],
                                [[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]])    # no two faces near opposite
        self.assertIn("wall not checked", self.wall(tetra)["why"])

    @needs_orca
    def test_printable_fails_on_a_thin_part(self):
        d = print_folder(mesh=box(0, 20, 0, 20, 0, 0.5))
        r = subprocess.run([*CLI, "printable", d], capture_output=True, text=True)
        with open(f"{d}/printable.json") as f:
            data = json.load(f)
        self.assertEqual((r.returncode, data["status"], data["walls"]["t.stl"]["status"]), (1, "FAIL", "FAIL"), r.stdout)
        self.assertIn("FAIL wall t.stl", r.stdout)


# a 10 x 10 slider 0.2 above a floor, sliding +x; the bump stands 0.3 into its path at x 12..13
BUMP = (12, 13, -1, 1, -0.1, 0.5)
BUMP_FLEX = {"part": "base.stl", "box": [[11, -2, -1], [14, 2, 1]], "length_mm": 20, "thickness_mm": 2.4, "width_mm": 2,
             "material": "PLA", "layers": "along", "repeated": True}


def bumped(bump=BUMP, flex=None, motion=None, extra=None, glued=()):
    base = box(-30, 40, -5, 5, -2, 0)
    if bump:
        base = trimesh.boolean.union([base, box(*bump)])
    meshes = dict(base=base, slider=box(-5, 5, -5, 5, 0.2, 4), **(extra or {}))
    d = parts(**meshes)
    assembly(d, [[f"{n}.stl" for n in meshes]], fixed=["base.stl"], glued=list(glued),
             motion={"slider.stl": motion or {"axis": "x", "travel": 20}}, **({} if flex is None else {"flex": flex}))
    return d


class Sweep(unittest.TestCase):
    def row(self, d):
        [row] = sweep.run(d)
        return row

    def test_mid_travel_bump_jams_and_without_it_passes(self):
        row = self.row(bumped())
        self.assertEqual(row["status"], "FAIL")
        self.assertIn("jams at x = 7.25 mm", row["why"])
        self.assertEqual(self.row(bumped(bump=None))["status"], "PASS")

    def test_declared_flex_is_judged_on_strain(self):
        row = self.row(bumped(flex=[BUMP_FLEX]))
        self.assertEqual((row["status"], row["depth_mm"], row["limit_pct"]), ("PASS", 0.3, 1.0), row)
        self.assertAlmostEqual(row["strain_pct"], 1.5 * 0.3 * 2.4 / 400 * 100, places=3)
        short = self.row(bumped(flex=[dict(BUMP_FLEX, length_mm=8)]))
        self.assertIn("over its strain limit", short["why"])
        across = self.row(bumped(flex=[dict(BUMP_FLEX, layers="across", length_mm=14)]))     # 0.55 %: over 0.5 only
        self.assertEqual((across["status"], across["limit_pct"]), ("FAIL", 0.5))

    def test_flex_box_that_does_not_hold_the_overlap_or_names_neither_part_jams(self):
        small = dict(BUMP_FLEX, box=[[11, -0.5, -1], [14, 2, 1]])
        other = dict(BUMP_FLEX, part="spare.stl")
        self.assertIn("jams", self.row(bumped(flex=[small]))["why"])
        d = bumped(flex=[other], extra={"spare": box(-30, -25, 20, 25, 0, 4)})
        self.assertIn("jams", self.row(d)["why"])

    def test_the_last_judged_step_is_travel_minus_0_01(self):
        wall = lambda x: (x, x + 2, -5, 5, -0.1, 4)     # the slider's front is at 5 + t
        self.assertEqual(self.row(bumped(bump=wall(24.9905)))["status"], "PASS")     # touched only past travel - 0.01
        self.assertIn("jams at x = 19.99 mm", self.row(bumped(bump=wall(24.98)))["why"])
        grid = {"axis": "x", "travel": 20.002}     # a 0.25 step (20.0) lies inside the last 0.01: not judged
        self.assertEqual(self.row(bumped(bump=wall(24.994), motion=grid))["status"], "PASS")

    def test_coupled_parts_are_not_swept_against_and_each_says_so(self):
        gear = box(12, 13, -5, 5, 0.5, 4)     # in the slider's path, not fixed
        motion = {"axis": "x", "travel": 20, "coupled": ["gear.stl"]}
        self.assertIn("slider.stl into gear.stl", self.row(bumped(bump=None, extra={"gear": gear}))["why"])
        mover, note = sweep.run(bumped(bump=None, extra={"gear": gear}, motion=motion))
        self.assertEqual((mover["part"], mover["status"]), ("slider.stl", "PASS"), mover)
        self.assertEqual((note["part"], note["status"], note["why"]),
                         ("slider.stl", "NOTE", "not swept against gear.stl (coupled drive)"), note)
        mover, _ = sweep.run(bumped(extra={"gear": gear}, motion=motion))     # the base bump is not coupled
        self.assertIn("slider.stl into base.stl", mover["why"])

    def test_a_note_row_does_not_fail_the_whole_check(self):
        d = trial(coupled=["gear.stl"])
        box(-1, 1, -20, -18, 20, 22).export(f"{d}/gear.stl")
        code, out, data = cli(d)
        self.assertEqual((code, data["status"], [r["status"] for r in data["sweep"]]), (0, "PASS", ["PASS", "NOTE"]), out)
        self.assertIn("not swept against gear.stl (coupled drive)", out)
        self.assertIn("0/2 sweep rows failed", out)

    def test_coupled_cannot_name_a_fixed_part(self):
        for d in (bumped(motion={"axis": "x", "travel": 20, "coupled": ["base.stl"]}),
                  trial(flex=(), coupled=["torso.stl"])):
            result = check.run(d)
            [row] = result["sweep"]
            self.assertEqual((result["status"], row["status"]), ("FAIL", "FAIL"), row)
            self.assertIn("coupled cannot name a fixed part", row["why"])

    def test_a_mover_joined_to_the_fixed_body_is_an_error(self):
        row = self.row(bumped(glued=[["base.stl", "slider.stl"]]))     # else it moves with the base and a jam passes
        self.assertEqual(row["status"], "FAIL", row)
        self.assertIn("glued or snapped to the fixed body", row["why"])

    def test_an_unknown_motion_key_is_an_error_that_names_it(self):
        result = check.run(trial(sgn=-1))     # a misspelt "sign" must not sweep the default way and pass
        [row] = result["sweep"]
        self.assertEqual((result["status"], row["status"]), ("FAIL", "FAIL"), row)
        self.assertIn("sgn", row["why"])
        self.assertIn("sgn", result["hold"][0]["why"])

    def test_a_part_snapped_to_the_mover_moves_with_it(self):
        base = trimesh.boolean.union([box(-30, 40, -5, 10, -2, 0), box(8, 9, 6, 8, -0.1, 4)])
        d = parts(base=base, slider=box(-5, 5, -5, 5, 0.2, 4), latch=box(-7, -4, 5, 8, 0.2, 4))
        assembly(d, [["base.stl", "slider.stl", "latch.stl"]], fixed=["base.stl"],
                 motion={"slider.stl": {"axis": "x", "travel": 20}})
        with open(f"{d}/mates.json", "w") as f:
            json.dump([{"a": "slider.stl", "b": "latch.stl", "kind": "snap", "feature": "cantilever", "length_mm": 20,
                        "thickness_mm": 2, "width_mm": 6, "material": "PLA", "layers": "along", "repeated": True,
                        "deflection_mm": 0.5, "force_n": None}], f)
        result = check.run(d)
        self.assertEqual([c["status"] for c in result["checks"]], ["PASS"], result["checks"])
        [row] = result["sweep"]
        self.assertEqual((row["part"], row["status"]), ("latch.stl+slider.stl", "FAIL"), row)
        self.assertIn("latch.stl into base.stl", row["why"])

    def test_coupled_cannot_name_a_part_of_the_fixed_body(self):
        row = self.row(bumped(bump=None, extra={"post": box(12, 13, -5, 5, 0.5, 4)}, glued=[["base.stl", "post.stl"]],
                              motion={"axis": "x", "travel": 20, "coupled": ["post.stl"]}))
        self.assertEqual(row["status"], "FAIL", row)
        self.assertIn("coupled cannot name a fixed part", row["why"])

    def test_flex_on_a_moving_part_is_an_error(self):
        row = self.row(bumped(flex=[dict(BUMP_FLEX, part="slider.stl")]))
        self.assertEqual(row["status"], "FAIL", row)
        self.assertIn("flex on a moving part is not followed", row["why"])

    def test_bend_axis_sets_the_depth(self):
        rib = (12, 13, -0.2, 0.2, -0.1, 1.2)     # 0.4 wide, 1.0 into the slider
        tall = dict(BUMP_FLEX, box=[[11, -2, -1], [14, 2, 2]])
        self.assertAlmostEqual(self.row(bumped(bump=rib, flex=[tall]))["depth_mm"], 0.4, delta=0.01)
        row = self.row(bumped(bump=rib, flex=[dict(tall, bend_axis="z")]))
        self.assertAlmostEqual(row["depth_mm"], 1.0, delta=0.01)
        self.assertAlmostEqual(row["strain_pct"], 0.9, delta=0.01)
        bad = self.row(bumped(flex=[dict(BUMP_FLEX, bend_axis="w")]))
        self.assertEqual(bad["status"], "FAIL", bad)
        self.assertIn("bend_axis", bad["why"])

    def test_bad_coupled_fails_closed(self):
        for bad in ("base.stl", ["no.stl"], ["slider.stl"], [1]):
            with self.subTest(bad=bad):
                row = self.row(bumped(motion={"axis": "x", "travel": 20, "coupled": bad}))
                self.assertEqual((row["part"], row["status"]), ("assembly.json", "FAIL"), row)

    def test_sign_minus_one_moves_the_other_way(self):
        left = (-13, -12, -1, 1, -0.1, 0.5)
        self.assertEqual(self.row(bumped(bump=left))["status"], "PASS")
        row = self.row(bumped(bump=left, motion={"axis": "x", "travel": 20, "sign": -1}))
        self.assertIn("jams at x = -7.25 mm", row["why"])
        bad = self.row(bumped(motion={"axis": "x", "travel": 20, "sign": 2}))
        self.assertIn("sign", bad["why"])

    def test_parts_glued_in_a_chain_move_with_the_mover(self):
        extra = {"mid": box(-5, 5, -5, 5, 4, 6), "tail": box(-5, 5, 8, 10, 0.2, 6)}    # only the tail reaches y 8..10
        post = (12, 13, 8, 10, -2, 3)
        glued = [["slider.stl", "mid.stl"], ["tail.stl", "mid.stl"]]
        row = self.row(bumped(bump=post, extra=extra, glued=glued))
        self.assertEqual((row["part"], row["status"]), ("mid.stl+slider.stl+tail.stl", "FAIL"), row)
        self.assertIn("tail.stl into base.stl", row["why"])

    def test_bad_flex_fails_closed(self):
        for bad in ({}, [dict(BUMP_FLEX, box=[[1, 1, 1], [0, 2, 2]])], [dict(BUMP_FLEX, part="no.stl")],
                    [dict(BUMP_FLEX, material="ABS")], [dict(BUMP_FLEX, extra=1)],
                    [{k: v for k, v in BUMP_FLEX.items() if k != "box"}]):
            with self.subTest(bad=bad):
                row = self.row(bumped(flex=bad))
                self.assertEqual((row["part"], row["status"]), ("assembly.json", "FAIL"), row)

    def test_trial_ref_without_flex_jams_and_lowered_ref_is_over_strained(self):
        self.assertIn("jams", self.row(trial(flex=()))["why"])
        row = self.row(trial(lower=1.3))
        print(f"\nlowered ref {row}")
        self.assertEqual(row["status"], "FAIL")
        self.assertGreater(row["depth_mm"], 1.11)
        self.assertIn("over its strain limit", row["why"])


def gltf(path):
    """(JSON document, {animation: {node: {channel path: (times, values, interpolation)}}}) of a .glb."""
    with open(path, "rb") as f:
        raw = f.read()
    length = int.from_bytes(raw[12:16], "little")
    doc, binary = json.loads(raw[20:20 + length]), raw[28 + length:]

    def read(index):
        acc = doc["accessors"][index]
        start = doc["bufferViews"][acc["bufferView"]].get("byteOffset", 0)
        width = {"SCALAR": 1, "VEC3": 3}[acc["type"]]
        out = np.frombuffer(binary, "<f4", acc["count"] * width, start)
        return out.reshape(-1, 3) if width == 3 else out

    clips = {}
    for anim in doc.get("animations", []):
        nodes = clips.setdefault(anim["name"], {})
        for c in anim["channels"]:
            sampler = anim["samplers"][c["sampler"]]
            nodes.setdefault(doc["nodes"][c["target"]["node"]]["name"], {})[c["target"]["path"]] = (
                read(sampler["input"]), read(sampler["output"]), sampler["interpolation"])
    return doc, clips


def stack(motion, glued=(), steps=(("a",), ("b",), ("c",)), down="+x"):
    """Three boxes in a row along x: a, b, c."""
    d = parts(a=box(0, 10, 0, 10, 0, 10), b=box(11, 21, 0, 10, 0, 10), c=box(22, 32, 0, 10, 0, 10))
    assembly(d, [[f"{n}.stl" for n in step] for step in steps], down=down, fixed=["a.stl"], glued=list(glued), motion=motion)
    return d


def stubs(cad_exit=0, start_exit=0):
    """A folder holding a `cad` that answers."""
    d = tempfile.mkdtemp()
    scripts = {"cad": f'#!/bin/sh\necho "$1 $2" >> {d}/calls\n'
                      f'[ "$1" = server ] && {{ [ {start_exit} = 0 ] || echo no start >&2; exit {start_exit}; }}\n'
                      f'[ {cad_exit} = 0 ] || {{ echo cad broke >&2; exit {cad_exit}; }}\n'
                      'echo \'{"url": "http://127.0.0.1:3245/x?t=1"}\'\n'}
    for name, text in scripts.items():
        with open(f"{d}/{name}", "w") as f:
            f.write(text)
        os.chmod(f"{d}/{name}", 0o755)
    return d


def validate(path, **env):
    return subprocess.run(["node", os.path.join(HERE, "gltf_validate.mjs"), path], capture_output=True, text=True,
                          env={**os.environ, **env})


def has_validator():
    if not shutil.which("node"):
        return False
    with tempfile.NamedTemporaryFile(suffix=".glb") as f:
        r = subprocess.run(["node", os.path.join(HERE, "gltf_validate.mjs"), f.name], capture_output=True, text=True)
    return r.returncode != 2


VALIDATOR = has_validator()
needs_validator = unittest.skipUnless(VALIDATOR, "Node.js or gltf-validator not installed")


class View(unittest.TestCase):
    PULL = "pull out: drawer.stl"

    def build(self, d, checks=None):
        out = f"{d}/view.glb"
        info = view.glb(d, out, checks)
        if VALIDATOR:       # test_gltf_validator_finds_no_error shows the skip when it is missing
            r = validate(out)
            self.assertEqual((r.returncode, r.stdout.strip()), (0, "errors: 0"), r.stdout + r.stderr)
        doc, clips = gltf(out)
        self.assertEqual(info["animations"], list(clips))
        return info, doc, clips

    def at(self, channel, t):
        times, values, _ = channel
        [i] = np.flatnonzero(np.isclose(times, t))
        return values[i]

    def test_trial_drawer_nodes_and_pull_out_path(self):
        info, doc, clips = self.build(trial())
        self.assertEqual(sorted(n["name"] for n in doc["nodes"] if "mesh" in n), ["drawer.stl", "torso.stl"])
        self.assertEqual(info["parts"], ["torso.stl", "drawer.stl"])
        self.assertGreater(info["triangles"], 0)
        self.assertEqual(list(clips), [self.PULL, "assembly"])
        self.assertEqual(list(clips[self.PULL]), ["drawer.stl"])     # the torso does not move
        move = clips[self.PULL]["drawer.stl"]["translation"]
        np.testing.assert_allclose(move[0], np.linspace(0, 4, 41), atol=1e-6)
        self.assertEqual(move[2], "LINEAR")
        for t, y in ((0, 0), (0.3, 31.8 * 0.104), (0.7, 31.8 * 0.45007), (1.5, 31.8), (2.5, 31.8), (4.0, 0)):
            np.testing.assert_allclose(self.at(move, t), (0, y, 0), atol=0.01, err_msg=str(t))     # smoothstep
        for anim in doc["animations"]:
            self.assertEqual(anim["extras"]["cad"]["kind"], "animation")
        self.assertEqual([a["extras"]["cad"]["duration"] for a in doc["animations"]], [4.0, 2 * 1.2 + 1.5])
        # one root turns Z-up mm into glTF Y-up m (else the viewer shows parts on their backs): part +z -> world +y
        [r] = doc["scenes"][doc.get("scene", 0)]["nodes"]
        root = doc["nodes"][r]
        self.assertEqual(root["scale"], [0.001] * 3)
        x, y, z, w = root["rotation"]
        self.assertEqual((y, z), (0, 0))
        rot = np.array([[1, 0, 0], [0, 1 - 2 * x * x, -2 * x * w], [0, 2 * x * w, 1 - 2 * x * x]])
        np.testing.assert_allclose(rot @ [0, 0, 1], [0, 1, 0], atol=1e-9)
        below, todo = set(), [r]
        while todo:
            i = todo.pop()
            below.add(i)
            todo += doc["nodes"][i].get("children", [])
        self.assertTrue({i for i, n in enumerate(doc["nodes"]) if "mesh" in n} <= below)

    def test_a_3mf_part_loads_as_the_checks_load_it(self):
        d = trial()
        trimesh.load(f"{d}/drawer.stl").export(f"{d}/drawer.3mf")
        os.remove(f"{d}/drawer.stl")
        for name in ("assembly.json", "mates.json"):
            with open(f"{d}/{name}") as f:
                text = f.read().replace("drawer.stl", "drawer.3mf")
            with open(f"{d}/{name}", "w") as f:
                f.write(text)
        info, _, clips = self.build(d)
        self.assertEqual(info["parts"], ["torso.stl", "drawer.3mf"])
        self.assertIn("pull out: drawer.3mf", clips)

    def test_sign_minus_one_pulls_the_other_way(self):
        _, _, clips = self.build(trial(sign=-1))
        np.testing.assert_allclose(self.at(clips[self.PULL]["drawer.stl"]["translation"], 1.5), (0, -31.8, 0), atol=0.01)

    def test_a_glued_or_snapped_companion_gets_the_movers_keys(self):
        motion = {"b.stl": {"axis": "z", "travel": 4}}
        snapped = [{"a": "c.stl", "b": "b.stl", "kind": "snap", "status": "PASS"}]
        for d, checks in ((stack(motion, glued=[["b.stl", "c.stl"]]), []), (stack(motion), snapped)):
            _, _, clips = self.build(d, checks)
            pull = clips["pull out: b.stl"]
            self.assertEqual(sorted(pull), ["b.stl", "c.stl"])
            np.testing.assert_array_equal(pull["b.stl"]["translation"][1], pull["c.stl"]["translation"][1])
        _, _, clips = self.build(stack(motion), [dict(snapped[0], status="FAIL")])     # a failed snap joins nothing
        self.assertEqual(list(clips["pull out: b.stl"]), ["b.stl"])

    def test_one_clip_per_body_named_by_its_first_sorted_motion(self):
        same = {"axis": "z", "travel": 4}
        _, _, clips = self.build(stack({"c.stl": same, "b.stl": same}, glued=[["c.stl", "b.stl"]]), [])
        self.assertEqual(list(clips), ["pull out: b.stl", "assembly"])

    def test_no_motion_gives_only_the_assembly(self):
        _, _, clips = self.build(stack({}), [])
        self.assertEqual(list(clips), ["assembly"])

    def test_one_step_keeps_the_pull_outs_and_drops_the_assembly(self):
        one = (("a", "b", "c"),)
        info, doc, clips = self.build(stack({"b.stl": {"axis": "z", "travel": 4}}, steps=one), [])
        self.assertEqual(list(clips), ["pull out: b.stl"])
        self.assertEqual(sorted(n["name"] for n in doc["nodes"] if "mesh" in n), ["a.stl", "b.stl", "c.stl"])
        info, doc, clips = self.build(stack({}, steps=one), [])
        self.assertEqual((info["animations"], clips), ([], {}))
        self.assertNotIn("animations", doc)     # an empty list is not allowed either
        self.assertEqual(len([n for n in doc["nodes"] if "mesh" in n]), 3)

    def test_assembly_hides_each_part_until_its_step_and_flies_it_in(self):
        _, doc, clips = self.build(stack({}), [])
        build = clips["assembly"]
        self.assertEqual(sorted(build), ["b.stl", "c.stl"])     # step 1 is there from the start and does not move
        far = 1.5 * 32                                          # 1.5 x the assembly's largest side (x: 0..32)
        for name, start, offset in (("b.stl", 1.2, (-far, 0, 0)), ("c.stl", 2.4, (0, 0, far))):     # down +x; last: from +z
            times, values, how = build[name]["scale"]
            self.assertEqual(how, "STEP")
            np.testing.assert_allclose(times, (0, start), atol=1e-6)
            np.testing.assert_array_equal(values, [(0, 0, 0), (1, 1, 1)])
            move = build[name]["translation"]
            np.testing.assert_allclose(move[0], start + np.linspace(0, 1, 11), atol=1e-6)
            np.testing.assert_allclose(move[1][0], offset, atol=1e-4)
            np.testing.assert_allclose(move[1][-1], (0, 0, 0), atol=1e-4)
            np.testing.assert_allclose(move[1][5], np.array(offset) / 2, atol=1e-4)
        self.assertAlmostEqual(doc["animations"][0]["extras"]["cad"]["duration"], 3 * 1.2 + 1.5)

    def test_a_bought_part_is_a_node(self):
        d = parts(a=box(0, 10, 0, 10, 0, 10))
        assembly(d, [["a.stl"], [{"part": "bought:sg90", "pos": [60, 0, 0], "rot": [0, 0, 0]}]], fixed=["a.stl"])
        info, doc, clips = self.build(d, [])
        self.assertIn("bought:sg90", [n["name"] for n in doc["nodes"] if "mesh" in n])
        self.assertEqual(list(clips["assembly"]), ["bought:sg90"])

    def test_over_the_triangle_cap_raises_with_the_count(self):
        d = parts(a=trimesh.creation.icosphere(subdivisions=8, radius=40), b=box(50, 60, 0, 10, 0, 10))
        assembly(d, [["a.stl"], ["b.stl"]], fixed=["a.stl"])
        with self.assertRaisesRegex(ValueError, "1310732"):
            view.glb(d, f"{d}/view.glb", [])
        self.assertFalse(os.path.exists(f"{d}/view.glb"))

    @needs_validator
    def test_gltf_validator_finds_no_error(self):
        d = trial()
        view.glb(d, f"{d}/view.glb")
        r = validate(f"{d}/view.glb")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "errors: 0"), r.stdout + r.stderr)

    @needs_validator
    def test_gltf_validator_goes_red_on_a_bad_file_and_exits_2_without_the_package(self):
        d = trial()
        view.glb(d, f"{d}/view.glb")
        with open(f"{d}/view.glb", "rb") as f:
            raw = f.read()
        self.assertIn(b'"min":[0.0]', raw)
        with open(f"{d}/bad.glb", "wb") as f:
            f.write(raw.replace(b'"min":[0.0]', b'"mix":[0.0]', 1))     # same length: a time input with no minimum
        r = validate(f"{d}/bad.glb")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertRegex(r.stdout, "errors: [1-9]")
        empty = tempfile.mkdtemp()
        r = validate(f"{d}/view.glb", HOME=empty, GLTF_VALIDATOR_DIR=empty)
        self.assertEqual((r.returncode, r.stderr.strip()), (2, "gltf-validator not found"), r.stdout + r.stderr)

    def test_link_rewrites_to_the_public_address_and_raises_when_cad_fails(self):
        bin_ = stubs()
        env = {"CAD_BIN": f"{bin_}/cad", "VIEWER_PUBLIC_URL": "https://h:8449"}
        with unittest.mock.patch.dict(os.environ, env):
            self.assertEqual(view.link("x.glb"), "https://h:8449/x?t=1")
        with open(f"{bin_}/calls") as f:     # `status` exits 0 on a stopped server, so start is always run
            self.assertEqual(f.read().splitlines(), ["server start", "viewer --no-open"])
        with unittest.mock.patch.dict(os.environ, {"CAD_BIN": f"{stubs(start_exit=1)}/cad"}):
            with self.assertRaisesRegex(RuntimeError, "no start"):
                view.link("x.glb")
        with unittest.mock.patch.dict(os.environ, dict(env, VIEWER_PUBLIC_URL="")):
            self.assertEqual(view.link("x.glb"), "http://127.0.0.1:3245/x?t=1")
        with unittest.mock.patch.dict(os.environ, {"CAD_BIN": f"{stubs(cad_exit=1)}/cad"}):
            with self.assertRaisesRegex(RuntimeError, "cad broke"):
                view.link("x.glb")

    def run_check(self, d, on, bin_, **env):
        env = {**os.environ, "PATH": bin_ + os.pathsep + os.environ["PATH"], "CAD_BIN": f"{bin_}/cad",
               "VIEWER_PUBLIC_URL": "", "ENG_VIEW": "1" if on else "0", **env}
        return subprocess.run([*CLI, "check", d], capture_output=True,
                              text=True, env=env)

    def test_check_py_with_eng_view_0_writes_no_view(self):
        d, bin_ = trial(), stubs()
        r = self.run_check(d, False, bin_)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("VIEW", r.stdout)
        self.assertFalse(os.path.exists(f"{d}/view.glb") or os.path.exists(f"{bin_}/calls"))

    def test_check_py_views_on_pass_and_on_fail(self):
        for code, d in ((0, trial()), (1, trial(flex=()))):
            r = self.run_check(d, True, stubs(), VIEWER_PUBLIC_URL="https://h:8449")
            self.assertEqual(r.returncode, code, r.stdout + r.stderr)
            self.assertIn("VIEW https://h:8449/x?t=1\n", r.stdout)
            self.assertNotIn("VIEW is a local link", r.stdout)
            self.assertTrue(os.path.exists(f"{d}/view.glb"))

    def test_a_local_link_says_it_is_local(self):
        r = self.run_check(trial(), True, stubs())      # VIEWER_PUBLIC_URL unset: cad's 127.0.0.1 link
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("VIEW http://127.0.0.1:3245/x?t=1\nVIEW is a local link", r.stdout)

    def test_a_view_failure_does_not_change_the_exit_code_and_main_never_views(self):
        d, bin_ = trial(), stubs(cad_exit=1)
        r = self.run_check(d, True, bin_)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("VIEW skipped: RuntimeError: cad broke", r.stdout)
        d = trial()
        with unittest.mock.patch.object(view, "glb") as glb, unittest.mock.patch.object(view, "link") as served:
            with unittest.mock.patch.dict(os.environ, {"PATH": bin_ + os.pathsep + os.environ["PATH"], "ENG_VIEW": "1"}):
                self.assertEqual(check.main(d), 0)
        glb.assert_not_called()
        served.assert_not_called()


class LimitsUnchanged(unittest.TestCase):
    """The numbers as they stood before the wall and sweep checks: none may move to let a part pass."""

    def test_limits(self):
        self.assertEqual(strength.STRAIN_LIMIT, {"PLA": {False: 2.0, True: 1.0}, "PETG": {False: 4.0, True: 2.0}})
        self.assertEqual((strength.MATERIAL_MPA, strength.SAFETY_FACTOR), ({"PLA": 50.0, "PETG": 45.0}, 2.0))
        self.assertEqual((slop.OVERLAP_MM3, slop.SEARCH_MM, slop.STEP_MM), (1e-3, 3.0, 0.25))
        self.assertEqual(fits.TIGHT_MIN, {"glue": 0.0, "slide": 0.05, "rotate": 0.05, "print-in-place": 0.20,
                                          "pivot-hold": 0.05})
        self.assertEqual(fits.HEADROOM_MM, 0.04)
        pinned = {("glue", "PLA"): (0.15, 0.30), ("slide", "PLA"): (0.30, 0.45), ("rotate", "PLA"): (0.30, 0.45),
                  ("rotate", "PETG-CF"): (0.275, 0.45), ("pivot-hold", "PLA"): (0.20, 0.47),
                  ("print-in-place", "PLA"): (0.71, 0.85), ("printer-error", "any"): (0.1, None)}
        have = {(r.kind, r.material): (r.gap, r.loose_limit) for r in fits.ROWS}      # an appended row does not go red
        self.assertEqual({k: have.get(k) for k in pinned}, pinned)
        self.assertEqual((printable.BRIDGE_MAX_MM, printable.SAMPLE_MM), (10, 0.4))
        self.assertEqual((bridges.BELOW, bridges.DOWN_NZ), ((0.05, 0.15, 0.25), -0.7072))
        self.assertEqual(printable.MIN_WALL_MM, 0.8)


if __name__ == "__main__":
    unittest.main()
