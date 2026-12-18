"""slice-sweep (orientation x supports x infill) and the two slice_gate.py additions it reads. Ported from the upstream
test_slice_sweep.py onto public examples and made-up boxes only. Tests that slice skip without OrcaSlicer."""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import trimesh

from print_engineer import cli, orca
from print_engineer import slice_sweep as sweep

ROOT = Path(__file__).resolve().parent.parent
BOX_AFTER = ROOT / "examples" / "openscad-box" / "after"
needs_orca = pytest.mark.skipif(orca.find() is None, reason="OrcaSlicer not installed")

# Stands in for OrcaSlicer: logs each call's infill, writes a gcode with `blocks` support blocks, and can fail the
# no-support re-slice (the only call whose --outputdir ends in /baseline).
FAKE = """#!{python}
import json, os, sys
args = sys.argv
out = args[args.index("--outputdir") + 1]
process = json.load(open(args[args.index("--load-settings") + 1].split(";")[1]))
base = out.endswith("baseline")
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(str(process.get("sparse_infill_density")) + "\\n")
if os.environ.get("FAKE_WALLS_LOG"):
    with open(os.environ["FAKE_WALLS_LOG"], "a") as f:
        f.write(str(process.get("wall_loops")) + "\\n")
if base and os.environ.get("FAKE_BASE_FAILS"):
    sys.exit(1)
blocks = 0 if base else int(os.environ.get("FAKE_BLOCKS", "0"))
grams = os.environ.get("FAKE_BASE_G", "2.0") if base else "3.5"
with open(os.path.join(out, "plate_1.gcode"), "w") as f:
    f.write("; total estimated time: 30m 0s\\n; filament used [g] = " + grams + "\\n" + "; FEATURE: Support\\n" * blocks)
"""


@pytest.fixture
def gate(tmp_path):
    """Runs slice_gate.py against the fake OrcaSlicer with the real profiles; returns (stdout, infill per call)."""
    from print_engineer import slice_gate
    fake = tmp_path / "bin" / "orca-slicer"
    fake.parent.mkdir()
    fake.write_text(FAKE.format(python=sys.executable))
    fake.chmod(0o755)
    stl = tmp_path / "box.stl"
    trimesh.creation.box((20, 20, 10)).export(stl)
    log = tmp_path / "calls.log"

    def run(*args, **env):
        r = subprocess.run([sys.executable, "-B", slice_gate.__file__, str(stl), *args], capture_output=True, text=True,
                           env={**os.environ, "ORCA_SLICER": str(fake), "ORCA_PROFILES": slice_gate.PROFILES_ROOT,
                                "FAKE_LOG": str(log), **env}, timeout=120)
        assert r.returncode == 0, r.stdout[-1000:] + r.stderr[-1000:]
        calls = log.read_text().split()
        log.unlink()
        return r.stdout, calls
    return run


@needs_orca
def test_infill_reaches_the_slice_and_the_baseline_and_default_is_unchanged(gate):
    assert gate("--infill", "40")[1] == ["40%"]
    assert gate("--supports", "tree", "--infill", "40", FAKE_BLOCKS="2")[1] == ["40%", "40%"]
    assert gate()[1] == ["15%"]             # the A1 0.20 Standard profile's own value


@needs_orca
def test_support_grams_line(gate):
    assert "support grams" not in gate()[0]
    out, calls = gate("--supports", "tree")                         # 0 blocks: no re-slice
    assert "support grams: 0.0\n" in out and len(calls) == 1
    assert "support grams: 1.5\n" in gate("--supports", "normal", FAKE_BLOCKS="2")[0]
    assert "support grams: 0.0\n" in gate("--supports", "tree", FAKE_BLOCKS="2", FAKE_BASE_G="9.0")[0]     # clamped
    assert "support grams: unknown\n" in gate("--supports", "tree", FAKE_BLOCKS="2", FAKE_BASE_FAILS="1")[0]
    assert "support grams: unknown\n" in gate("--supports", "tree", FAKE_BLOCKS="2", FAKE_BASE_G="x")[0]


def passing(supports, grams, hours):
    return {"status": "PASS", "supports": supports, "support_grams": grams, "hours": hours}


def test_job_count():
    assert [sweep.jobs(n) for n in (1, 4, 8, 16)] == [1, 1, 2, 4]


