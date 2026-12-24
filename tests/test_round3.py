"""Build 6 fix round 3: saved sweep rows keep their job's members (F3) and infill key (F4), reports keep their
permission bits (F5), part names with '+' are refused where they are written (F6)."""
import json
import os
import stat

import pytest
import trimesh

from print_engineer import cli, export, jobs, orca, report
from print_engineer import slice_sweep as sweep
from tests.test_jobs import PARTS, box, folder, link
from tests.test_export import _setup, _sweep

needs_orca = pytest.mark.skipif(orca.find() is None, reason="OrcaSlicer not installed")
LABEL = "Bambu Lab A1 0.4 nozzle / 0.20mm Standard @BBL A1 / Generic PLA @BBL A1"
ROW = {"status": "PASS", "up": [1, 0, 0], "supports": "tree", "infill": 62, "support_grams": 0.0, "grams": 1.0, "hours": 1.0,
       "reason": "", "support_blocks": 0}


def _legacy(tmp_path, with_members=False):
    """Review 3 F3: joined a.stl+b.stl, and the old standalone 'a.stl+b.stl' renamed to renamed.stl."""
    f = folder(tmp_path, {"a.stl": box(0, 10), "b.stl": box(10, 20), "renamed.stl": box(30, 40)},
               [link("a.stl", "b.stl")])
    old = {"printer": LABEL, "parts": {"a.stl+b.stl": {"rows": [ROW], "winner": 0, "infill_rows": [],
                                                       "print_json_supports_reason": None}}}
    if with_members:
        old["parts"]["a.stl+b.stl"]["members"] = ["a.stl", "b.stl"]
    with open(os.path.join(f, "sweep.json"), "w") as out:
        json.dump(old, out)
    return f


def _fake_sweep(monkeypatch):
    done = {"rows": [{**ROW, "up": [0, 0, 1], "support_grams": 0.0, "grams": 1.0, "hours": 1.0, "reason": "", "support_blocks": 0, "name": "as print.json"}], "winner": 0, "infill_rows": []}
    monkeypatch.setattr(sweep, "sweep_part", lambda *a: dict(done))


@needs_orca
def test_f3_partial_sweep_drops_a_joined_row_without_members(tmp_path, monkeypatch, capsys):
    f = _legacy(tmp_path)
    _fake_sweep(monkeypatch)
    assert cli.main(["slice-sweep", f, "--part", "renamed.stl"]) == 0
    got = json.load(open(os.path.join(f, "sweep.json")))["parts"]
    assert "a.stl+b.stl" not in got and "renamed.stl" in got
    assert "saved rows dropped" in capsys.readouterr().out


@needs_orca
def test_f3_partial_sweep_keeps_a_joined_row_whose_members_match(tmp_path, monkeypatch):
    f = _legacy(tmp_path, with_members=True)
    _fake_sweep(monkeypatch)
    assert cli.main(["slice-sweep", f, "--part", "renamed.stl"]) == 0
    assert "a.stl+b.stl" in json.load(open(os.path.join(f, "sweep.json")))["parts"]


@needs_orca
def test_f3_a_new_sweep_row_records_its_members(tmp_path, monkeypatch):
    f = _legacy(tmp_path)
    _fake_sweep(monkeypatch)
    assert cli.main(["slice-sweep", f]) == 0
    got = json.load(open(os.path.join(f, "sweep.json")))["parts"]
    assert got["a.stl+b.stl"]["members"] == ["a.stl", "b.stl"]


@pytest.mark.parametrize("members, ok", [(None, False), (["a.stl", "c.stl"], False), (["b.stl", "a.stl"], False),
                                         (["a.stl", "b.stl"], True)])
def test_f3_export_uses_a_joined_row_only_with_matching_members(tmp_path, monkeypatch, members, ok):
    f = folder(tmp_path / "x", {"a.stl": box(0, 10), "b.stl": box(10, 20)}, [link("a.stl", "b.stl")]) \
        if (tmp_path / "x").mkdir() is None else None
    row = {"rows": [ROW], "winner": 0}
    if members is not None:
        row["members"] = members
    with open(os.path.join(f, "sweep.json"), "w") as out:
        json.dump({"printer": "L", "parts": {"a.stl+b.stl": row}}, out)
    parts = [("a.stl+b.stl", "x", {})]
    if ok:
        assert export._winner(f, parts, "L")["a.stl+b.stl"]["up"] == [1, 0, 0]
    else:
        with pytest.raises(export.InputError, match="no winner for a.stl\\+b.stl; rerun slice-sweep"):
            export._winner(f, parts, "L")


