"""calibrate plate / calibrate record: geometry, the rows written, the refusals."""
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys

import pytest
import trimesh

from print_engineer import calibrate, fits, orca, printable, slop

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ROOT, "tests", "fixtures", "calibrate")


def pe(*args, env=None):
    return subprocess.run([sys.executable, "-m", "print_engineer", *args], cwd=ROOT, capture_output=True, text=True,
                          env={**os.environ, **(env or {})})


@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    d = tmp_path_factory.mktemp("plate")
    calibrate.make_plate(str(d))
    return str(d)


@pytest.fixture
def fresh(plate, tmp_path, monkeypatch):
    """A copy of the plate folder (results.json blank) and a user file path that does not exist yet."""
    d = str(tmp_path / "plate")
    shutil.copytree(plate, d)
    monkeypatch.setenv("PRINT_ENGINEER_FITS", str(tmp_path / "cfg" / "fits.json"))
    return d


def fill(d, *fixtures, **extra):
    path = os.path.join(d, "results.json")
    data = json.load(open(path))
    for name in fixtures:
        for k, v in json.load(open(os.path.join(FIX, name))).items():
            if isinstance(v, dict):
                data[k].update(v)
            elif not k.startswith("_"):
                data[k] = v
    data.update(extra)
    json.dump(data, open(path, "w"))
    return path


def user_file():
    return fits.user_path()


# ---------------------------------------------------------------- G5 geometry
def test_geometry_frame_and_slider_are_one_body(plate):
    for name in ("frame/frame.stl", "slider/slider.stl"):
        m = trimesh.load(os.path.join(plate, name), force="mesh")
        assert m.is_watertight and len(m.split(only_watertight=False)) == 1, name


def off_labels(frame):
    return [(c.id, c.gap) for c in calibrate.build_frame()[1]
            if c.gap and abs(slop.check_mate(c.gauge, calibrate._local(frame, c), "rotate", "PLA")["gap"] - c.gap) > 0.01]


def test_geometry_every_coupon_gap_is_its_label(plate):
    assert off_labels(slop.load(os.path.join(plate, "frame", "frame.stl"))) == []


def test_geometry_a_hole_drawn_at_the_wrong_gap_is_found(monkeypatch):
    real = calibrate._zcyl
    monkeypatch.setattr(calibrate, "_zcyl", lambda x, y, d, *a, **k: real(x, y, d + 0.1 if (x, y) == (60, 104) else d, *a, **k))
    bad = slop.manifold(calibrate._stl(calibrate.build_frame()[0]))
    assert off_labels(bad) == [("round_z/0.25", 0.25)]


def test_geometry_circles_lose_at_most_five_microns():
    for d in (1, 1.75, 2.5, 3, 5, 10, 20):
        n = calibrate.segments(d)
        assert d * (1 - math.cos(math.pi / n)) / 2 <= 0.005 + 1e-12
        assert d * (1 - math.cos(math.pi / (n - 1))) / 2 > 0.005 or n == 6


def test_geometry_plate_holds_every_part_inside_the_bed(plate):
    m = trimesh.load(os.path.join(plate, "plate.stl"), force="mesh")
    bodies = m.split(only_watertight=False)
    assert len(bodies) == 3 + 2 * len(calibrate.LONG_GAPS)     # frame, slider, peg, then the pivot pairs
    assert (m.bounds[1][:2] - m.bounds[0][:2]).max() <= calibrate.BED_MM
    want = sum(trimesh.load(os.path.join(plate, f), force="mesh").volume for f in calibrate.FILES[:3]) + sum(
        trimesh.load(os.path.join(plate, f), force="mesh").volume for f in calibrate.pivot_files())
    assert sum(b.volume for b in bodies) == pytest.approx(want, rel=1e-4)


def test_geometry_folders_carry_print_assembly_and_mates(plate):
    for sub in ("frame", "slider", "peg", "pivots"):
        for name in ("print.json", "assembly.json", "mates.json"):
            assert os.path.isfile(os.path.join(plate, sub, name)), (sub, name)
    assert json.load(open(os.path.join(plate, "frame", "mates.json"))) == []
    assert len(json.load(open(os.path.join(plate, "pivots", "mates.json")))) == len(calibrate.LONG_GAPS)