def test_candidates_drop_duplicates_within_5_degrees_and_stop_at_4():
    faces = [{"normal": n} for n in ([0.0, 0.0, -1.0], [0.0, 0.07, -0.998], [1.0, 0.0, 0.0])]
    assert sweep.candidates([0, 0, 1], faces) == [[0, 0, 1], [-1.0, 0.0, 0.0]]
    faces = [{"normal": n} for n in ([1, 0, 0], [0, 1, 0], [0, 0, 1], [0, -1, 0])]
    assert len(sweep.candidates([0, 0, 1], faces)) == 4
    near = [{"normal": [0.0, 0.105, -0.9945]}]                          # 6 degrees: its own candidate
    assert len(sweep.candidates([0, 0, 1], near)) == 2


def test_flat_faces_biggest_first():
    faces = sweep._flat_faces(trimesh.creation.box((40, 20, 4)))
    assert [f["area_mm2"] for f in faces] == [800.0, 800.0, 160.0]
    assert sorted(f["normal"][2] for f in faces[:2]) == [-1.0, 1.0]


def test_sweep_md_names_orientations_and_leads_with_use_this():
    faces = [{"normal": [0.0, 0.0, -1.0], "area_mm2": 900.5}, {"normal": [1.0, 0.0, 0.0], "area_mm2": 40.0}]
    ups = sweep.candidates([0, 1, 0], faces)
    names = sweep.orientations(ups, faces)
    assert [o["name"] for o in names] == ["as print.json", "flat face 1 down (900.5 mm2)", "flat face 2 down (40.0 mm2)"]

    def row(up, supports, status, reason=""):
        return {"up": up, "supports": supports, "infill": 15, "status": status, "reason": reason,
                "support_blocks": 9, "support_grams": 0.2, "grams": 9.2, "hours": 0.55}
    rows = [row(ups[0], "none", "FAIL", "needs supports (9 tree / 8 bridges-free blocks)"), row(ups[1], "tree", "PASS")]
    part = {"rows": rows, "winner": 1, "infill_rows": [], "orientations": names, "print_json_supports_reason": None}
    md = sweep.markdown({"printer": "p", "parts": {"a.stl": part}}).split("\n")
    assert md[md.index("## a.stl") + 2] == "USE THIS: flat face 1 down (900.5 mm2), supports tree, infill 15%, 9.2 g, 0.55 h"
    text = "\n".join(md)
    assert "as print.json" in text and "needs supports (slicer: 9 support areas)" in text
    assert "bridges-free" not in text and "[0, 1, 0]" not in text
    assert rows[0]["reason"] == "needs supports (9 tree / 8 bridges-free blocks)"      # the data keeps the raw text
    none = sweep.markdown({"printer": "p", "parts": {"a.stl": {**part, "winner": None}}}).split("\n")
    assert none[none.index("## a.stl") + 2] == "NO ROW PASSED"


def test_ranking():
    failed = {"status": "FAIL", "supports": "none", "support_grams": 0.0, "hours": 0.1}
    assert sweep.rank([failed, passing("tree", 2.0, 1.0), passing("none", 0.0, 9.0)]) == [2, 1]
    # 1.1 g and 1.2 g both round to 1.0 g: hours decide
    assert sweep.rank([passing("tree", 1.1, 2.0), passing("tree", 1.2, 1.0)]) == [1, 0]
    # 1.00 h and 1.02 h are the same 3 minute step: none, then tree, then normal
    assert sweep.rank([passing("normal", 0.0, 1.0), passing("tree", 0.0, 1.0), passing("none", 0.0, 1.02)]) == [2, 1, 0]
    assert sweep.rank([passing("none", 0.0, 1.0), passing("none", 0.0, 1.0)]) == [0, 1]
    assert sweep.rank([failed]) == []


def test_usage_errors_exit_2_and_write_nothing(tmp_path):
    for text in (None, "{", json.dumps({"parts": {}})):
        if text is not None:
            (tmp_path / "print.json").write_text(text)
        assert cli.main(["slice-sweep", str(tmp_path)]) == 2, text
    (tmp_path / "print.json").write_text(json.dumps({"parts": {"a.stl": {"up": [0, 0, 1]}}}))
    assert cli.main(["slice-sweep", str(tmp_path), "--part", "b.stl"]) == 2
    assert not (tmp_path / "sweep.json").exists()


