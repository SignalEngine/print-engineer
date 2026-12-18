"""Step 2: the user fit file, rows as data, the size-dependent hole error."""
import json
import os
import subprocess
import sys

import pytest
import trimesh

from print_engineer import fits, slop

PAIRS = [{"material": "PLA", "nominal_mm": n, "measured_mm": m, "source": "test pairs"}
         for n, m in ((1, 0.56), (2, 1.74), (5, 4.83))]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def row(**kw):
    return dict({"kind": "slide", "material": "PETG", "gap": 0.2, "loose_limit": 0.45, "tight_min": 0.05,
                 "source": "test print", "rank": "a1"}, **kw)


@pytest.fixture
def fitfile(tmp_path, monkeypatch):
    path = tmp_path / "fits.json"
    monkeypatch.setenv("PRINT_ENGINEER_FITS", str(path))

    def write(rows=(), holes=(), slicer=(), version=1):
        path.write_text(json.dumps({"version": version, "rows": list(rows), "holes": list(holes), "slicer": list(slicer)}))
        return path
    return write


def test_shipped_rows_equal_the_base_values():
    assert fits.TIGHT_MIN == {"glue": 0.0, "slide": 0.05, "rotate": 0.05, "print-in-place": 0.20, "pivot-hold": 0.05}
    assert fits.MOVING_FITS == ("slide", "rotate", "print-in-place")
    assert fits.printer_error() == 0.1
    assert {(r.kind, r.material): (r.gap, r.loose_limit, r.rank) for r in fits.ROWS} == {
        ("glue", "PLA"): (0.15, 0.30, "published"), ("slide", "PLA"): (0.30, 0.45, "published"),
        ("rotate", "PLA"): (0.30, 0.45, "published"), ("rotate", "PETG-CF"): (0.275, 0.45, "a1"),
        ("pivot-hold", "PLA"): (0.20, 0.47, "a1"), ("print-in-place", "PLA"): (0.71, 0.85, "proven-file"),
        ("printer-error", "any"): (0.1, None, "published")}
    assert fits.Row("slide", "PLA", 0.3, 0.45, "x", "published").tight_min is None      # a positional 6-field Row still works


def test_a_user_row_replaces_the_shipped_row_and_comes_first(fitfile):
    fitfile([row(material="PLA", gap=0.2)])
    assert fits.gap("slide", "PLA")[0] == 0.2
    assert fits.rows()[0].source == "test print"
    assert sum(r.kind == "slide" and r.material == "PLA" for r in fits.rows()) == 1


def _pair(size, kind="slide"):
    pin = slop.manifold(trimesh.creation.box((size, size, 10)))
    plate = trimesh.boolean.difference([trimesh.creation.box((12, 12, 4)), trimesh.creation.box((size + 0.6, size + 0.6, 10))])
    return slop.check_mate(pin, slop.manifold(plate), kind, "PLA")


def test_a_new_kind_is_a_row_not_a_code_edit(fitfile):
    assert "no fit row" in _pair(5, "snap-ring")["source"]
    fitfile([row(kind="snap-ring", material="PLA", gap=0.3)])
    assert _pair(5, "snap-ring")["status"] in ("PASS", "FAIL")
    assert "not a mate kind" not in _pair(5, "snap-ring")["source"]
    fitfile([row(kind="snap-ring", material="PLA", gap=0.3, tight_min=None)])
    assert "not a mate kind" in _pair(5, "snap-ring")["source"]


def test_size_rows_load_and_need_their_size(fitfile):
    base = {"kind": "clearance", "material": "any", "value_mm": 3.4, "product": "x", "source": "s", "rank": "published"}
    fitfile([dict(base, size="M3"), dict(base, size="M4", value_mm=4.5)])
    r = fits.row("clearance", "any", "M4")
    assert r.value_mm == 4.5 and r.extra == {"product": "x"}
    assert fits.row("clearance", "PLA", "M3").size == "M3"      # material falls back to "any"
    fitfile([dict(base, size="M3"), dict(base, size="M3", value_mm=4.5)])
    with pytest.raises(fits.FitFileError, match="duplicate"):
        fits.rows()


def test_hole_error_interpolates_the_published_pairs():
    e = lambda size, material="PLA": fits._pair_error(PAIRS, material, size)
    assert [round(e(s), 4) for s in (1, 2, 5, 3.5, 0.5, 10)] == [0.22, 0.13, 0.085, 0.1075, 0.22, 0.085]
    assert round(e(None), 4) == 0.085
    assert e(2, "PETG") is None             # no pairs for PETG: no basis


def test_hole_error_changed_pair_changes_the_answer():
    assert round(fits._pair_error([PAIRS[0], dict(PAIRS[1], measured_mm=1.94), PAIRS[2]], "PLA", 2), 4) == 0.03


def test_fix2_measured_pairs_are_never_read_at_judge_time(fitfile):
    """Pairs alone change nothing: the judge uses the row's error_basis_mm, else the printer-error value."""
    fitfile()
    plain = _pair(1)
    fitfile(holes=PAIRS)
    assert _pair(1) == plain and fits.printer_error() == 0.1
    play = plain["play"][0]
    assert plain["tight"] == pytest.approx(play - 0.1, abs=0.002) and plain["loose"] == pytest.approx(play + 0.1, abs=0.002)


def test_fix2_a_row_with_error_basis_judges_with_it(fitfile):
    fitfile([row(material="PLA", gap=0.3, loose_limit=0.6, error_basis_mm=0.2)])
    r = _pair(1)
    play = r["play"][0]
    assert r["tight"] == pytest.approx(play - 0.2, abs=0.002) and r["loose"] == pytest.approx(play + 0.2, abs=0.002)