def test_geometry_results_template_carries_the_hashes(plate):
    block = json.load(open(os.path.join(plate, "results.json")))["plate"]
    for name, digest in block["sha256"].items():
        assert hashlib.sha256(open(os.path.join(plate, name), "rb").read()).hexdigest() == digest


# ---------------------------------------------------------------- G8 record
def row(kind, material="PLA"):
    return next(r for r in fits.read_user(user_file()).rows if (r.kind, r.material) == (kind, material))


def test_record_7dec_pivots_give_the_shipped_pivot_numbers(fresh):
    path = fill(fresh, "results-7dec-pla.json")
    out = calibrate.record(path)
    r = row("pivot-hold")
    assert (r.gap, r.loose_limit, r.tight_min) == (0.20, 0.47, 0.06), out
    assert r.source == "Bambu Lab A1 0.4mm 0.2mm Generic PLA @BBL A1 2026-12-07 calibrate plate"
    assert "NOTE holes not measured: size-free error used" in out


def test_record_synthetic_petg_cf_rotate_and_press(fresh, monkeypatch):
    d = fresh
    path = os.path.join(d, "results.json")
    block = json.load(open(path))["plate"]
    block["material"] = "PETG-CF"
    block["seal"] = calibrate.seal(block)
    data = json.load(open(path))
    data["plate"] = block
    json.dump(data, open(path, "w"))
    fill(d, "results-synthetic-petg-cf.json")
    calibrate.record(path)
    assert row("rotate", "PETG-CF").gap == 0.30
    assert row("press", "PETG-CF").gap == 0.15
    assert row("press", "PETG-CF").moving is False


def test_record_rotate_needs_both_orientations(fresh):
    path = fill(fresh, "results-synthetic-petg-cf.json")
    data = json.load(open(path))
    data["round_xy"].update({"0.30": "loose", "0.35": "loose", "0.40": "loose"})      # horizontal pin is loose where vertical turns
    json.dump(data, open(path, "w"))
    calibrate.record(path)
    assert not any(r.kind == "rotate" for r in fits.read_user(user_file()).rows) or row("rotate").gap != 0.30


@pytest.mark.parametrize("edit,message", [
    (lambda d: d["plate"].update(material="PETG"), "plate block was edited"),
    (lambda d: d["round_z"].update({"0.10": "tight"}), "is not one of"),
    (lambda d: d.update(date="2026-13-40"), "date"),
    (lambda d: d.update(pin_measured_mm=2.1), "pin_measured_mm"),
    (lambda d: d["holes"].update({"10": "12"}), "more than 1 mm"),
    (lambda d: d["round_z"].update({"0.15": "turns", "0.20": "no-entry", "0.25": "turns"}), "re-test 0.20"),
])
def test_record_refusals_exit_2_and_leave_the_user_file_alone(fresh, edit, message):
    path = fill(fresh, "results-synthetic-petg-cf.json")
    pre = os.path.join(os.path.dirname(user_file()))
    os.makedirs(pre, exist_ok=True)
    open(user_file(), "w").write(json.dumps({"version": 1, "rows": [], "holes": [], "slicer": []}))
    before = open(user_file(), "rb").read()
    data = json.load(open(path))
    edit(data)
    json.dump(data, open(path, "w"))
    done = pe("calibrate", "record", path, env={"PRINT_ENGINEER_FITS": user_file()})
    assert done.returncode == 2 and message in done.stderr, done.stderr
    assert len(done.stderr.strip().splitlines()) == 1
    assert open(user_file(), "rb").read() == before


def test_record_refuses_a_changed_stl(fresh):
    path = fill(fresh, "results-7dec-pla.json")
    with open(os.path.join(fresh, "frame", "frame.stl"), "ab") as f:
        f.write(b" ")
    with pytest.raises(calibrate.CalibrateError, match="changed since the plate was made"):
        calibrate.record(path)
    assert not os.path.exists(user_file())


def test_record_a_second_run_replaces_prints_the_change_and_keeps_the_old_file(fresh):
    path = fill(fresh, "results-7dec-pla.json")
    calibrate.record(path)
    first = open(user_file(), "rb").read()
    data = json.load(open(path))
    data["pivots"].update({"0.10": "seized", "0.15": "holds", "0.20": "floppy", "0.25": "floppy"})
    json.dump(data, open(path, "w"))
    out = calibrate.record(path)
    assert any(re.search(r"pivot-hold/PLA 0\.2 -> 0\.15", line) for line in out), out
    assert open(user_file() + ".previous", "rb").read() == first
    assert len([r for r in fits.read_user(user_file()).rows if r.kind == "pivot-hold"]) == 1