def test_f4_export_refuses_a_winner_row_without_an_infill_key(tmp_path, monkeypatch):
    row = {"status": "PASS", "up": [0, 0, 1], "supports": "tree"}
    folder_, *_ = _setup(tmp_path, monkeypatch, sweep=_sweep(parts={"part.stl": {"winner": 0, "rows": [row]}}))
    with pytest.raises(export.InputError, match="winner infill invalid for part.stl; rerun slice-sweep"):
        export.run(str(folder_))


def test_f4_a_null_infill_is_still_the_preset(tmp_path, monkeypatch):
    row = {"status": "PASS", "up": [0, 0, 1], "supports": "tree", "infill": None}
    folder_, *_ = _setup(tmp_path, monkeypatch, sweep=_sweep(parts={"part.stl": {"winner": 0, "rows": [row]}}))
    export.run(str(folder_))


@needs_orca
def test_f4_partial_sweep_drops_a_saved_row_without_an_infill_key(tmp_path, monkeypatch):
    f = _legacy(tmp_path, with_members=True)
    path = os.path.join(f, "sweep.json")
    old = json.load(open(path))
    del old["parts"]["a.stl+b.stl"]["rows"][0]["infill"]
    json.dump(old, open(path, "w"))
    _fake_sweep(monkeypatch)
    assert cli.main(["slice-sweep", f, "--part", "renamed.stl"]) == 0
    assert "a.stl+b.stl" not in json.load(open(path))["parts"]


def test_f5_a_replaced_report_keeps_its_permission_bits(tmp_path):
    out = tmp_path / "print.json"
    out.write_text("old")
    os.chmod(out, 0o600)
    report.write_text(str(out), "new")
    assert (out.read_text(), stat.S_IMODE(os.stat(out).st_mode)) == ("new", 0o600)
    report.write_bytes(str(out), b"newer")
    assert stat.S_IMODE(os.stat(out).st_mode) == 0o600


def test_f5_a_new_report_gets_the_umask_default(tmp_path):
    old = os.umask(0o022)
    try:
        report.write_text(str(tmp_path / "fresh.json"), "x")
    finally:
        os.umask(old)
    assert stat.S_IMODE(os.stat(tmp_path / "fresh.json").st_mode) == 0o644


@pytest.mark.parametrize("write", [False, True])
def test_f6_orient_refuses_a_plus_name_in_both_modes_and_writes_nothing(tmp_path, capsys, write):
    trimesh.creation.box((10, 10, 10)).export(tmp_path / "left+right.stl")
    args = ["orient", str(tmp_path / "left+right.stl")] + (["--write"] if write else [])
    assert cli.main(args) == 2
    assert 'part name left+right.stl in print.json has "+"' in capsys.readouterr().err
    assert os.listdir(tmp_path) == ["left+right.stl"]


def test_f6_assembly_refuses_a_plus_name_in_part_mate_and_step():
    from print_engineer import design
    a = design.Assembly(fixed="a.stl")
    for call in (lambda: a.part("l+r.stl", up=[0, 0, 1]), lambda: a.mate("l+r.stl", "b.stl", "glue", "PLA"),
                 lambda: a.mate("a.stl", "l+r.stl", "glue", "PLA"), lambda: a.step(["l+r.stl"]),
                 lambda: a.step([{"part": "l+r.stl"}])):
        with pytest.raises(ValueError, match='has "\\+"'):
            call()
    assert (a.parts, a.mates, a.steps) == ({}, [], [])
    a.part("ok.stl", up=[0, 0, 1])


def test_f6_bought_add_refuses_a_plus_name_and_writes_no_file(tmp_path):
    import subprocess
    import sys
    user_file = tmp_path / "user-bought.json"
    r = subprocess.run([sys.executable, "-B", "-m", "print_engineer", "bought", "add", "left+right", "--size", "10", "11",
                        "12", "--source", "caliper", "--ref", "measured"], cwd=os.path.dirname(os.path.dirname(__file__)),
                       env=dict(os.environ, PRINT_ENGINEER_BOUGHT=str(user_file)), capture_output=True, text=True)
    assert r.returncode == 2 and 'has "+"' in r.stderr
    assert os.listdir(tmp_path) == []