@needs_orca
def test_box_wins_without_supports_a_missing_mesh_fails_and_part_runs_merge(tmp_path):
    trimesh.creation.box((20, 20, 10)).export(tmp_path / "box.stl")
    parts = {"box.stl": {"up": [0, 0, 1], "infill": 20}, "gone.stl": {"up": [0, 0, 1]}}
    given = json.dumps({"parts": parts, "supports": [{"part": "box.stl", "reason": "printed OK"}]})
    (tmp_path / "print.json").write_text(given)

    assert cli.main(["slice-sweep", str(tmp_path), "--part", "gone.stl"]) == 1
    gone = json.loads((tmp_path / "sweep.json").read_text())["parts"]["gone.stl"]
    assert (len(gone["rows"]), gone["rows"][0]["status"], gone["winner"]) == (1, "FAIL", None)
    assert gone["rows"][0]["reason"]

    assert cli.main(["slice-sweep", str(tmp_path), "--part", "box.stl"]) == 0
    data = json.loads((tmp_path / "sweep.json").read_text())
    assert data["printer"] == "Bambu Lab A1 0.4 nozzle / 0.20mm Standard @BBL A1 / Generic PLA @BBL A1"
    assert data["parts"]["gone.stl"] == gone                            # --part keeps the others
    box = data["parts"]["box.stl"]
    won = box["rows"][box["winner"]]
    assert (won["supports"], won["status"], won["support_grams"], won["infill"], won["up"]) == ("none", "PASS", 0.0, 20,
                                                                                                [0, 0, 1])
    assert won["grams"] > 0 and won["hours"] > 0
    assert len(box["rows"]) <= 12
    assert [x["infill"] for x in box["infill_rows"]] == [20, 15, 25, 40]
    assert all(x["status"] == "PASS" for x in box["infill_rows"]), box["infill_rows"]
    assert box["infill_rows"][1]["grams"] < box["infill_rows"][3]["grams"]
    assert box["print_json_supports_reason"] == "printed OK"
    report = (tmp_path / "sweep.md").read_text()
    for want in ("box.stl", "gone.stl", "printed OK", "NO ROW PASSED"):
        assert want in report
    assert (tmp_path / "print.json").read_text() == given              # never written


# External check (a) and (b) of the port plan, on the public openscad-box example. Each check is a function that
# returns its problems, so a red control can feed it a wrong run and see it caught.

def _lid_upside_up(tmp_path, *args):
    """The fixed lid with print.json's up turned to +z (orient: +z FAIL, 4 support blocks); sweeps only the lid."""
    folder = tmp_path / "box"
    shutil.copytree(BOX_AFTER, folder)
    (folder / "print.json").write_text(json.dumps({"parts": {"box.stl": {"up": [0, 0, 1]}, "lid.stl": {"up": [0, 0, 1]}}}))
    code = cli.main(["slice-sweep", str(folder), "--part", "lid.stl", *args])
    return code, json.loads((folder / "sweep.json").read_text()), (folder / "sweep.md").read_text()


def check_a(lid):
    """(a): +z with no supports FAILs; the winner is up [0,0,-1] with no supports, orient's best way."""
    rows, problems = lid["rows"], []
    plus_z = [r for r in rows if r["up"] == [0, 0, 1] and r["supports"] == "none"]
    if [r["status"] for r in plus_z] != ["FAIL"]:
        problems.append(f"+z without supports: {[r['status'] for r in plus_z]}, want one FAIL")
    won = None if lid["winner"] is None else rows[lid["winner"]]
    if won is None or won["up"] != [0, 0, -1] or won["supports"] != "none":
        problems.append(f"winner {won and (won['up'], won['supports'])}, want ([0, 0, -1], 'none')")
    return problems


def check_b(out, data, md, slices):
    """(b): a Prusa MK4 run names a Prusa profile and no A1 profile anywhere, and every slice got the MK4 machine.
    `slices` is the arguments of each slice_gate.py call (a label alone would not show a profile that never arrived)."""
    first = out.split("\n")[0]
    problems = [] if first.startswith("printer: Prusa MK4") and "@MK4" in first else [f"first line {first!r}"]
    machines = [a[a.index("--machine") + 1] if "--machine" in a else None for a in slices]
    if not machines or not all(m and "Prusa MK4" in os.path.basename(m) for m in machines):
        problems.append(f"slices without the MK4 machine: {[m and os.path.basename(m) for m in machines]}")
    for where, text in (("stdout", out), ("sweep.json", json.dumps(data)), ("sweep.md", md)):
        if "@BBL A1" in text or "Generic PLA @BBL" in text:
            problems.append(f"A1 profile name in {where}")
    return problems