def test_record_single_good_gap_with_pairs_is_a_valid_row_or_a_refusal(fresh):
    path = fill(fresh, "results-7dec-pla.json", filament_profile="Generic PLA @BBL A1", pin_measured_mm=1.75,
                square_z={"0.15": "press", "0.20": "slides", "0.25": "loose"})
    data = json.load(open(path))
    data["holes"].update({"1": "0.56", "2": "1.74", "5": "4.83"})
    json.dump(data, open(path, "w"))
    try:
        calibrate.record(path)
    except calibrate.CalibrateError as e:
        assert "narrower than the printed error band" in str(e) or "re-test" in str(e)
        return
    user = fits.read_user(user_file())
    assert not fits.table_errors(user.rows + [r for r in fits.ROWS if (r.kind, r.material, r.size) not in {fits.key(u) for u in user.rows}])


def test_record_slicer_numbers_are_written_as_advice_only(fresh):
    path = fill(fresh, "results-7dec-pla.json")
    data = json.load(open(path))
    data["frame"].update({"outer_x_mm": 99.7, "outer_y_mm": 99.8, "bar_bottom_mm": 10.3, "bar_top_mm": 9.9})
    data["holes"].update({"10": "9.7"})
    json.dump(data, open(path, "w"))
    out = calibrate.record(path)
    s = fits.read_user(user_file()).slicer[0]
    assert s["shrink_x_pct"] == 0.3 and s["elephant_foot_mm"] == 0.2 and s["hole_comp_10mm_mm"] == 0.15
    assert any("not both" in line for line in out)


# ---------------------------------------------------------------- G12 end to end, G9
def test_end_to_end_plate_record_check(tmp_path):
    t = str(tmp_path / "T")
    cfg = {"PRINT_ENGINEER_FITS": str(tmp_path / "T" / "fits.json")}
    assert pe("calibrate", "plate", t, "--material", "PLA").returncode == 0
    path = fill(t, "results-synthetic-petg-cf.json")
    assert pe("calibrate", "record", path, env=cfg).returncode == 0, "record failed"
    mine = pe("check", "examples/from-a-request/design", env=cfg).stdout
    assert "2026-12-03 calibrate plate" in mine, mine
    assert "rotate/PLA" not in "".join(l for l in mine.splitlines() if l.startswith("NOTE fits"))
    plain = pe("check", "examples/from-a-request/design").stdout
    assert "rotate/PLA" in "".join(l for l in plain.splitlines() if l.startswith("NOTE fits"))      # the control: shipped row = unmeasured
    assert "2026-12-03 calibrate plate" not in plain


def test_calibrate_never_reads_a_check_result():
    hit = re.compile(r"import.*\bcheck\b|check\.json")
    src = open(os.path.join(ROOT, "print_engineer", "calibrate.py")).read()
    assert not [l for l in src.splitlines() if hit.search(l)]
    assert hit.search("from print_engineer import check")          # the grep finds a planted import


def _one_pair(plate, tmp_path, label="g20", gap="g20"):
    """A pivots folder holding only the `gap` pair, its files named as `label`: the 0.20 pair alone is the fast check."""
    import json
    import shutil
    d = tmp_path / f"p{label}{gap}"
    d.mkdir()
    for role in ("arm", "fork"):
        shutil.copy(os.path.join(plate, "pivots", f"{role}_{gap}.stl"), d / f"{role}_{label}.stl")
    (d / "mates.json").write_text(json.dumps([{"a": f"arm_{label}.stl", "b": f"fork_{label}.stl", "kind": "pivot-hold", "material": "PLA"}]))
    (d / "assembly.json").write_text(json.dumps({"steps": [{"add": [f"fork_{label}.stl", f"arm_{label}.stl"]}], "fixed": [f"fork_{label}.stl"]}))
    return str(d)


