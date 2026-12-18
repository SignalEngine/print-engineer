"""Review fixes 1 and 2: one validator for a part's walls and infill, and every slicer call for a part uses them."""
import json

import pytest
import trimesh

from print_engineer import cli, export, jobs, orca, printable, slice_sweep

needs_orca = pytest.mark.skipif(orca.find() is None, reason="OrcaSlicer not installed")
BAD = [0, 21, "3", 3.0, 2.5, True, None]


@pytest.mark.parametrize("walls", BAD)
def test_one_validator_for_walls(walls):
    assert jobs.settings_problem("a.stl", {"walls": walls}) == "print.json walls for a.stl must be an integer from 1 to 20"


@pytest.mark.parametrize("infill", [-1, 101, "15", 15.0, True, None])
def test_one_validator_for_infill(infill):
    assert jobs.settings_problem("a.stl", {"infill": infill}) == "print.json infill for a.stl must be an integer from 0 to 100"


def test_absent_and_good_values_are_no_problem():
    assert jobs.settings_problem("a.stl", {}) is None
    assert jobs.settings_problem("a.stl", {"walls": 1, "infill": 0}) is None
    assert jobs.settings_problem("a.stl", {"walls": 20, "infill": 100}) is None


def _folder(tmp_path, parts, mates=()):
    for name in parts:
        trimesh.creation.box((20, 20, 10)).export(tmp_path / name)
    (tmp_path / "print.json").write_text(json.dumps({"parts": parts}))
    (tmp_path / "mates.json").write_text(json.dumps(list(mates)))
    return tmp_path


def test_jobs_checks_each_member_before_comparing(tmp_path):
    """3 and 3.0 compare equal; the second member is still not an integer."""
    _folder(tmp_path, {"a.stl": {"up": [0, 0, 1], "walls": 3}, "b.stl": {"up": [0, 0, 1], "walls": 3.0}},
            [{"a": "a.stl", "b": "b.stl", "kind": "print-in-place", "material": "PLA"}])
    [job] = jobs.read(str(tmp_path))
    assert job["problem"] == "print.json walls for b.stl must be an integer from 1 to 20"


@pytest.mark.parametrize("walls", ["3", None, 3.0])
def test_a_single_part_with_bad_walls_is_a_job_problem(tmp_path, walls):
    _folder(tmp_path, {"a.stl": {"up": [0, 0, 1], "walls": walls}})
    [job] = jobs.read(str(tmp_path))
    assert job["problem"] == "print.json walls for a.stl must be an integer from 1 to 20"


@pytest.mark.parametrize("walls", ["3", None, 3.0])
def test_export_slice_sweep_and_printable_refuse_bad_walls(tmp_path, walls, monkeypatch):
    _folder(tmp_path, {"a.stl": {"up": [0, 0, 1], "walls": walls}})
    called = []
    monkeypatch.setattr(printable, "_run", lambda *a, **k: called.append(a) or (0, ""))
    message = "print.json walls for a.stl must be an integer from 1 to 20"
    with pytest.raises(export.InputError, match="^" + message.replace(".", r"\.") + "$"):
        export._parts(str(tmp_path), str(tmp_path))
    assert printable.run(str(tmp_path))["parts"]["a.stl"]["reason"] == message
    [row] = slice_sweep.sweep_part(str(tmp_path / "a.stl"), {"up": [0, 0, 1], "walls": walls}, None)["rows"]
    assert row["reason"] == message
    assert called == []


def test_slice_flags():
    assert jobs.slice_flags({"up": [0, 0, 1]}) == ()
    assert jobs.slice_flags({"walls": 5, "infill": 40}) == ("--infill", "40", "--walls", "5")
    assert jobs.slice_flags({"walls": 5}) == ("--walls", "5")



def _fake_run(calls, blocks):
    """Stands in for verify_model.py and slice_gate.py: records each slice_gate run's arguments."""
    def run(deadline, script, *args):
        if script == printable.SLICE_GATE:
            calls.append(list(args))
            return 0, f"support feature blocks: {blocks.pop(0) if blocks else 0}\nprint hours: 1.0\nmaterial: 5.0g\n"
        return 0, "bed contact: 400 mm^2\n"
    return run


def _value(args, flag):
    return args[args.index(flag) + 1] if flag in args else None


