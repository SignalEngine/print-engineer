"""Running out of time is its own result (TIMEOUT, exit 3), never a design fault; and no slice or shrink runs twice."""
import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
import trimesh

from print_engineer import check, cli, cover, export, finish, hold, orient, printable, printers, slice_sweep, slop

LATE = "timeout after 300 s"


@pytest.fixture(autouse=True)
def _no_profiles(monkeypatch):
    """No OrcaSlicer here: every slice is the stand-in below."""
    import contextlib
    monkeypatch.setattr(printers, "chosen", lambda printer: contextlib.nullcontext(((), "P")))
    monkeypatch.setattr(printable, "TIMEOUT_S", printable.TIMEOUT_S)      # cli sets it: put it back


def design(folder, *names):
    names = names or ("a.stl",)
    for i, name in enumerate(names):
        trimesh.creation.box((20, 20, 10 + i)).export(folder / name)
    (folder / "print.json").write_text(json.dumps({"parts": {n: {"up": [0, 0, 1]} for n in names}}))
    return str(folder)


def slicer(monkeypatch, late=lambda args: False, blocks=0, bed=400, calls=None, left=None):
    def run(deadline, script, stl, *args):
        if left is not None:
            left.append(deadline - time.monotonic())
        if script == printable.VERIFY:
            return 0, f"bed contact: {bed} mm^2\n"
        if calls is not None:
            calls.append((open(stl, "rb").read(), args))
        if late(args):
            raise subprocess.TimeoutExpired("slice", 1)
        return 0, f"support feature blocks: {blocks}\nsupport grams: 1.0\nprint hours: 1.0\nmaterial: 5.0g\n"
    monkeypatch.setattr(printable, "_run", run)


def test_printable_out_of_time_is_timeout_and_exit_3(tmp_path, monkeypatch, capsys):
    slicer(monkeypatch, late=lambda args: True)
    assert cli.main(["printable", design(tmp_path)]) == 3
    out = capsys.readouterr().out
    assert "TIMEOUT a.stl" in out and LATE in out and "FAIL" not in out
    assert "not a fault in the design" in out
    assert json.loads((tmp_path / "printable.json").read_text())["status"] == "TIMEOUT"