def test_check_on_the_plate_folders(plate, tmp_path):
    """G7: frame and slider pass (one part); the 0.20 pivot pair prints the committed output; a pair at another gap does not."""
    env = {"ENG_VIEW": "0", "PRINT_ENGINEER_FITS": os.path.join(plate, "none.json")}
    for sub in ("frame", "slider", "peg"):
        assert pe("check", os.path.join(plate, sub), env=env).returncode == 0
    want = open(os.path.join(FIX, "pivots-check.txt")).read()
    good = pe("check", _one_pair(plate, tmp_path), env=env)
    assert good.returncode == 0 and good.stdout + good.stderr == want
    wrong = pe("check", _one_pair(plate, tmp_path, gap="g10"), env=env)
    assert wrong.stdout + wrong.stderr != want


# ---------------------------------------------------------------- fix round 1
def test_fix1_zero_hole_error_does_not_break_check(fresh):
    path = fill(fresh, "results-7dec-pla.json")
    data = json.load(open(path))
    data["holes"].update({"20": "20.0"})
    json.dump(data, open(path, "w"))
    calibrate.record(path)
    out = pe("check", "examples/from-a-request/design", env={"PRINT_ENGINEER_FITS": user_file()}).stdout
    assert "ManifoldError" not in out and not re.search(r"FAIL (hold|entry)", out), out


def set_material(path, material):
    data = json.load(open(path))
    data["plate"]["material"] = material
    data["plate"]["seal"] = calibrate.seal(data["plate"])
    json.dump(data, open(path, "w"))


def edit(path, fn):
    data = json.load(open(path))
    fn(data)
    json.dump(data, open(path, "w"))


def square_mate(folder, gap, material):
    c = calibrate._coupons()[f"square_z/{gap}"]
    frame = slop.load(os.path.join(folder, "frame", "frame.stl"))
    return slop.check_mate(c.gauge, calibrate._local(frame, c), "slide", material)


def pivot_mate(folder, g):
    arm, fork = (slop.load(os.path.join(folder, "pivots", f"{r}_g{g}.stl")) for r in ("arm", "fork"))
    return slop.check_mate(arm, fork, "pivot-hold", "PLA")


def test_fix2a_blank_second_record_keeps_pairs_so_a_floppy_pair_still_fails(fresh):
    path = fill(fresh, "results-7dec-pla.json", pivots={"0.10": "", "0.15": "", "0.20": "holds", "0.25": "holds", "0.30": "floppy"})
    edit(path, lambda d: d["holes"].update({"10": "9.6", "20": "19.6"}))
    calibrate.record(path)
    edit(path, lambda d: (d["holes"].update({"10": "", "20": ""}), d["pivots"].update({"0.20": "", "0.25": "", "0.30": ""}),
                          d["square_z"].update({"0.15": "press", "0.20": "slides", "0.25": "slides", "0.30": "slides", "0.35": "loose"})))
    calibrate.record(path)
    user = fits.read_user(user_file())
    assert {h["nominal_mm"] for h in user.holes} == {10.0, 20.0}
    assert pivot_mate(fresh, "30")["status"] == "FAIL"


def test_fix2b_a_material_without_pairs_is_not_judged_with_another_materials_pairs(fresh):
    path = fill(fresh, "results-7dec-pla.json")
    edit(path, lambda d: d["holes"].update({"10": "9.6", "20": "19.6"}))
    calibrate.record(path)
    set_material(path, "PETG")
    edit(path, lambda d: (d["holes"].update({"10": "", "20": ""}), d["pivots"].update({"0.20": "", "0.25": "", "0.30": ""}),
                          d["square_z"].update({"0.15": "press", "0.20": "slides", "0.25": "slides", "0.30": "loose"})))
    calibrate.record(path)
    assert fits.error_basis(row("slide", "PETG")) == fits.printer_error()   # no PETG pairs: today's printer-error value is saved
    assert square_mate(fresh, "0.20", "PETG")["status"] == "PASS"