def test_printable_slices_at_the_declared_walls_and_infill(tmp_path, monkeypatch):
    """The tree slice and the bridges-free retry both carry the part's own settings."""
    calls = []
    monkeypatch.setattr(printable, "_run", _fake_run(calls, [3, 1]))
    trimesh.creation.box((20, 20, 10)).export(tmp_path / "a.stl")
    printable.check_part(str(tmp_path / "a.stl"), {"up": [0, 0, 1], "walls": 5, "infill": 40}, None)
    assert len(calls) == 2 and "--bridges-free" in calls[1]
    assert [(_value(c, "--walls"), _value(c, "--infill")) for c in calls] == [("5", "40")] * 2
    calls.clear()
    printable.check_part(str(tmp_path / "a.stl"), {"up": [0, 0, 1]}, None)
    assert calls and all("--walls" not in c and "--infill" not in c for c in calls)


def test_sweep_eligibility_slice_uses_the_declared_infill(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(printable, "_run", _fake_run(calls, []))
    trimesh.creation.box((20, 20, 10)).export(tmp_path / "a.stl")
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(1) as pool:
        slice_sweep.sweep_part(str(tmp_path / "a.stl"), {"up": [0, 0, 1], "walls": 4, "infill": 40}, pool)
    assert calls and all(_value(c, "--walls") == "4" for c in calls), calls
    assert all(_value(c, "--infill") for c in calls), calls        # no slice at the preset's infill
    judged = [c for c in calls if "--bridges-free" in c or _value(c, "--supports") == "tree"]
    assert any(_value(c, "--infill") == "40" for c in judged)

@needs_orca
def test_orient_ranks_poses_at_the_declared_settings(tmp_path, monkeypatch):
    from print_engineer import orient
    seen = []

    def judged(path, entry, listed, profile=()):
        seen.append(entry)
        return {"status": "PASS", "support_blocks": 0, "bed_contact_mm2": 100, "reason": ""}
    monkeypatch.setattr(orient.printable, "check_part", judged)
    trimesh.creation.box((20, 20, 10)).export(tmp_path / "a.stl")
    (tmp_path / "print.json").write_text(json.dumps({"parts": {"a.stl": {"up": [0, 0, 1], "walls": 5, "infill": 40}}}))
    assert cli.main(["orient", str(tmp_path / "a.stl")]) == 0
    assert len(seen) == 6 and all((e["walls"], e["infill"]) == (5, 40) for e in seen), seen
    (tmp_path / "print.json").write_text(json.dumps({"parts": {"a.stl": {"up": [0, 0, 1], "walls": "5"}}}))
    assert cli.main(["orient", str(tmp_path / "a.stl")]) == 2


def test_sweep_part_with_a_null_entry_is_a_fail_row():
    """Review F4: a null print.json entry gives the FAIL row, never a TypeError."""
    assert jobs.settings_problem("a.stl", None) == "print.json entry for a.stl must be an object"
    [row] = slice_sweep.sweep_part("a.stl", None, None)["rows"]
    assert (row["status"], row["up"], row["reason"]) == ("FAIL", None, "print.json entry for a.stl must be an object")


def test_sweep_with_omitted_infill_slices_at_the_preset(tmp_path, monkeypatch):
    """Review F5: no 15% stand-in. Rows record infill None, their slices carry no --infill, and the winner is also
    sliced at 15, 25 and 40."""
    calls = []
    monkeypatch.setattr(printable, "_run", _fake_run(calls, []))
    trimesh.creation.box((20, 20, 10)).export(tmp_path / "a.stl")
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(1) as pool:
        got = slice_sweep.sweep_part(str(tmp_path / "a.stl"), {"up": [0, 0, 1]}, pool)
    assert got["winner"] is not None and all(r["infill"] is None for r in got["rows"])
    assert [r["infill"] for r in got["infill_rows"]] == [None, 15, 25, 40]
    assert sorted({_value(c, "--infill") for c in calls}, key=str) == ["15", "25", "40", None]
    part = {"rows": got["rows"], "winner": got["winner"], "infill_rows": [], "print_json_supports_reason": None}
    md = slice_sweep.markdown({"printer": "P", "parts": {"a.stl": part}})
    assert "infill preset, " in next(line for line in md.split("\n") if line.startswith("USE THIS"))
    assert "| preset |" in md