def test_fix2_a_hand_written_row_and_a_wildcard_row_still_load_after_pairs_are_recorded(fitfile):
    fitfile([row(material="any", gap=0.3, loose_limit=0.45)], holes=[dict(PAIRS[0], nominal_mm=20, measured_mm=19.6)])
    assert fits.row("slide", "TPU").gap == 0.3
    assert pe("check", "examples/from-a-request/design").returncode in (0, 1)


@pytest.mark.parametrize("bad,text", [
    ([row(), row()], "duplicate"),
    ([row(source=" ")], "source"),
    ([row(gap=5)], "gap"),
    ([row(rank="guess")], "rank"),
    ([row(gap=0.3, loose_limit=0.4)], "within 0.04"),
])
def test_bad_file_rows_are_refused_with_the_row(fitfile, bad, text):
    path = fitfile(bad)
    with pytest.raises(fits.FitFileError) as e:
        fits.rows()
    assert str(e.value).startswith(f"{path}: row ") and text in str(e.value)
    assert "\n" not in str(e.value)


def test_bad_file_version_and_json(fitfile, tmp_path):
    fitfile(version=2)
    with pytest.raises(fits.FitFileError, match="version 1"):
        fits.rows()
    (tmp_path / "fits.json").write_text("{")
    with pytest.raises(fits.FitFileError):
        fits.rows()


def test_bad_file_exits_2_and_the_good_one_exits_0(fitfile):
    env = lambda: dict(os.environ)
    run = lambda: subprocess.run([sys.executable, "-m", "print_engineer", "check", "examples/shaped-pocket/design"],
                                 cwd=ROOT, env=env(), capture_output=True, text=True)
    path = fitfile([row(), row()])
    r = run()
    assert r.returncode == 2 and r.stderr.count("\n") == 1 and str(path) in r.stderr and "row 2" in r.stderr, r
    fitfile([row()])
    assert run().returncode == 0


def test_hole_pairs_alone_do_not_change_the_example_rotate_mate(tmp_path):
    """Pairs are only read by calibrate record; a row's error_basis_mm is what changes a verdict."""
    def run(fits_path):
        env = dict(os.environ, PRINT_ENGINEER_FITS=str(fits_path), ENG_VIEW="0")
        return subprocess.run([sys.executable, "-m", "print_engineer", "check", "examples/from-a-request/design"],
                              cwd=ROOT, capture_output=True, text=True, env=env).stdout
    mine, basis = tmp_path / "fits.json", tmp_path / "basis.json"
    mine.write_text(json.dumps({"version": 1, "rows": [], "slicer": [], "holes": [
        {"material": "PLA", "nominal_mm": 1, "measured_mm": 0.56, "source": "synthetic"},
        {"material": "PLA", "nominal_mm": 2, "measured_mm": 1.74, "source": "synthetic"}]}))
    basis.write_text(json.dumps({"version": 1, "slicer": [], "holes": [], "rows": [
        row(kind="rotate", material="PLA", gap=0.3, loose_limit=0.55, tight_min=0.05, error_basis_mm=0.15)]}))
    line = lambda out: next(l for l in out.splitlines() if "pin.stl~box.stl rotate/PLA" in l)
    plain = run(tmp_path / "none.json")
    assert "tight=0.2 loose=0.4" in line(plain) and line(run(mine)) == line(plain) and line(run(basis)) != line(plain)


def pe(*args):
    return subprocess.run([sys.executable, "-m", "print_engineer", *args], cwd=ROOT, capture_output=True, text=True, env=os.environ)


@pytest.mark.parametrize("bad", [
    {"kind": "rotate", "material": "PLA", "gap": 0.3, "source": "mine", "rank": "a1"},
    {"kind": "rotate", "material": "PLA", "gap": 0.3, "tight_min": 0.05, "source": "mine", "rank": "a1"},
    {"kind": "clearance", "material": "any", "value_mm": 3.4, "source": "mine", "rank": "a1"},
])
def test_fix6_a_row_a_reader_needs_but_lacks_is_refused_naming_the_row(fitfile, bad):
    fitfile([bad])
    done = pe("check", "examples/from-a-request/design")
    assert done.returncode == 2 and "row 1" in done.stderr, done.stderr + done.stdout
    assert len(done.stderr.strip().splitlines()) == 1


def test_fix7_a_user_printer_error_row_replaces_the_shipped_one(fitfile):
    fitfile([{"kind": "printer-error", "material": "any", "gap": 0.05, "source": "mine", "rank": "a1"}])
    assert fits.printer_error() == 0.05
    assert sum(r.kind == "printer-error" for r in fits.rows()) == 1
    assert pe("check", "examples/from-a-request/design").returncode in (0, 1)


def test_r2d_a_size_only_mate_row_loads_without_a_loose_limit(fitfile):
    fitfile([{"kind": "rotate", "material": "PLA", "size": "M3", "value_mm": 3.4, "source": "mine", "rank": "a1"}])
    assert fits.row("rotate", "PLA", "M3").value_mm == 3.4
    assert pe("check", "examples/from-a-request/design").returncode in (0, 1)


def test_r2f_a_huge_json_integer_is_one_line_and_exit_2(fitfile):
    huge = int("1" + "0" * 400)
    for bad in (row(error_basis_mm=huge), row(gap=huge), row(loose_limit=huge), row(size=huge), row(tight_min=huge)):
        fitfile([bad])
        done = pe("check", "examples/from-a-request/design")
        assert done.returncode == 2 and "row 1" in done.stderr and "Traceback" not in done.stderr, done.stderr
        assert len(done.stderr.strip().splitlines()) == 1