def test_fix2c_a_pla_plate_records_after_a_petg_row_without_pairs(fresh):
    path = fill(fresh, "results-7dec-pla.json", square_z={"0.15": "press", "0.20": "slides", "0.25": "slides", "0.30": "loose"})
    set_material(path, "PETG")
    calibrate.record(path)
    petg = row("slide", "PETG")
    set_material(path, "PLA")
    edit(path, lambda d: (d["pivots"].update({"0.20": "", "0.25": "", "0.30": ""}), d["square_z"].update({"0.15": "", "0.20": "", "0.25": "", "0.30": ""}),
                          d["holes"].update({"10": "9.6", "20": "19.6"})))
    done = pe("calibrate", "record", path, env={"PRINT_ENGINEER_FITS": user_file()})
    assert done.returncode == 0, done.stderr
    user = fits.read_user(user_file())
    assert {(h["material"], h["nominal_mm"]) for h in user.holes} == {("PLA", 10.0), ("PLA", 20.0)}
    assert row("slide", "PETG") == petg


def test_fix3_slider_goes_fully_into_every_dovetail_slot_both_ways_round(plate):
    frame = slop.load(os.path.join(plate, "frame", "frame.stl"))
    slider = slop.load(os.path.join(plate, "slider", "slider.stl"))
    t = calibrate.TONGUE_X
    for i, g in enumerate(calibrate.LONG_GAPS):
        x = -16 + 22 * i
        for name, turned, dx in (("end over end", slider.rotate((180, 0, 0)), x - t), ("sideways", slider.rotate((0, 180, 0)), x + t)):
            assert (turned.translate((dx, -12, 13)) ^ frame).volume() < 0.5, (g, name)


def test_fix3_peg_goes_through_every_square_hole_that_should_take_it(plate):
    frame = slop.load(os.path.join(plate, "frame", "frame.stl"))
    peg = slop.load(os.path.join(plate, "peg", "peg.stl")).rotate((90, 0, 0))     # stood up, chamfered end down
    b = peg.bounding_box()      # (xmin, ymin, zmin, xmax, ymax, zmax)
    for c in (c for c in calibrate.build_frame()[1] if c.section == "square_z" and c.gap >= 0.15):
        x, y = c.center
        posed = peg.translate((x - (b[0] + b[3]) / 2, y - (b[1] + b[4]) / 2, -2 - b[2]))
        assert (posed ^ frame).volume() < 0.5, c.id


def test_round2_every_printed_body_stands_on_the_bed(plate):
    for name in ("frame/frame.stl", "slider/slider.stl", "peg/peg.stl", "plate.stl", *calibrate.pivot_files()):
        m = trimesh.load(os.path.join(plate, name), force="mesh")
        assert abs(m.bounds[0][2]) <= 0.01, name
    for body in trimesh.load(os.path.join(plate, "plate.stl"), force="mesh").split(only_watertight=False):
        assert body.bounds[0][2] <= 0.01, body.bounds


@pytest.mark.skipif(orca.find() is None, reason="OrcaSlicer not installed")
def test_round2_slider_and_peg_folders_pass_printable(plate):
    for sub in ("slider", "peg"):
        result = printable.run(os.path.join(plate, sub))
        assert result["status"] == "PASS", (sub, result)


def test_fix4_oversize_hole_gives_negative_compensation(fresh):
    path = fill(fresh, "results-7dec-pla.json")
    edit(path, lambda d: d["holes"].update({"10": "10.2"}))
    calibrate.record(path)
    assert fits.read_user(user_file()).slicer[0]["hole_comp_10mm_mm"] == -0.1


def test_fix4_the_named_edge_nominal_is_the_frame_geometry(plate):
    frame = trimesh.load(os.path.join(plate, "frame", "frame.stl"), force="mesh")
    x = frame.section(plane_origin=[0, 104, 2.5], plane_normal=[0, 1, 0]).bounds[:, 0]
    assert abs((x[1] - x[0]) - calibrate.outer_x_nominal()) <= 0.05


@pytest.mark.parametrize("edit,message,ok", [
    (lambda d: d["frame"].update(outer_x_mm=154.0), "outer_x_mm", False),
    (lambda d: d["frame"].update(outer_x_mm=100.2), "", True),
    (lambda d: d["frame"].update(bar_top_mm=10.0, bar_bottom_mm=12.5), "elephant foot", False),
    (lambda d: d["frame"].update(outer_x_mm="nan"), "not a number", False),
])
def test_fix4_slicer_numbers_are_range_checked(fresh, edit, message, ok):
    path = fill(fresh, "results-7dec-pla.json")
    edit_ = json.load(open(path))
    edit(edit_)
    json.dump(edit_, open(path, "w"))
    done = pe("calibrate", "record", path, env={"PRINT_ENGINEER_FITS": user_file()})
    if ok:
        assert done.returncode == 0, done.stderr
        assert fits.read_user(user_file()).slicer[0]["shrink_x_pct"] == -0.2
    else:
        assert done.returncode == 2 and message in done.stderr and len(done.stderr.strip().splitlines()) == 1, done.stderr
        assert not os.path.exists(user_file())