@needs_orca
def test_external_check_a_lid_turned_up_wins_upside_down(tmp_path, capsys):
    code, data, _ = _lid_upside_up(tmp_path)
    assert code == 0
    assert capsys.readouterr().out.startswith("printer: Bambu Lab A1 0.4 nozzle")
    assert check_a(data["parts"]["lid.stl"]) == []


@needs_orca
def test_external_check_a_red_control_a_check_part_that_passes_everything_is_caught(tmp_path, monkeypatch):
    from print_engineer import printable
    real = printable.check_part

    def always_pass(*args, **kw):
        r = real(*args, **kw)
        return {**r, "status": "PASS", "reason": ""}
    monkeypatch.setattr(printable, "check_part", always_pass)
    _, data, _ = _lid_upside_up(tmp_path)
    assert check_a(data["parts"]["lid.stl"]), "check (a) missed a +z row that passed"


def _spy(monkeypatch):
    """Records the arguments of every slice_gate.py run, the sweep's own and check_part's."""
    from print_engineer import printable
    real, slices = printable._run, []

    def run(deadline, script, *args):
        if script == printable.SLICE_GATE:
            slices.append(list(args))
        return real(deadline, script, *args)
    monkeypatch.setattr(printable, "_run", run)
    return slices


@needs_orca
def test_external_check_b_prusa_names_its_own_profile(tmp_path, capsys, monkeypatch):
    slices = _spy(monkeypatch)
    code, data, md = _lid_upside_up(tmp_path, "--printer", "Prusa MK4")
    out = capsys.readouterr().out
    assert code == 0, out
    assert check_b(out, data, md, slices) == []
    assert check_a(data["parts"]["lid.stl"]) == []      # the same winner on the Prusa


@needs_orca
def test_external_check_b_red_control_an_a1_run_is_caught(tmp_path, capsys, monkeypatch):
    slices = _spy(monkeypatch)
    _, data, md = _lid_upside_up(tmp_path)
    assert check_b(capsys.readouterr().out, data, md, slices)
    out = "printer: Prusa MK4 0.4 nozzle / 0.20mm Standard @MK4 / Prusa Generic PLA @MK4\n"
    assert check_b(out, {}, "", slices) == [f"slices without the MK4 machine: {[os.path.basename(a[a.index('--machine') + 1]) for a in slices]}"]


@needs_orca
def test_a_part_run_for_another_printer_stops_and_keeps_sweep_json(tmp_path, capsys):
    trimesh.creation.box((20, 20, 10)).export(tmp_path / "box.stl")
    (tmp_path / "print.json").write_text(json.dumps({"parts": {"box.stl": {"up": [0, 0, 1]}}}))
    a1 = "Bambu Lab A1 0.4 nozzle / 0.20mm Standard @BBL A1 / Generic PLA @BBL A1"
    saved = json.dumps({"printer": "Old Printer / x / y", "parts": {}})
    (tmp_path / "sweep.json").write_text(saved)
    assert cli.main(["slice-sweep", str(tmp_path), "--part", "box.stl"]) == 2
    assert capsys.readouterr().err == (f"sweep.json was made for Old Printer / x / y; this run uses {a1}: "
                                       "re-run slice-sweep without --part\n")
    assert (tmp_path / "sweep.json").read_text() == saved and not (tmp_path / "sweep.md").exists()
    # red control: the same label merges as before
    (tmp_path / "sweep.json").write_text(json.dumps({"printer": a1, "parts": {"old.stl": {"rows": [], "winner": None, "infill_rows": [], "print_json_supports_reason": None}}}))
    assert cli.main(["slice-sweep", str(tmp_path), "--part", "box.stl"]) == 0
    assert set(json.loads((tmp_path / "sweep.json").read_text())["parts"]) == {"old.stl", "box.stl"}


def test_a_broken_saved_sweep_json_is_named():
    good = {"printer": "p", "parts": {"a.stl": dict.fromkeys(sweep.PART_KEYS)}}
    assert sweep.saved_problem(good) is None                 # red control: a real file is not refused
    assert sweep.saved_problem([1, 2]) == "top level is list, not an object"
    assert sweep.saved_problem({"printer": "p", "parts": []}) == '"parts" is list, not an object'
    assert sweep.saved_problem({"parts": {}}) == '"printer" is missing or not text'
    assert sweep.saved_problem({"printer": "p", "parts": {"a.stl": {"rows": []}}}) == (
        "part a.stl has no winner, infill_rows, print_json_supports_reason")
    assert sweep.saved_problem({"printer": "p", "parts": {"a.stl": 3}}).startswith("part a.stl has no rows")