def test_a_fault_beside_a_timeout_is_still_a_fault(tmp_path, monkeypatch, capsys):
    slicer(monkeypatch, late=lambda args: True, bed=3)      # the bed contact is known before the time runs out
    assert cli.main(["printable", design(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "FAIL a.stl" in out and "bed contact 3 mm2" in out and LATE in out


def test_one_part_out_of_time_and_another_with_a_fault_is_a_fail(tmp_path, monkeypatch):
    folder = design(tmp_path, "a.stl", "b.stl")
    monkeypatch.setattr(printable, "check_part", lambda path, *a, **k: printable._result(
        "x", "TIMEOUT" if path.endswith("a.stl") else "FAIL"))
    assert printable.run(folder)["status"] == "FAIL"
    monkeypatch.setattr(printable, "check_part", lambda path, *a, **k: printable._result("x", "TIMEOUT"))
    monkeypatch.setattr(printable, "check_wall", lambda path: {"status": "FAIL"})
    assert printable.run(folder)["status"] == "FAIL"       # a thin wall is a fault too


def test_overall():
    assert printable.overall([]) == printable.overall(["PASS"]) == "PASS"
    assert printable.overall(["PASS", "TIMEOUT"]) == "TIMEOUT"
    assert printable.overall(["PASS", "TIMEOUT", "FAIL"]) == printable.overall(["odd"]) == "FAIL"


@pytest.mark.parametrize("late, code, line", [
    (lambda args: True, 3, "TIMEOUT a.stl: no row passed, "),
    (lambda args: "normal" in args, 0, "NOTE a.stl: "),       # a winner, but some rows never finished
    (lambda args: False, 0, "PASS a.stl: ")])
def test_slice_sweep_says_what_ran_out(tmp_path, monkeypatch, capsys, late, code, line):
    slicer(monkeypatch, late=late)
    assert cli.main(["slice-sweep", design(tmp_path)]) == code
    out = capsys.readouterr().out
    assert line in out and "FAIL" not in out
    assert ("ran out of time" in out) == (line[:4] != "PASS")
    rows = json.loads((tmp_path / "sweep.json").read_text())["parts"]["a.stl"]["rows"]
    assert {r["status"] for r in rows} == ({"TIMEOUT"} if code else {"PASS", "TIMEOUT"} if "NOTE" in line else {"PASS"})


def test_slice_sweep_with_a_real_fault_stays_a_fail(tmp_path, monkeypatch, capsys):
    slicer(monkeypatch, bed=3)
    assert cli.main(["slice-sweep", design(tmp_path)]) == 1
    assert "FAIL a.stl: no row passed\n" in capsys.readouterr().out


def test_a_timeout_while_turning_the_part_is_a_timeout(tmp_path, monkeypatch):
    slicer(monkeypatch)
    real = printable._run

    def run(deadline, script, stl, *args):
        if script == printable.VERIFY:
            raise subprocess.TimeoutExpired("verify", 1)
        return real(deadline, script, stl, *args)
    monkeypatch.setattr(printable, "_run", run)
    with ThreadPoolExecutor(2) as pool:
        got = slice_sweep.sweep_part(design(tmp_path) + "/a.stl", {"up": [0, 0, 1]}, pool)
    assert got["winner"] is None and {(r["status"], r["reason"]) for r in got["rows"]} == {("TIMEOUT", LATE)}


def test_the_sweep_slices_nothing_twice_and_keeps_its_row_order(tmp_path, monkeypatch):
    calls = []
    slicer(monkeypatch, calls=calls)
    path = design(tmp_path) + "/a.stl"
    with ThreadPoolExecutor(1) as pool:
        got = slice_sweep.sweep_part(path, {"up": [0, 0, 1]}, pool)
    assert len(calls) == len(set(calls))
    assert [r["supports"] for r in got["rows"]] == ["none", "tree", "normal"] * (len(got["rows"]) // 3)
    # red control: without the reuse the same sweep repeats slices, and the answer is the same
    first, calls[:] = len(calls), []
    monkeypatch.setattr(slice_sweep, "_reusing", lambda run: run)
    with ThreadPoolExecutor(1) as pool:
        assert slice_sweep.sweep_part(path, {"up": [0, 0, 1]}, pool) == got
    assert len(calls) > first and len(set(calls)) == first


def test_a_failed_run_is_not_reused(tmp_path):
    (tmp_path / "a.stl").write_bytes(b"x")
    answers = [(1, "crashed"), (0, "good"), (0, "never asked")]
    once = slice_sweep._reusing(lambda *a: answers.pop(0))
    assert [once(0, "s", str(tmp_path / "a.stl"), "--x") for _ in range(3)] == [(1, "crashed"), (0, "good"), (0, "good")]
    (tmp_path / "a.stl").write_bytes(b"y")
    assert once(0, "s", str(tmp_path / "a.stl"), "--x") == (0, "never asked")      # another mesh is another run


def test_a_slice_that_could_not_weigh_its_supports_is_tried_again(tmp_path):
    (tmp_path / "a.stl").write_bytes(b"x")
    answers = [(0, "support grams: unknown (baseline slice failed)"), (0, "support grams: 1.0")]
    once = slice_sweep._reusing(lambda *a: answers.pop(0))
    assert once(0, "s", str(tmp_path / "a.stl")) != once(0, "s", str(tmp_path / "a.stl"))


def test_export_after_a_sweep_that_ran_out_of_time(tmp_path):
    parts = [("a.stl", "a.stl", {})]
    folder = design(tmp_path)
    rows = {"winner": None, "rows": [{"status": "TIMEOUT"}, {"status": "FAIL"}]}
    (tmp_path / "sweep.json").write_text(json.dumps({"printer": "P", "parts": {"a.stl": rows}}))
    with pytest.raises(export.TimedOut, match="rerun slice-sweep"):
        export._winner(folder, parts, "P")
    rows["rows"] = [{"status": "FAIL"}]
    (tmp_path / "sweep.json").write_text(json.dumps({"printer": "P", "parts": {"a.stl": rows}}))
    with pytest.raises(export.InputError):
        export._winner(folder, parts, "P")


def test_orient_out_of_time(tmp_path, monkeypatch, capsys):
    folder = design(tmp_path)
    slicer(monkeypatch, late=lambda args: True)
    assert cli.main(["orient", folder + "/a.stl"]) == 3
    assert "TIMEOUT: no pose passed in time" in capsys.readouterr().out
    monkeypatch.setattr(orient.printable, "check_part", lambda *a, **k: printable._result("needs supports"))
    assert cli.main(["orient", folder + "/a.stl"]) == 1


def test_export_out_of_time(tmp_path, monkeypatch, capsys):
    def late(*_a, **k):
        raise subprocess.TimeoutExpired("orca", k["timeout"])
    monkeypatch.setattr(export.slice_gate, "flatten_for_cli", lambda *a: ("m", "p", "f"))
    monkeypatch.setattr(export, "_read_json", lambda path, label: {})
    monkeypatch.setattr(export.orca, "find", lambda: "orca")
    monkeypatch.setattr(export.subprocess, "run", late)
    monkeypatch.setattr(printable, "TIMEOUT_S", 7)
    design(tmp_path)
    spec = {"a.stl": dict(up=[0, 0, 1], supports="none", infill=None, walls=None)}
    monkeypatch.setattr(export, "run", lambda *a: export._one(
        str(tmp_path), "a.stl", str(tmp_path / "a.stl"), spec, ["--machine", "m", "--process", "p", "--filament", "f"], 1, str(tmp_path)))
    assert export.main(str(tmp_path)) == 3
    assert "TIMEOUT a.stl: OrcaSlicer timed out after 7 seconds" in capsys.readouterr().err


@pytest.mark.parametrize("command", ["printable", "slice-sweep"])
def test_the_time_limit_reaches_the_slices(tmp_path, monkeypatch, capsys, command):
    left = []
    slicer(monkeypatch, late=lambda args: True, left=left)
    assert cli.main([command, design(tmp_path), "--time-limit", "42"]) == 3
    assert left and all(20 < seconds <= 42 for seconds in left)      # what each script really gets
    saved = (tmp_path / ("sweep.json" if command == "slice-sweep" else "printable.json")).read_text()
    assert "timeout after 42 s" in saved and "the 42 s limit" in capsys.readouterr().out


@pytest.mark.parametrize("bad", ["0", "-5", "1201", "1.5", "soon"])
def test_a_bad_time_limit_is_refused(tmp_path, capsys, bad):
    with pytest.raises(SystemExit) as stop:
        cli.main(["printable", str(tmp_path), f"--time-limit={bad}"])
    assert stop.value.code == 2 and "number of seconds from 1 to 1200" in capsys.readouterr().err


def test_finish_passes_the_limit_on_and_exits_3(tmp_path, monkeypatch, capsys):
    (tmp_path / "assembly.json").touch()
    monkeypatch.setattr(finish.around, "error", lambda folder: None)
    seen = {}

    def run(argv, **_k):
        seen[argv[6]] = argv[7:-2]
        return SimpleNamespace(returncode=3 if argv[6] == "slice-sweep" else 0)
    monkeypatch.setattr(finish.subprocess, "run", run)
    assert finish.run(str(tmp_path), time_limit=900) == 3
    assert seen == {"check": [], "look": [], "printable": ["--time-limit=900"], "slice-sweep": ["--time-limit=900"]}
    assert capsys.readouterr().err == "finish: slice-sweep stopped (exit 3): out of time, no fault found\n"


def test_cover_passes_the_limit_on(monkeypatch):
    seen = []
    monkeypatch.setattr(cover, "_run", lambda *a: seen.append(a[-1]) or 0)
    assert cli.main(["cover", "a", "--target", "t", "--candidate", "c", "--time-limit", "60"]) == 0
    assert seen == [60]


def test_a_part_alone_is_not_shrunk_and_a_part_is_shrunk_once(monkeypatch):
    shrunk, real = [], slop.shrink
    monkeypatch.setattr(slop, "shrink", lambda solid, error: shrunk.append(1) or real(solid, error))
    monkeypatch.setattr(hold, "_shrunk", {})
    box = lambda x: slop.manifold(trimesh.creation.box((x, 10, 10)))
    alone = hold.printed_size({"a.stl": box(10)}, 0.1)
    assert not shrunk and alone["a.stl"].volume() == pytest.approx(1000)
    for _ in range(2):      # two readings of the same files
        both = hold.printed_size({"a.stl": box(10), "b.stl": box(12), "bought:x": box(10)}, 0.1)
    assert len(shrunk) == 2
    assert both["a.stl"].volume() == pytest.approx(real(box(10), 0.1).volume())
    assert both["b.stl"].volume() > both["a.stl"].volume() and both["bought:x"].volume() == pytest.approx(1000)
    hold.printed_size({"a.stl": box(10), "b.stl": box(12)}, 0.2)
    assert len(shrunk) == 4      # another printer error is another size


def test_a_mesh_finer_than_a_print_gets_a_note(tmp_path):
    trimesh.creation.cylinder(20, 40, sections=20_000).export(tmp_path / "fine.stl")
    trimesh.creation.cylinder(20, 40, sections=64).export(tmp_path / "coarse.stl")
    [line] = check.fine_meshes(str(tmp_path))
    assert line.startswith("fine.stl has 80,000 triangles; ") and "coarser mesh" in line