def test_fix8_bad_input_is_one_line_and_exit_2(fresh, tmp_path):
    afile = tmp_path / "afile"
    afile.write_text("x")
    done = pe("calibrate", "plate", str(afile / "x"))
    assert done.returncode == 2 and len(done.stderr.strip().splitlines()) == 1 and "Traceback" not in done.stderr, done.stderr
    for edit_fn in (lambda d: d["holes"].update({"10": "nan"}), lambda d: d["holes"].update({"10": "inf"}),
                    lambda d: d.update(pin_measured_mm="nan"), lambda d: d["frame"].update(outer_x_mm="inf")):
        path = fill(fresh, "results-7dec-pla.json", round_z={"0.30": "turns"}, pin_measured_mm=1.75)
        edit(path, edit_fn)
        done = pe("calibrate", "record", path, env={"PRINT_ENGINEER_FITS": user_file()})
        assert done.returncode == 2 and len(done.stderr.strip().splitlines()) == 1 and "Traceback" not in done.stderr, done.stderr
        assert not os.path.exists(user_file())


@pytest.mark.parametrize("name", ["plate.stl", "frame", "slider", "peg", "pivots", "results.json"])
def test_fix9_plate_refuses_a_folder_that_already_holds_any_output(tmp_path, name):
    d = tmp_path / "mine"
    d.mkdir()
    (d / name).mkdir() if "." not in name else (d / name).write_text("mine")
    done = pe("calibrate", "plate", str(d))
    assert done.returncode == 2 and str(d / name) in done.stderr and len(done.stderr.strip().splitlines()) == 1, done.stderr
    assert sorted(os.listdir(d)) == [name]


def test_fix10_not_in_order_message_shows_every_section_that_took_part(fresh):
    path = fill(fresh, "results-7dec-pla.json", pin_measured_mm=1.75,
                round_z={"0.20": "turns", "0.25": "turns", "0.30": "turns"}, round_xy={"0.20": "turns", "0.25": "press", "0.30": "turns"})
    with pytest.raises(calibrate.CalibrateError) as e:
        calibrate.record(path)
    assert "0.25 turns/press" in str(e.value), e.value


# ---- fix round 2, A: one error per row, pairs only read by record
def test_r2a_a_hole_only_record_does_not_change_a_recorded_rows_verdict(fresh):
    path = fill(fresh, "results-7dec-pla.json")
    edit(path, lambda d: d["holes"].update({"10": "9.8"}))
    calibrate.record(path)
    before = (pivot_mate(fresh, "20")["tight"], pivot_mate(fresh, "20")["loose"], pivot_mate(fresh, "20")["status"])
    edit(path, lambda d: (d["pivots"].update({"0.20": "", "0.25": "", "0.30": ""}), d["holes"].update({"10": "", "20": "19.4"})))
    calibrate.record(path)
    after = pivot_mate(fresh, "20")
    assert (after["tight"], after["loose"], after["status"]) == before and before[2] == "PASS"


def test_r2a_row_basis_is_the_interpolated_error_at_its_own_pin_size(fresh):
    path = fill(fresh, "results-7dec-pla.json", round_z={"0.30": "turns", "0.35": "turns"}, round_xy={"0.30": "turns", "0.35": "turns"},
                pin_measured_mm=1.75)
    edit(path, lambda d: d["holes"].update({"1": "0.6", "2": "1.8", "20": "19.6"}))
    calibrate.record(path)
    pairs = fits.read_user(user_file()).holes
    assert row("rotate").extra["error_basis_mm"] == pytest.approx(fits._pair_error(pairs, "PLA", calibrate.FILAMENT_MM), abs=1e-6)
    assert row("pivot-hold").extra["error_basis_mm"] == pytest.approx(fits._pair_error(pairs, "PLA", 2 * calibrate.pivot.CONE_R), abs=1e-6)
    assert row("rotate").extra["error_basis_mm"] != row("pivot-hold").extra["error_basis_mm"]