@needs_orca
@pytest.mark.parametrize("text", ["[1, 2]", "not json", '{"printer": "p", "parts": []}',
                                  '{"printer": "p", "parts": {"a.stl": {"rows": []}}}'])
def test_a_broken_saved_sweep_json_stops_before_slicing(tmp_path, capsys, monkeypatch, text):
    trimesh.creation.box((20, 20, 10)).export(tmp_path / "box.stl")
    (tmp_path / "print.json").write_text(json.dumps({"parts": {"box.stl": {"up": [0, 0, 1]}}}))
    (tmp_path / "sweep.json").write_text(text)
    monkeypatch.setattr(sweep, "sweep_part", lambda *a: pytest.fail("sliced before the file was checked"))
    assert cli.main(["slice-sweep", str(tmp_path), "--part", "box.stl"]) == 2
    err = capsys.readouterr().err.splitlines()
    assert len(err) == 1 and err[0].startswith("sweep.json is not a slice-sweep file: ")
    assert err[0].endswith("; delete it or re-run without --part")
    assert (tmp_path / "sweep.json").read_text() == text


# Build 6A: slice_gate --walls writes wall_loops into the process, like --infill; slice-sweep passes print.json walls
@needs_orca
def test_walls_reach_the_slice_and_the_baseline(gate, tmp_path):
    log = tmp_path / "walls.log"
    gate("--walls", "4", FAKE_WALLS_LOG=str(log))
    assert log.read_text().split() == ["4"]
    log.unlink()
    gate("--supports", "tree", "--walls", "3", FAKE_BLOCKS="2", FAKE_WALLS_LOG=str(log))
    assert log.read_text().split() == ["3", "3"]
    log.unlink()
    gate(FAKE_WALLS_LOG=str(log))
    assert log.read_text().split() == ["2"]            # the A1 0.20 Standard profile's own value


def _grams(stl, walls):
    from print_engineer import slice_gate
    r = subprocess.run([sys.executable, "-B", slice_gate.__file__, str(stl), "--walls", str(walls)],
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-1000:] + r.stderr[-1000:]
    return float(re.search(r"^material: ([\d.]+)g", r.stdout, re.MULTILINE).group(1))


@needs_orca
def test_g1b_more_walls_slice_heavier_in_real_orca(tmp_path):
    stl = tmp_path / "box.stl"
    trimesh.creation.box((30, 30, 15)).export(stl)
    assert _grams(stl, 4) > _grams(stl, 2)


@needs_orca
def test_sweep_slices_at_the_part_walls(tmp_path, monkeypatch):
    slices = _spy(monkeypatch)
    trimesh.creation.box((20, 20, 10)).export(tmp_path / "box.stl")
    (tmp_path / "print.json").write_text(json.dumps({"parts": {"box.stl": {"up": [0, 0, 1], "walls": 3}}}))
    assert cli.main(["slice-sweep", str(tmp_path)]) == 0
    assert slices and all(a[a.index("--walls") + 1] == "3" for a in slices if "--walls" in a)
    assert all("--walls" in a for a in slices), [a for a in slices if "--walls" not in a][:1]
    assert ", walls 3, " in (tmp_path / "sweep.md").read_text()
    slices.clear()
    (tmp_path / "print.json").write_text(json.dumps({"parts": {"box.stl": {"up": [0, 0, 1]}}}))
    assert cli.main(["slice-sweep", str(tmp_path)]) == 0
    assert slices and not any("--walls" in a for a in slices)
    assert "walls" not in (tmp_path / "sweep.md").read_text()


def test_use_this_names_walls_only_when_the_part_sets_them():
    row = {"up": [0, 0, -1], "supports": "none", "infill": 15, "status": "PASS", "reason": "",
           "support_blocks": 0, "support_grams": 0.0, "grams": 9.2, "hours": 0.55}
    part = {"rows": [row], "winner": 0, "infill_rows": [], "print_json_supports_reason": None}
    def use_this(p):
        md = sweep.markdown({"printer": "p", "parts": {"a.stl": p}}).split("\n")
        return md[md.index("## a.stl") + 2]
    assert use_this({**part, "walls": 3}) == "USE THIS: [0, 0, -1], supports none, infill 15%, walls 3, 9.2 g, 0.55 h"
    assert use_this(part) == "USE THIS: [0, 0, -1], supports none, infill 15%, 9.2 g, 0.55 h"