def test_r2a_a_hand_written_row_does_not_block_a_hole_only_record_and_shipped_rows_still_pass(fresh):
    os.makedirs(os.path.dirname(user_file()))
    json.dump({"version": 1, "slicer": [], "holes": [], "rows": [
        {"kind": "glue", "material": "PETG", "gap": 0.15, "loose_limit": 0.30, "source": "mine", "rank": "a1"}]}, open(user_file(), "w"))
    path = fill(fresh, "results-7dec-pla.json")
    set_material(path, "PETG")
    edit(path, lambda d: (d["pivots"].update({"0.20": "", "0.25": "", "0.30": ""}), d["holes"].update({"10": "9.76", "20": "19.76"})))
    calibrate.record(path)
    assert row("glue", "PETG").gap == 0.15
    assert fits.printer_error() == 0.1


# ---- fix round 2, C: hole merge key is the exact number
def _store_holes(*pairs):
    os.makedirs(os.path.dirname(user_file()), exist_ok=True)
    json.dump({"version": 1, "rows": [], "slicer": [], "holes": [
        {"material": "PLA", "nominal_mm": n, "measured_mm": m, "source": "t"} for n, m in pairs]}, open(user_file(), "w"))


def test_r2c_distinct_close_nominals_both_survive_a_record_of_another_hole(fresh):
    _store_holes((2.001, 1.9), (2.004, 1.95))
    path = fill(fresh)
    edit(path, lambda d: d["holes"].update({"20": "19.6"}))
    calibrate.record(path)
    assert sorted(h["nominal_mm"] for h in fits.read_user(user_file()).holes) == [2.001, 2.004, 20.0]


def test_r2c_same_number_spelled_twice_in_one_input_is_refused(fresh):
    path = fill(fresh)
    edit(path, lambda d: d["holes"].update({"20": "19.6", "20.0": "19.7"}))
    with pytest.raises(calibrate.CalibrateError, match="holes: 20 and 20.0 are the same size"):
        calibrate.record(path)


def test_r2c_a_re_measure_replaces_the_stored_pair(fresh):
    _store_holes((20.0, 19.9))
    path = fill(fresh)
    edit(path, lambda d: d["holes"].update({"20": "19.6"}))
    calibrate.record(path)
    assert [(h["nominal_mm"], h["measured_mm"]) for h in fits.read_user(user_file()).holes] == [(20.0, 19.6)]


# ---- fix round 2, F: a huge JSON integer
def test_r2f_a_huge_integer_in_results_is_one_line_exit_2(fresh):
    huge = int("1" + "0" * 400)
    for edit_fn in (lambda d: d["holes"].update({"10": huge}), lambda d: d.update(pin_measured_mm=huge),
                    lambda d: d["frame"].update(outer_x_mm=huge)):
        path = fill(fresh, "results-7dec-pla.json", round_z={"0.30": "turns"}, pin_measured_mm=1.75)
        edit(path, lambda d: (d["holes"].update({"10": ""}), d["frame"].update(outer_x_mm="")))      # one bad value per round
        edit(path, edit_fn)
        done = pe("calibrate", "record", path, env={"PRINT_ENGINEER_FITS": user_file()})
        assert done.returncode == 2 and len(done.stderr.strip().splitlines()) == 1 and "Traceback" not in done.stderr, done.stderr
        assert not os.path.exists(user_file())


# ---- fix round 2, E G H: slicer advice
def test_r2e_an_old_outer_y_is_ignored_with_a_note(fresh):
    path = fill(fresh, "results-7dec-pla.json")
    edit(path, lambda d: d["frame"].update(outer_x_mm="", outer_y_mm=99.8))
    out = calibrate.record(path)
    assert "NOTE outer_y_mm is from an older plate and is ignored; measure outer_x_mm" in out
    assert all("shrink" not in s for s in fits.read_user(user_file()).slicer)


def test_r2g_a_second_record_keeps_advice_the_user_left_blank(fresh):
    path = fill(fresh, "results-7dec-pla.json")
    edit(path, lambda d: d["frame"].update(outer_x_mm=99.7, bar_bottom_mm=10.3, bar_top_mm=9.9))
    calibrate.record(path)
    edit(path, lambda d: (d["frame"].update(outer_x_mm="", bar_bottom_mm="", bar_top_mm=""), d["holes"].update({"10": "9.8"})))
    calibrate.record(path)
    s = fits.read_user(user_file()).slicer
    assert len(s) == 1 and s[0]["shrink_x_pct"] == 0.3 and s[0]["elephant_foot_mm"] == 0.2 and s[0]["hole_comp_10mm_mm"] == 0.1
    edit(path, lambda d: d["frame"].update(bar_bottom_mm=10.0, bar_top_mm=10.0))          # 0 is a real value
    calibrate.record(path)
    assert fits.read_user(user_file()).slicer[0]["elephant_foot_mm"] == 0.0


@pytest.mark.parametrize("bottom,top,foot", [(9.98, 10.0, 0.0), (10.0, 10.0, 0.0), (10.4, 10.0, 0.2), (11.0, 9.0, 1.0)])
def test_r2h_small_negative_elephant_foot_is_read_as_zero(fresh, bottom, top, foot):
    path = fill(fresh, "results-7dec-pla.json")
    edit(path, lambda d: d["frame"].update(bar_bottom_mm=bottom, bar_top_mm=top))
    out = calibrate.record(path)
    assert fits.read_user(user_file()).slicer[0]["elephant_foot_mm"] == foot
    assert any(l.startswith("NOTE elephant foot") for l in out) == (bottom < top)


@pytest.mark.parametrize("bottom,top", [(9.8, 10.0), (8.0, 10.0), (12.1, 10.0)])
def test_r2h_a_clearly_wrong_elephant_foot_exits_2(fresh, bottom, top):
    path = fill(fresh, "results-7dec-pla.json")
    edit(path, lambda d: d["frame"].update(bar_bottom_mm=bottom, bar_top_mm=top))
    with pytest.raises(calibrate.CalibrateError, match=r"frame: elephant foot -?[\d.]+ mm is outside -0.05..1.0"):
        calibrate.record(path)


# ---- fix round 2, I: which gap is which
def test_r2i_instructions_and_note_say_which_gap_is_which_and_match_the_plate(plate):
    bodies = trimesh.load(os.path.join(plate, "plate.stl"), force="mesh").split(only_watertight=False)
    found = []
    for g in calibrate.LONG_GAPS:      # the forks differ in volume by the gap: each pair's fork is its own body
        arm = trimesh.load(os.path.join(plate, "pivots", f"fork_g{calibrate._name(g)}.stl"), force="mesh")
        near = min(bodies, key=lambda b: abs(b.volume - arm.volume))
        assert abs(near.volume - arm.volume) < 0.05, g
        found.append((round(near.bounds[0][1], 1), near.bounds[0][0], calibrate._key(g), id(near)))
    assert len({f[3] for f in found}) == len(calibrate.LONG_GAPS)       # every pair matched its own body
    found = [f[:3] for f in found]
    rows = {}
    for y, _, g in sorted(found):
        rows.setdefault(y, []).append(g)
    order = " / ".join(", ".join(r) for r in rows.values())
    note = json.load(open(os.path.join(plate, "results.json")))["_note"]
    assert "starting at the cut corner" in note and f": {order}." in note, (order, note)
    text = calibrate._instructions(plate, "PLA", list(rows.values()))
    assert "gaps run smallest to largest starting at the cut corner: round_z: 0.00, 0.05" in text and order in text


def test_r3_a_row_recorded_without_pairs_keeps_its_verdict_after_a_new_printer_error_row(fresh):
    path = fill(fresh, "results-7dec-pla.json")
    edit(path, lambda d: d["square_z"].update({"0.15": "press", "0.20": "slides", "0.25": "slides", "0.30": "loose"}))
    calibrate.record(path)
    before = square_mate(fresh, "0.20", "PLA")["status"]
    assert before == "PASS"
    user = json.load(open(user_file()))
    user["rows"].append({"kind": "printer-error", "material": "any", "gap": 0.3, "source": "measured", "rank": "a1"})
    json.dump(user, open(user_file(), "w"))
    assert fits.error_basis(row("slide", "PLA")) == 0.1
    assert square_mate(fresh, "0.20", "PLA")["status"] == before
