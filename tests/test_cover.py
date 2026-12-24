import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from build123d import Align, Axis, Box, fillet
import pytest
import trimesh

from print_engineer import cover, owned, style
from print_engineer.cli import main
from test_target import _stl


def _read(path):
    return json.loads(path.read_text())


def _write(path, value):
    path.write_text(json.dumps(value))


def _command(baseline, target, candidates):
    args = ["cover", str(baseline), "--target", str(target)]
    for candidate in candidates:
        args.extend(("--candidate", str(candidate)))
    return args


SOCKET = {"socket": {"void": [[0, 0, 5]], "solid": [[0, 0, 15]], "margin_mm": 0.3}}


def _project(path, extra=(), styled=("part.stl",), mates=(), part=b"part"):
    """A folder of top-level parts with print.json, mates.json and (for `styled`) a style.json."""
    path.mkdir()
    names = ("part.stl", *extra)
    for name in names:
        (path / name).write_bytes(part if name == "part.stl" else name.encode())
    _write(path / "print.json", {"parts": {name: {"up": [0, 0, 1]} for name in names}})
    _write(path / "mates.json", list(mates))
    if styled:
        _write(path / "style.json", {"parts": {name: {"skin_before": "a", "skin": "b", "ops": []} for name in styled}})
    return path


def _target(path, labels=("part.stl",)):
    path.mkdir()
    _write(path / "target.json", {"mesh": "t.stl", "palette": {"w": [1, 1, 1]}, "parts": {n: "w" for n in labels}})
    return path


def _setup(tmp_path, names=("a",), interfaces={"part.stl": {}}, **options):
    baseline = _project(tmp_path / "baseline", styled=(), mates=options.pop("mates", ()), extra=options.get("extra", ()))
    if interfaces is not None:
        _write(baseline / "interfaces.json", interfaces)
    target = _target(tmp_path / "target", options.pop("labels", ("part.stl", *options.get("extra", ()))))
    return baseline, target, [_project(tmp_path / n, **options) for n in names]


def _stub(totals, codes=None, seen=None):
    """A stand-in for _child. totals: folder key -> score. codes: (key, stage) -> exit code."""
    codes = codes or {}

    def child(stage, folder, *options):
        folder = Path(folder)
        key = folder.parent.name if folder.name == "styled" else folder.name
        if seen is not None:
            seen.append((key, stage))
        if stage == "style":
            if (key, stage) not in codes:
                if seen is not None:
                    seen.append(("style.json", _read(folder / "style.json")))
                (folder / "styled").mkdir()
        elif stage == "look":
            if (key, stage) not in codes:
                result = folder / "look-target"
                result.mkdir()
                _write(result / "scores.json", {"total": totals[key], "views": {"front": {"score": totals[key]}}})
                (result / "front.png").write_bytes(b"overlay")
        return codes.get((key, stage), 0)

    return child


def _run(monkeypatch, tmp_path, totals, **kwargs):
    names = kwargs.pop("names", ("a", "b", "c"))
    codes = kwargs.pop("codes", None)
    baseline, target, candidates = _setup(tmp_path, names, **kwargs)
    monkeypatch.setattr(cover, "_child", _stub(totals, codes))
    code = main(_command(baseline, target, candidates))
    report = baseline / "cover-result" / "report.json"
    return code, (_read(report) if report.exists() else None), baseline


def test_every_candidate_is_scored_best_wins_and_tie_goes_to_first(tmp_path, monkeypatch):
    totals = {"baseline": 0.9, "candidate-0": 0.9001, "candidate-1": 0.95, "candidate-2": 0.95}
    code, report, baseline = _run(monkeypatch, tmp_path, totals)
    assert code == 0 and "stop_reason" not in report
    assert report["selected"] == "b"
    first, second, third = report["candidates"]
    assert [r["status"] for r in report["candidates"]] == ["scored"] * 3
    assert (first["improvement"], second["improvement"], third["improvement"]) == (0.0001, 0.05, 0.05)
    assert first["reason"] is None
    assert (baseline / "cover-result" / "winner" / "printable.json").exists() or (baseline / "cover-result" / "winner").is_dir()
    owned.check(baseline / "cover-result", "cover", "cover-result")


def test_nothing_better_selects_nothing(tmp_path, monkeypatch):
    code, report, baseline = _run(monkeypatch, tmp_path, {"baseline": 0.9, "candidate-0": 0.9, "candidate-1": 0.8},
                                  names=("a", "b"))
    assert code == 0 and report["selected"] is None
    assert [r["improvement"] for r in report["candidates"]] == [0.0, -0.1]
    assert not (baseline / "cover-result" / "winner").exists()


def test_stage_failure_is_a_failed_row_and_later_candidates_run(tmp_path, monkeypatch):
    code, report, _ = _run(monkeypatch, tmp_path, {"baseline": 0.5, "candidate-1": 0.6}, names=("a", "b"),
                           codes={("candidate-0", "style"): 1})
    assert code == 0 and report["selected"] == "b"
    assert report["candidates"][0] == dict(name="a", stage="style", status="failed", exit_code=1, reason=None,
                                           total=None, views=None, overlays=None, improvement=None)


def test_stage_error_is_an_error_row_published_then_exit_2(tmp_path, monkeypatch, capsys):
    code, report, baseline = _run(monkeypatch, tmp_path, {"baseline": 0.5, "candidate-1": 0.6}, names=("a", "b"),
                                  codes={("candidate-0", "check"): 3})
    assert code == 2 and report["selected"] == "b"
    assert (report["candidates"][0]["stage"], report["candidates"][0]["status"],
            report["candidates"][0]["exit_code"], report["candidates"][0]["total"]) == ("check", "error", 3, None)
    assert "cover: a: check error" in capsys.readouterr().err
    assert (baseline / "cover-result" / "winner").is_dir()


def test_baseline_look_failure_publishes_nothing(tmp_path, monkeypatch):
    code, report, baseline = _run(monkeypatch, tmp_path, {}, names=("a",), codes={("baseline", "look"): 2})
    assert code == 2 and report is None and not (baseline / "cover-result").exists()


@pytest.mark.parametrize("breakage", ["no-print", "bad-mates", "no-style", "style-shape", "bad-requirements", "mate-fields"])
def test_malformed_candidate_file_is_an_error_row(tmp_path, monkeypatch, capsys, breakage):
    baseline, target, candidates = _setup(tmp_path, ("a", "b"))
    bad = candidates[0]
    if breakage == "no-print":
        (bad / "print.json").unlink()
    elif breakage == "bad-mates":
        (bad / "mates.json").write_text("{")
    elif breakage == "no-style":
        (bad / "style.json").unlink()
    elif breakage == "bad-requirements":
        (bad / "requirements.json").write_text("{")      # the check stage would call this a failure, exit 1
    elif breakage == "mate-fields":
        _write(bad / "mates.json", [{"a": "part.stl"}])
    else:
        _write(bad / "style.json", {"parts": {}})
    monkeypatch.setattr(cover, "_child", _stub({"baseline": 0.5, "candidate-1": 0.6}))
    assert main(_command(baseline, target, candidates)) == 2
    report = _read(baseline / "cover-result" / "report.json")
    row = report["candidates"][0]
    assert (row["stage"], row["status"], row["exit_code"]) == ("source", "error", 2) and row["reason"]
    assert report["selected"] == "b"
    assert "cover: a: source error" in capsys.readouterr().err


def _refused(tmp_path, monkeypatch, capsys, message, **setup):
    baseline, target, candidates = _setup(tmp_path, **setup)
    monkeypatch.setattr(cover, "_child", lambda *_: pytest.fail("a stage ran"))
    assert main(_command(baseline, target, candidates)) == 2
    err = capsys.readouterr().err
    assert err.startswith("cover: ") and err.count("\n") == 1 and message in err
    assert not (baseline / "cover-result").exists()
    return err


def test_unlabelled_part_is_refused_by_folder_and_name(tmp_path, monkeypatch, capsys):
    err = _refused(tmp_path, monkeypatch, capsys, "trim.stl", extra=("trim.stl",), labels=("part.stl",))
    assert "baseline" in err and "target.json" in err


def test_unlabelled_candidate_trim_is_refused(tmp_path, monkeypatch, capsys):
    baseline, target, candidates = _setup(tmp_path)
    candidates.append(_project(tmp_path / "two", extra=("trim.stl",)))
    monkeypatch.setattr(cover, "_child", lambda *_: pytest.fail("a stage ran"))
    assert main(_command(baseline, target, candidates)) == 2
    err = capsys.readouterr().err
    assert "two" in err and "trim.stl" in err and "target.json" in err


def test_styled_part_needs_a_baseline_interfaces_entry(tmp_path, monkeypatch, capsys):
    _refused(tmp_path, monkeypatch, capsys, "interfaces.json", interfaces=None)
    shutil.rmtree(tmp_path / "a")
    for name in ("baseline", "target"):
        shutil.rmtree(tmp_path / name)
    err = _refused(tmp_path, monkeypatch, capsys, "part.stl", interfaces={})
    assert "interfaces.json" in err


def test_interfaces_entry_for_unknown_part_is_refused(tmp_path, monkeypatch, capsys):
    _refused(tmp_path, monkeypatch, capsys, "other.stl", interfaces={"part.stl": {}, "other.stl": {}})


def test_interfaces_shape_is_checked_and_empty_is_only_valid_there(tmp_path, monkeypatch, capsys):
    _refused(tmp_path, monkeypatch, capsys, "interfaces.json: part part.stl interface 'socket' needs 'solid'",
             interfaces={"part.stl": {"socket": {"void": [[0, 0, 0]], "margin_mm": 1}}})
    with pytest.raises(style.StyleError, match="nonempty"):
        style.check_interfaces({}, "style.json: part x")
    style.check_interfaces({}, "interfaces.json: part x", allow_empty=True)


def test_baseline_must_pass_its_own_interfaces(tmp_path, monkeypatch, capsys):
    baseline, target, candidates = _setup(tmp_path, interfaces={"part.stl": SOCKET})
    _stl(Box(10, 10, 20, align=(Align.CENTER, Align.CENTER, Align.MIN)), str(baseline / "part.stl"))
    monkeypatch.setattr(cover, "_child", lambda *_: pytest.fail("a stage ran"))
    assert main(_command(baseline, target, candidates)) == 2
    err = capsys.readouterr().err
    assert "part.stl" in err and "socket" in err and "interfaces.json" in err


@pytest.mark.parametrize("screw", [{}, {"at": None, "axis": None}, {"at": [0, 0]}, {"at": [0, 9, 0], "axis": "+x"}])
def test_a_wrong_joint_in_the_baseline_is_not_blamed_on_the_candidates(tmp_path, monkeypatch, capsys, screw):
    baseline, target, candidates = _setup(tmp_path, extra=("trim.stl",), interfaces={"part.stl": {}})
    _write(baseline / "assembly.json", {"fixed": ["part.stl"], "steps": [{"add": ["part.stl", "trim.stl"]}], "hinges": {
        "trim.stl": {"on": "part.stl", "point": [0, 0, 0], "axis": "x", "limit": 90}}})
    _write(baseline / "mates.json", [{"a": "part.stl", "b": "trim.stl", "kind": "screw", "material": "PLA", **screw}])
    monkeypatch.setattr(cover, "_child", lambda *_: pytest.fail("a stage ran"))
    assert main(_command(baseline, target, candidates)) == 2
    assert "cover: baseline: a hinge, screw, snap or glue row is wrong" in capsys.readouterr().err


@pytest.mark.parametrize("styled", [True, False])
def test_candidate_must_keep_every_baseline_part_byte_for_byte(tmp_path, monkeypatch, styled):
    baseline, target, candidates = _setup(tmp_path, ("a",), extra=("trim.stl",), interfaces={"part.stl": {}})
    victim = "part.stl" if styled else "trim.stl"
    (candidates[0] / victim).write_bytes(b"changed")
    monkeypatch.setattr(cover, "_child", _stub({"baseline": 0.5, "candidate-0": 0.9}))
    assert main(_command(baseline, target, candidates)) == 0
    row = _read(baseline / "cover-result" / "report.json")["candidates"][0]
    assert (row["stage"], row["status"], row["exit_code"]) == ("source", "failed", 1)
    assert victim in row["reason"] and "baseline" in row["reason"]


def test_candidate_print_json_entry_must_equal_the_baseline(tmp_path, monkeypatch):
    baseline, target, candidates = _setup(tmp_path)
    _write(candidates[0] / "print.json", {"parts": {"part.stl": {"up": [0, 0, 1], "walls": 1}}})
    monkeypatch.setattr(cover, "_child", _stub({"baseline": 0.5, "candidate-0": 0.9}))
    assert main(_command(baseline, target, candidates)) == 0
    row = _read(baseline / "cover-result" / "report.json")["candidates"][0]
    assert row["stage"] == "source" and "print.json" in row["reason"] and "part.stl" in row["reason"]


def test_candidate_mates_must_contain_every_baseline_mate(tmp_path, monkeypatch):
    mate = {"a": "part.stl", "b": "trim.stl", "kind": "glue", "material": "PLA"}
    baseline, target, candidates = _setup(tmp_path, ("a", "b", "c"), extra=("trim.stl",), mates=[mate])
    _write(candidates[0] / "mates.json", [])
    _write(candidates[1] / "mates.json", [{"material": "PLA", "kind": "glue", "b": "trim.stl", "a": "part.stl"},
                                          {"a": "x", "b": "y", "kind": "glue", "material": "PLA"}])
    _write(candidates[2] / "mates.json", [dict(mate, material="PETG")])
    monkeypatch.setattr(cover, "_child", _stub({"baseline": 0.5, "candidate-1": 0.9}))
    assert main(_command(baseline, target, candidates)) == 0
    rows = _read(baseline / "cover-result" / "report.json")["candidates"]
    assert [r["stage"] for r in rows] == ["source", "look", "source"]
    assert "mates.json" in rows[0]["reason"] and "part.stl" in rows[0]["reason"]


def test_baseline_interfaces_are_merged_into_the_scratch_style_json_only(tmp_path, monkeypatch):
    other = {"void": [[1, 1, 1]], "solid": [[2, 2, 2]], "margin_mm": 0.5}
    mine = {"void": [[3, 3, 3]], "solid": [[4, 4, 4]], "margin_mm": 0.1}
    baseline, target, candidates = _setup(tmp_path, ("a", "b"))
    _stl(Box(10, 10, 20, align=(Align.CENTER, Align.CENTER, Align.MIN)), str(baseline / "part.stl"))
    for folder in candidates:
        shutil.copy(baseline / "part.stl", folder / "part.stl")
    _write(baseline / "interfaces.json", {"part.stl": {"socket": {"void": [[20, 0, 10]], "solid": [[0, 0, 10]],
                                                                    "margin_mm": 0.3}}})
    _write(candidates[0] / "style.json", {"parts": {"part.stl": {
        "skin_before": "a", "skin": "b", "ops": [], "interfaces": {"socket": mine, "own": other}}}})
    seen = []
    monkeypatch.setattr(cover, "_child", _stub({"baseline": 0.5, "candidate-0": 0.6, "candidate-1": 0.6}, seen=seen))
    original = _read(candidates[0] / "style.json")
    original_b = _read(candidates[1] / "style.json")
    assert main(_command(baseline, target, candidates)) == 0
    merged = [value for key, value in seen if key == "style.json"]
    assert set(merged[0]["parts"]["part.stl"]["interfaces"]) == {"socket", "own"}
    assert merged[0]["parts"]["part.stl"]["interfaces"]["socket"]["margin_mm"] == 0.3
    assert merged[0]["parts"]["part.stl"]["interfaces"]["own"] == other
    assert merged[1]["parts"]["part.stl"]["interfaces"] == {"socket": _read(baseline / "interfaces.json")["part.stl"]["socket"]}
    assert _read(candidates[0] / "style.json") == original and _read(candidates[1] / "style.json") == original_b


def test_empty_baseline_interfaces_add_nothing(tmp_path, monkeypatch):
    baseline, target, candidates = _setup(tmp_path, ("a",))
    seen = []
    monkeypatch.setattr(cover, "_child", _stub({"baseline": 0.5, "candidate-0": 0.6}, seen=seen))
    assert main(_command(baseline, target, candidates)) == 0
    assert "interfaces" not in [v for k, v in seen if k == "style.json"][0]["parts"]["part.stl"]


@pytest.mark.parametrize("invalid", ["nested", "duplicate", "symlink", "unowned"])
def test_invalid_input_leaves_sources_alone(tmp_path, monkeypatch, invalid):
    baseline, target, candidate = (tmp_path / name for name in ("baseline", "target", "candidate"))
    for folder in (baseline, target, candidate):
        folder.mkdir()
    candidates = [candidate]
    if invalid == "nested":
        target = candidate / "nested"
        target.mkdir()
    elif invalid == "duplicate":
        candidates.append(candidate)
    elif invalid == "symlink":
        (candidate / "other.json").symlink_to(target)
    else:
        (baseline / "cover-result").mkdir()
        (baseline / "cover-result" / "mine.txt").write_text("keep")
    monkeypatch.setattr(cover, "_child", lambda *_: pytest.fail("child ran on invalid input"))
    assert main(_command(baseline, target, candidates)) == 2
    if invalid == "unowned":
        assert (baseline / "cover-result" / "mine.txt").read_text() == "keep"
    else:
        assert not (baseline / "cover-result").exists()


def test_another_part_may_not_fill_a_required_opening(tmp_path):
    baseline, styled = tmp_path / "baseline", tmp_path / "styled"
    baseline.mkdir(), styled.mkdir()

    def box(folder, name, size, z=0):
        trimesh.creation.box((size, size, 4), trimesh.transformations.translation_matrix((0, 0, z))).export(folder / name)

    interfaces = {"part.stl": {"socket": {"void": [[0, 0, 0]], "solid": [[9, 9, 9]], "margin_mm": 0.3}}}
    parts = {name: {} for name in ("part.stl", "near.stl", "drawer.stl")}
    box(baseline, "near.stl", 2, z=10), box(baseline, "drawer.stl", 2)      # the drawer fills the socket by design
    box(styled, "near.stl", 2, z=10), box(styled, "drawer.stl", 3), box(styled, "trim.stl", 2, z=10)

    def problem():
        info = {"print": {"parts": {**parts, "trim.stl": {}}}, "styled": {"near.stl", "drawer.stl"}}
        return cover._blocked_opening(baseline, styled, parts, info, interfaces)

    assert problem() is None
    box(styled, "near.stl", 2)                                              # a restyled neighbour grew into it
    assert problem() == "near.stl: blocks the opening socket of part.stl"
    box(styled, "near.stl", 2, z=10), box(styled, "trim.stl", 2, z=2.1)     # 0.1 mm away, inside the margin
    assert problem() == "trim.stl: blocks the opening socket of part.stl"
    (styled / "trim.stl").unlink()
    assert "trim.stl" in problem()


def _source(tmp_path, change, baseline_change=lambda folder: None, **options):
    """`_source_problem` for one candidate after `change(folder)`."""
    tmp_path.mkdir(exist_ok=True)
    baseline = _project(tmp_path / "baseline", styled=(), extra=("trim.stl",), **options)
    baseline_change(baseline)
    folder = tmp_path / "a"
    shutil.copytree(baseline, folder)
    _write(folder / "style.json", {"parts": {"part.stl": {}}})
    change(folder)
    return cover._source_problem(baseline, folder, cover._load(baseline, False), cover._load(folder, True))


def test_candidate_may_not_waive_supports_for_a_baseline_part(tmp_path):
    def waive(part, mates=()):
        def change(folder):
            printed = _read(folder / "print.json")
            printed["parts"]["new.stl"] = {"up": [0, 0, 1]}
            printed["supports"] = [{"part": part, "reason": "x"}]
            _write(folder / "print.json", printed)
            _write(folder / "mates.json", list(mates))
        return change

    assert "supports" in _source(tmp_path / "1", waive("part.stl"))
    assert _source(tmp_path / "2", waive("new.stl")) is None                   # its own trim is the candidate's choice
    joined = {"a": "part.stl", "b": "new.stl", "kind": "print-in-place"}      # one print job: the waiver covers both
    assert "supports" in _source(tmp_path / "3", waive("new.stl", [joined]))
    (tmp_path / "4").mkdir()
    already = lambda folder: _write(folder / "print.json", {**_read(folder / "print.json"),
                                                            "supports": [{"part": "part.stl", "reason": "x"}]})
    assert _source(tmp_path / "4", lambda folder: None, already) is None       # the baseline waives it too


def test_malformed_supports_is_an_error(tmp_path):
    with pytest.raises(ValueError, match="supports"):
        _source(tmp_path, lambda folder: _write(folder / "print.json", {"parts": {}, "supports": 5}))


def test_candidate_may_not_change_baseline_stock_or_bought_parts(tmp_path):
    def hardware(folder):
        (folder / "pin.stl").write_bytes(b"pin")
        _write(folder / "assembly.json", {"stock": {"pin.stl": {"diameter": 1.75}}, "steps": [
            {"add": ["part.stl", "pin.stl", {"part": "bought:board", "pos": [0, 0, 0], "rot": [0, 0, 0]}]}]})
        registry(folder, board=20)

    def registry(folder, **sizes):
        _write(folder / "bought-parts.json", {"caliper": {}, "parts": {
            name: {"size": [size] * 3, "source": "caliper", "ref": "mine", "keepouts": []} for name, size in sizes.items()}})

    assert _source(tmp_path / "1", lambda f: registry(f, board=20, magnet=3), hardware) is None
    assert "bought:board" in _source(tmp_path / "2", lambda f: registry(f, board=5), hardware)
    assert "bought:board" in _source(tmp_path / "3", lambda f: (f / "bought-parts.json").unlink(), hardware)
    assert "pin.stl" in _source(tmp_path / "4", lambda f: (f / "pin.stl").write_bytes(b"short"), hardware)
    assert "pin.stl" in _source(tmp_path / "5", lambda f: (f / "pin.stl").unlink(), hardware)


def test_stock_and_bought_parts_may_not_fill_a_required_opening(tmp_path):
    baseline, styled = tmp_path / "baseline", tmp_path / "styled"
    interfaces = {"part.stl": {"socket": {"void": [[0, 0, 0]], "solid": [[9, 9, 9]], "margin_mm": 0.3}}}
    for folder in (baseline, styled):
        folder.mkdir()
        trimesh.creation.box((4, 4, 4), trimesh.transformations.translation_matrix((0, 0, 20))).export(folder / "part.stl")
        _write(folder / "print.json", {"parts": {"part.stl": {}}})
        _write(folder / "mates.json", [])
        _write(folder / "assembly.json", {"steps": [{"add": ["part.stl"]}]})
        _write(folder / "bought-parts.json", {"caliper": {}, "parts": {
            "board": {"size": [6, 6, 2], "source": "caliper", "ref": "mine", "keepouts": []}}})
    info = {"print": {"parts": {"part.stl": {}}}, "styled": set()}

    def problem():
        return cover._blocked_opening(baseline, styled, {"part.stl"}, info, interfaces)

    assert problem() is None
    trimesh.creation.cylinder(radius=0.875, height=10, sections=64).export(styled / "pin.stl")
    _write(styled / "assembly.json", {"stock": {"pin.stl": {"diameter": 1.75}}, "steps": [{"add": ["part.stl", "pin.stl"]}]})
    assert problem() == "pin.stl: blocks the opening socket of part.stl"
    board = {"steps": [{"add": ["part.stl", {"part": "bought:board", "pos": [0, 0, -1], "rot": [0, 0, 0]}]}]}
    _write(styled / "assembly.json", board)
    assert problem() == "bought:board: blocks the opening socket of part.stl"
    _write(baseline / "assembly.json", board)                                 # it sat there in the baseline too
    assert problem() is None


def test_neighbour_already_inside_the_margin_may_not_come_closer(tmp_path):
    baseline, styled = tmp_path / "baseline", tmp_path / "styled"
    baseline.mkdir(), styled.mkdir()
    interfaces = {"part.stl": {"socket": {"void": [[0, 0, 0]], "solid": [[9, 9, 9]], "margin_mm": 0.3}}}
    parts = {"part.stl": {}, "near.stl": {}}
    info = {"print": {"parts": parts}, "styled": {"near.stl"}}
    for gap, blocked in ((0.2, False), (0.1, True), (-1, True)):
        for folder, clearance in ((baseline, 0.2), (styled, gap)):
            trimesh.creation.box((4, 4, 4), trimesh.transformations.translation_matrix((0, 0, 2 + clearance))).export(
                folder / "near.stl")
        assert bool(cover._blocked_opening(baseline, styled, parts, info, interfaces)) is blocked


def test_target_files_with_generated_names_are_copied_and_baseline_interfaces_reach_the_candidate(tmp_path, monkeypatch):
    baseline, target, candidates = _setup(tmp_path)
    (target / "guide").mkdir()
    (target / "guide" / "front.png").write_bytes(b"png")
    (target / "view.glb").write_bytes(b"glb")
    _write(candidates[0] / "interfaces.json", {"part.stl": {"weak": {}}})
    seen, stub = [], _stub({"baseline": 0.5, "candidate-0": 0.9})

    def child(stage, folder, *options):
        for option in options:
            if option.startswith("--target="):
                copied = Path(option.partition("=")[2])
                seen.append((copied / "view.glb").is_file() and (copied / "guide" / "front.png").is_file())
        if stage == "style":
            assert _read(Path(folder) / "interfaces.json") == {"part.stl": {}}
        return stub(stage, folder, *options)

    monkeypatch.setattr(cover, "_child", child)
    assert main(_command(baseline, target, candidates)) == 0
    assert seen == [True, True]


def _assembled(folder):
    """part.stl, trim.stl, a cut pin and a bought board, with a step, motion and stock."""
    (folder / "pin.stl").write_bytes(b"pin")
    _write(folder / "assembly.json", {
        "stock": {"pin.stl": {"diameter": 1.75}}, "fixed": ["part.stl"], "glued": [],
        "motion": {"trim.stl": {"axis": "x", "travel": 5}},
        "steps": [{"add": ["part.stl", "pin.stl", {"part": "bought:board", "pos": [0, 0, 0], "rot": [0, 0, 0]}], "down": "-z"},
                  {"add": ["trim.stl"]}]})
    _write(folder / "bought-parts.json", {"caliper": {}, "parts": {
        "board": {"size": [20, 20, 2], "source": "caliper", "ref": "mine", "keepouts": []}}})


def _edit(name, change):
    def run(folder):
        value = _read(folder / name)
        change(value)
        _write(folder / name, value)
    return run


def _new_trim(*mates, glued=()):
    def change(folder):
        (folder / "new.stl").write_bytes(b"new")
        _edit("print.json", lambda p: p["parts"].update({"new.stl": {"up": [0, 0, 1]}}))(folder)
        _edit("assembly.json", lambda a: (a["steps"][1]["add"].append("new.stl"), a["glued"].extend(glued)))(folder)
        _edit("mates.json", lambda m: m.extend(mates))(folder)
    return change


@pytest.mark.parametrize(("change", "words"), [
    (_edit("assembly.json", lambda a: a["steps"][0]["add"].pop()), "bought:board"),
    (_edit("assembly.json", lambda a: (a["steps"][0]["add"].pop(1), a.pop("stock"))), "pin.stl"),
    (_edit("assembly.json", lambda a: a["steps"][0]["add"][2].update(pos=[0, 0, 9])), "bought:board"),
    (_edit("assembly.json", lambda a: a["motion"]["trim.stl"].update(travel=1)), "trim.stl"),
    (_edit("assembly.json", lambda a: a.update(covers=["trim.stl"], motion={})), "trim.stl"),
    (_edit("assembly.json", lambda a: a.update(flex=[{"part": "part.stl"}])), "part.stl"),
    (_edit("assembly.json", lambda a: a.update(hinges={"part.stl": {"limit": 90}})), "hinges of part.stl"),
    (_edit("assembly.json", lambda a: a["glued"].append(["part.stl", "trim.stl"])), "glued"),
    (lambda folder: (folder / "assembly.json").unlink(), "assembly.json"),
    (_edit("mates.json", lambda m: m.append({"a": "part.stl", "b": "trim.stl", "kind": "pivot-hold"})), "mates.json"),
    (_new_trim({"a": "part.stl", "b": "new.stl", "kind": "print-in-place"},
               {"a": "new.stl", "b": "trim.stl", "kind": "print-in-place"}), "joined"),
])
def test_candidate_must_keep_what_the_baseline_assembly_says(tmp_path, change, words):
    assert words in (_source(tmp_path, change, _assembled) or "")


@pytest.mark.parametrize(("key", "value"), [
    ("hinges", []), ("hinges", None), ("motion", []), ("stock", []), ("glued", {}), ("fixed", 1), ("flex", {}), ("chains", 1)])
def test_a_value_of_the_wrong_kind_is_named(tmp_path, key, value):
    _write(tmp_path / "assembly.json", {"steps": [{"add": ["part.stl"]}], key: value})
    with pytest.raises(ValueError, match=f"assembly.json: {key} is a"):
        cover._assembly(tmp_path)


@pytest.mark.parametrize("joint", [
    {"kind": "snap"}, {"kind": "screw", "at": [0, 0, 0], "axis": "+x"},
    {"kind": "screw", "at": [0, 9, 0], "axis": "+x"}, None])
def test_new_trim_may_not_lock_a_hinged_part(tmp_path, joint):
    """A lid clip or the pivot screw does not make lid and body one body; without a hinge the same joint does."""
    def baseline(folder, hinged=True):
        _assembled(folder)
        _edit("assembly.json", lambda a: a.update(motion={}, **({"hinges": {"trim.stl": {
            "on": "part.stl", "point": [0, 0, 0], "axis": "x", "limit": 90}}} if hinged else {})))(folder)
        _edit("mates.json", lambda m: m.extend([{"a": "part.stl", "b": "trim.stl", **joint}] if joint else []))(folder)

    change = _new_trim({"a": "trim.stl", "b": "new.stl", "kind": "glue"}, {"a": "part.stl", "b": "new.stl", "kind": "glue"},
                       glued=[["trim.stl", "new.stl"]])
    if joint and joint.get("at") == [0, 9, 0]:      # off the hinge line: the baseline itself is refused
        with pytest.raises(ValueError, match="hinged, but joined to part.stl"):
            _source(tmp_path / "hinged", change, baseline)
    else:
        assert "not one body in the baseline" in (_source(tmp_path / "hinged", change, baseline) or "")
    still = _source(tmp_path / "still", change, lambda folder: baseline(folder, hinged=False))
    assert still is None if joint else "not one body" in still


def test_a_new_part_may_not_be_hinged(tmp_path):
    def change(folder):
        _new_trim()(folder)
        _edit("assembly.json", lambda a: a.update(hinges={"new.stl": {"limit": 90}}))(folder)
    assert "hinges of new.stl" in (_source(tmp_path, change, _assembled) or "")


def test_candidate_may_add_trim_steps_mates_and_glue(tmp_path):
    glue = {"a": "part.stl", "b": "new.stl", "kind": "glue"}
    assert _source(tmp_path, _new_trim(glue, glued=[["part.stl", "new.stl"]]), _assembled) is None


def test_support_waiver_may_not_move_to_joined_trim(tmp_path):
    def baseline(folder):
        _edit("print.json", lambda p: p.update(supports=[{"part": "part.stl", "reason": "x"}]))(folder)

    def moved(folder):
        printed = _read(folder / "print.json")
        printed["parts"]["new.stl"] = {"up": [0, 0, 1]}
        printed["supports"][0]["part"] = "new.stl"
        _write(folder / "print.json", printed)
        _write(folder / "mates.json", [{"a": "part.stl", "b": "new.stl", "kind": "print-in-place"}])

    assert "supports" in _source(tmp_path, moved, baseline)


@pytest.mark.parametrize("where", ["print", "assembly", "mates"])
def test_candidate_part_outside_its_folder_is_an_error_row(tmp_path, monkeypatch, where):
    outside = str(tmp_path / "b" / "part.stl")
    baseline, target, candidates = _setup(tmp_path, ("a", "b"), labels=("part.stl", outside))
    if where == "print":
        _write(candidates[0] / "print.json", {"parts": {"part.stl": {"up": [0, 0, 1]}, outside: {"up": [0, 0, 1]}}})
    elif where == "assembly":
        _write(candidates[0] / "assembly.json", {"steps": [{"add": ["part.stl", "../candidate-1/part.stl"]}]})
    else:
        _write(candidates[0] / "mates.json", [{"a": "part.stl", "b": outside, "kind": "glue"}])
    seen = []
    monkeypatch.setattr(cover, "_child", _stub({"baseline": 0.5, "candidate-1": 0.9}, seen=seen))
    assert main(_command(baseline, target, candidates)) == 2
    report = _read(baseline / "cover-result" / "report.json")
    assert (report["candidates"][0]["stage"], report["candidates"][0]["status"]) == ("source", "error")
    assert "top-level" in report["candidates"][0]["reason"] and report["selected"] == "b"
    assert not any(key == "candidate-0" for key, _ in seen)


@pytest.mark.parametrize("broken", ["_source_problem", "_merge_interfaces", "_blocked_opening", "_measure"])
def test_an_exception_on_one_candidate_keeps_the_others(tmp_path, monkeypatch, broken):
    baseline, target, candidates = _setup(tmp_path, ("a", "b"))
    real = getattr(cover, broken)

    def fail(*args):
        if any("candidate-1" in str(a) for a in args):
            raise RuntimeError("boom")
        return real(*args)

    monkeypatch.setattr(cover, broken, fail)
    monkeypatch.setattr(cover, "_child", _stub({"baseline": 0.5, "candidate-0": 0.9, "candidate-1": 0.95}))
    assert main(_command(baseline, target, candidates)) == 2
    report = _read(baseline / "cover-result" / "report.json")
    assert report["selected"] == "a" and (baseline / "cover-result" / "winner").is_dir()
    assert report["candidates"][1]["status"] == "error" and "boom" in report["candidates"][1]["reason"]


def test_opening_guard_at_the_contact_point_and_without_a_distance(tmp_path, monkeypatch):
    baseline, styled = tmp_path / "baseline", tmp_path / "styled"
    baseline.mkdir(), styled.mkdir()
    interfaces = {"part.stl": {"socket": {"void": [[0, 0, 0]], "solid": [[9, 9, 9]], "margin_mm": 0.3}}}
    parts = {"part.stl": {}, "lid.stl": {}}

    def blocked(was, gap):
        for folder, clearance in ((baseline, was), (styled, gap)):
            trimesh.creation.box((4, 4, 4), trimesh.transformations.translation_matrix((0, 0, 2 + clearance))).export(
                folder / "lid.stl")
        return bool(cover._blocked_opening(baseline, styled, parts, {"print": {"parts": parts}, "styled": {"lid.stl"}}, interfaces))

    assert not blocked(0, 0) and blocked(0, -0.1) and blocked(0.003, -0.003)
    real = style.depth
    calls = []
    monkeypatch.setattr(style, "depth",
                        lambda m, p: (calls.append(1), real(m, p) * (float("nan") if len(calls) % 2 == 0 else 1))[1])
    assert blocked(1, -1)                                                     # the baseline distance is NaN


def test_opening_guard_sees_a_part_of_overlapping_shells_as_solid(tmp_path):
    (tmp_path / "base").mkdir(), (tmp_path / "styled").mkdir()
    box = trimesh.creation.box((10, 10, 10))
    trimesh.util.concatenate([box, trimesh.creation.box((4, 4, 20))]).export(tmp_path / "styled" / "trim.stl")
    interfaces = {"part.stl": {"socket": {"void": [[3, 0, 0]], "solid": [[9, 9, 9]], "margin_mm": 0.3}}}
    info = {"print": {"parts": {"trim.stl": {}}}, "styled": set()}
    assert cover._blocked_opening(tmp_path / "base", tmp_path / "styled", {}, info, interfaces)


@pytest.mark.parametrize("kinds", [
    ("glue", "glue"), ("snap", "screw"), ("glue", "snap"), ("glue", "press"), ("glue", "slide"),
    *((rigid, printed) for rigid in ("glue", "snap", "screw") for printed in ("pivot-hold", "print-in-place"))])
def test_trim_may_not_hold_separate_baseline_parts_together(tmp_path, kinds):
    def add(folder):
        (folder / "arm.stl").write_bytes(b"arm")
        printed = _read(folder / "print.json")
        printed["parts"]["arm.stl"] = {"up": [0, 0, 1]}
        _write(folder / "print.json", printed)

    def bridge(folder):
        rows = [{"a": part, "b": "new.stl", "kind": kind} for part, kind in zip(("part.stl", "arm.stl"), kinds)]
        _write(folder / "mates.json", rows)

    assert "not one body" in (_source(tmp_path, bridge, add) or "")


def _hinge(folder):
    (folder / "arm.stl").write_bytes(b"arm")
    _write(folder / "print.json", {"parts": {n: {"up": [0, 0, 1]} for n in ("part.stl", "trim.stl", "arm.stl")}})
    _write(folder / "mates.json", [{"a": "part.stl", "b": "arm.stl", "kind": "pivot-hold"}])
    _write(folder / "assembly.json", {"steps": [{"add": ["part.stl", "arm.stl"]}], "fixed": ["part.stl"], "glued": []})


def _glue_new(*parts, **assembly):
    def change(folder):
        a, mates = _read(folder / "assembly.json"), _read(folder / "mates.json")
        a["steps"][-1]["down"] = "-z"      # no longer the last step
        a["steps"].append({"add": ["new.stl"]})
        a["glued"] += [[part, "new.stl"] for part in parts]
        a.update(assembly)
        _write(folder / "assembly.json", a)
        _write(folder / "mates.json", mates + [{"a": part, "b": "new.stl", "kind": "glue"} for part in parts])

    return change


@pytest.mark.parametrize("change, words", [
    (_glue_new("part.stl", "arm.stl"), "not one body"),
    (_glue_new("arm.stl", motion={"new.stl": {"axis": "x", "travel": 3}}), "motion of new.stl"),
    (_glue_new("arm.stl", fixed=["part.stl", "new.stl"]), "fixed of new.stl"),
])
def test_trim_may_not_lock_move_or_fix_a_printed_hinge(tmp_path, change, words):
    assert words in (_source(tmp_path, change, _hinge) or "")


@pytest.mark.parametrize("kind", ["pivot-hold", "print-in-place", "press", "slide", "rotate"])
@pytest.mark.parametrize("two", [False, True])
def test_mixed_joints_may_not_lock_a_printed_hinge(tmp_path, kind, two):
    """Glued to one half and jointed to the other, straight or through a second new part."""
    def change(folder):
        _glue_new("part.stl")(folder)
        far = "new2.stl" if two else "new.stl"
        extra = [{"a": "new.stl", "b": "new2.stl", "kind": "glue"}] if two else []
        _write(folder / "mates.json", _read(folder / "mates.json") + extra + [{"a": far, "b": "arm.stl", "kind": kind}])

    assert "not one body" in (_source(tmp_path, change, _hinge) or "")


def test_trim_may_cover_the_seam_of_one_glued_body(tmp_path):
    def glued(folder):
        _hinge(folder)
        _write(folder / "mates.json", [{"a": "part.stl", "b": "arm.stl", "kind": "glue"}])
        _edit("assembly.json", lambda a: a.update(glued=[["part.stl", "arm.stl"]]))(folder)

    assert _source(tmp_path, _glue_new("part.stl", "arm.stl"), glued) is None


def test_trim_on_one_side_of_a_hinge_is_allowed(tmp_path):
    assert _source(tmp_path, _glue_new("arm.stl"), _hinge) is None
    assert _source(tmp_path / "2", _glue_new("part.stl", fixed=["part.stl", "new.stl"]), _hinge) is None


def test_recipe_files_in_generated_folders_are_refused_by_name(tmp_path, monkeypatch):
    baseline, target, candidates = _setup(tmp_path)
    _write(candidates[0] / "style.json", {"parts": {"part.stl": {"skin_before": "styled/part.stl", "skin": "b", "ops": []}}})
    monkeypatch.setattr(cover, "_child", _stub({"baseline": 0.5}))
    assert main(_command(baseline, target, candidates)) == 2
    assert "generated folder" in _read(baseline / "cover-result" / "report.json")["candidates"][0]["reason"]


def test_candidate_names_that_differ_only_in_case_are_refused(tmp_path, capsys):
    baseline, target, _ = _setup(tmp_path)
    folders = [_project(tmp_path / top / name) for top, name in (("x", "Round"), ("y", "round")) if not (tmp_path / top).mkdir()]
    assert main(_command(baseline, target, folders)) == 2
    assert "duplicate candidate name" in capsys.readouterr().err


def test_a_loose_baseline_stl_is_a_baseline_part(tmp_path):
    def wall(folder):
        _hinge(folder)
        (folder / "assembly.json").unlink()
        (folder / "wall.stl").write_bytes(b"wall")
        _write(folder / "mates.json", [{"a": n, "b": "wall.stl", "kind": "print-in-place"} for n in ("part.stl", "arm.stl")])

    assert _source(tmp_path, lambda folder: None, wall) is None
    glue = _edit("mates.json", lambda m: m.append({"a": "trim.stl", "b": "wall.stl", "kind": "glue"}))
    assert "joins two baseline parts" in _source(tmp_path / "2", glue, wall)


def test_candidate_must_keep_a_loose_obstacle(tmp_path):
    def obstacle(folder):
        (folder / "desk.stl").write_bytes(b"desk")

    problem = _source(tmp_path, lambda folder: (folder / "desk.stl").unlink(), obstacle)
    assert problem and "desk.stl" in problem


def test_a_loose_stl_with_a_generated_looking_name_reaches_the_motion_check(tmp_path):
    """Only an STL is an obstacle, and style and cover write no STL under these names."""
    folder, copy = tmp_path / "p", tmp_path / "copy"
    folder.mkdir()
    stls = [".cover-result-x.stl", ".look-target-x.STL", ".print-projects.stl", ".styled-stop.stl", "print-projects-previous-x.stl"]
    for name in (*stls, ".styled-old", "look.png"):
        (folder / name).write_bytes(b"x")
    cover._copy_input(folder, copy)
    assert sorted(p.name for p in copy.iterdir()) == stls
    assert sorted(style._tree(str(copy))) == stls
    problem = _source(tmp_path / "2", lambda f: (f / stls[3]).unlink(), lambda f: (f / stls[3]).write_bytes(b"stop"))
    assert problem == ".styled-stop.stl: missing in the candidate; copy it from the baseline"


@pytest.mark.parametrize("change", ["none", "buffer", "missing"])
def test_a_gltf_part_is_compared_with_its_buffers(tmp_path, change):
    def gltf(folder, size=20):
        box = trimesh.creation.box([size] * 3)
        box.unmerge_vertices()                      # a corner per face, with its normal: check merges them
        box = trimesh.Trimesh(box.vertices, box.faces, vertex_normals=box.vertex_normals, process=False)
        for name, data in trimesh.Scene(box).export(file_type="gltf", include_normals=True).items():
            (folder / ("desk.gltf" if name == "model.gltf" else name)).write_bytes(data)
        return folder / "desk.gltf"

    def baseline(folder):
        gltf(folder)
        _edit("print.json", lambda p: p["parts"].update({"desk.gltf": {"up": [0, 0, 1]}}))(folder)

    def candidate(folder):
        text = (folder / "desk.gltf").read_bytes()
        if change == "buffer":
            gltf(folder, 10).write_bytes(text)      # the same .gltf over a smaller box
        if change == "missing":
            for path in folder.glob("*.bin"):
                path.unlink()

    problem = _source(tmp_path, candidate, baseline)
    assert problem == (None if change == "none" else "desk.gltf: differs from the baseline; copy it from the baseline")


@pytest.mark.parametrize("change", [{"steps": [{"add": [item]}]} for item in (3, ["part.stl"], {"pos": [0, 0, 0]}, {"part": 3})]
                         + [{"flex": [row]} for row in ("part.stl", {}, {"part": 3})])
def test_an_item_or_flex_row_without_a_part_name_is_named(tmp_path, change):
    _write(tmp_path / "assembly.json", {"steps": [{"add": ["part.stl"]}], **change})
    with pytest.raises(ValueError, match="assembly.json: (a step item|a flex row) must name a part"):
        cover._assembly(tmp_path)


@pytest.mark.parametrize("name, value", [
    ("print.json", {"parts": {"part.stl": {"up": [0, 0, 1]}, "models/trim.stl": {"up": [0, 0, 1]}}}),
    ("print.json", {"parts": {"part.stl": {"up": [0, 0, 1]}, "bought:../x": {"up": [0, 0, 1]}}}),
    ("assembly.json", {"steps": [{"add": ["part.stl"]}], "stock": {"models/pin.stl": {"diameter": 1.75}}}),
    ("assembly.json", []),
])
def test_bad_names_and_shapes_stop_only_that_candidate(tmp_path, monkeypatch, name, value):
    baseline, target, candidates = _setup(tmp_path, ("a", "b"))
    _write(candidates[0] / name, value)
    seen = []
    monkeypatch.setattr(cover, "_child", _stub({"baseline": 0.5, "candidate-1": 0.9}, seen=seen))
    assert main(_command(baseline, target, candidates)) == 2
    report = _read(baseline / "cover-result" / "report.json")
    assert report["candidates"][0]["status"] == "error" and report["selected"] == "b"
    assert not any(key == "candidate-0" for key, _ in seen)


def test_baseline_stock_outside_the_folder_is_refused(tmp_path, monkeypatch, capsys):
    baseline, target, candidates = _setup(tmp_path)
    _write(baseline / "assembly.json", {"steps": [{"add": ["part.stl"]}], "stock": {"../pin.stl": {"diameter": 1.75}}})
    assert main(_command(baseline, target, candidates)) == 2
    assert "top-level" in capsys.readouterr().err


def test_a_missing_overlay_does_not_block_the_next_run(tmp_path, monkeypatch, capsys):
    baseline, target, candidates = _setup(tmp_path, ("a", "b"))
    stub = _stub({"baseline": 0.5, "candidate-0": 0.9, "candidate-1": 0.8})

    def child(stage, folder, *options):
        code = stub(stage, folder, *options)
        if stage == "look" and "candidate-0" in str(folder):
            (Path(folder) / "look-target" / "front.png").unlink()
        return code

    monkeypatch.setattr(cover, "_child", child)
    for _ in range(2):
        assert main(_command(baseline, target, candidates)) == 2
        assert "did not write" not in capsys.readouterr().err
        report = _read(baseline / "cover-result" / "report.json")
        assert report["candidates"][0]["status"] == "error" and report["selected"] == "b"


def test_an_uncopyable_candidate_is_an_error_row_and_the_others_run(tmp_path, monkeypatch):
    baseline, target, candidates = _setup(tmp_path, ("a", "b"))
    (candidates[0] / "link").symlink_to(candidates[0] / "part.stl")
    monkeypatch.setattr(cover, "_child", _stub({"baseline": 0.5, "candidate-1": 0.9}))
    assert main(_command(baseline, target, candidates)) == 2
    report = _read(baseline / "cover-result" / "report.json")
    assert report["candidates"][0]["status"] == "error" and "symlink" in report["candidates"][0]["reason"]
    assert report["selected"] == "b"


def test_copies_drop_setuid_and_keep_private_folders(tmp_path):
    source = _project(tmp_path / "src")
    (source / "tool").write_bytes(b"x")
    (source / "tool").chmod(0o4755)
    (source / "private").mkdir()
    (source / "private" / "a.step").write_bytes(b"a")
    (source / "private").chmod(0o700)
    cover._copy_input(source, tmp_path / "copy")
    assert (tmp_path / "copy" / "tool").stat().st_mode & 0o7777 == 0o755
    assert (tmp_path / "copy" / "private").stat().st_mode & 0o777 == 0o700


def _mover(folder):
    _assembled(folder)
    (folder / "desk.stl").write_bytes(b"desk")


@pytest.mark.parametrize("change, words", [
    (lambda folder: _write(folder / "requirements.json", {"consequence": "cosmetic"}), "requirements.json"),
    (lambda folder: _write(folder / "print-engineer.json", {"join": "glue"}), "print-engineer.json"),
    (_edit("assembly.json", lambda a: [s.update(add=t["add"]) for s, t in zip(a["steps"], [dict(x) for x in a["steps"][::-1]])]), "order"),
    (_edit("assembly.json", lambda a: a["steps"][0].update(down="+z")), "order"),
    (_edit("assembly.json", lambda a: a["steps"][0]["add"].reverse()), "order"),
    (_edit("assembly.json", lambda a: (a["steps"][1].update(down="-z"), a["steps"].append({"add": ["new.stl"]}))), None),
    (_edit("assembly.json", lambda a: a["steps"].insert(1, {"add": ["new.stl"], "down": "-z"})), None),
])
def test_candidate_keeps_the_settings_and_step_order_that_judge_baseline_parts(tmp_path, change, words):
    problem = _source(tmp_path, change, _mover)
    assert (words in (problem or "")) if words else problem is None


@pytest.mark.parametrize("change, words", [
    (_new_trim(glued=()), None),
    (_edit("assembly.json", lambda a: a["motion"].update({"new.stl": {"axis": "x", "travel": 5}})), "motion of new.stl"),
    (_edit("assembly.json", lambda a: a.update(flex=[{"part": "desk.stl"}])), "flex of desk.stl"),
])
def test_new_parts_and_loose_stls_get_no_motion_or_flex_rows(tmp_path, change, words):
    problem = _source(tmp_path, change, _mover)
    assert (words in (problem or "")) if words else problem is None


def test_read_only_candidate_files_are_copied_writable(tmp_path):
    source = _project(tmp_path / "src")
    (source / "style.json").chmod(0o444)
    (source / "part.stl").chmod(0o600)
    cover._copy_input(source, tmp_path / "copy")
    assert (tmp_path / "copy" / "style.json").stat().st_mode & 0o200
    assert (tmp_path / "copy" / "part.stl").stat().st_mode & 0o777 == 0o600      # a private file stays private


def test_style_does_not_copy_an_old_cover_result(tmp_path):
    for name in ("cover-result/winner", ".cover-result-x"):
        (tmp_path / name).mkdir(parents=True)
        (tmp_path / name / "part.stl").write_bytes(b"old")
    (tmp_path / "part.stl").write_bytes(b"new")
    assert list(style._tree(str(tmp_path))) == ["part.stl"]


def test_winner_never_carries_the_candidates_own_interfaces(tmp_path, monkeypatch):
    baseline, target, candidates = _setup(tmp_path, interfaces=None, styled=("new.stl",), extra=("trim.stl",))
    _write(candidates[0] / "interfaces.json", {"part.stl": "bad"})
    stub = _stub({"baseline": 0.5, "candidate-0": 0.9})

    def child(stage, folder, *options):
        if stage == "style":
            assert _read(Path(folder) / "interfaces.json") == {}
        return stub(stage, folder, *options)

    monkeypatch.setattr(cover, "_child", child)
    assert main(_command(baseline, target, candidates)) == 0


def test_real_cover_cli(tmp_path):
    if os.environ.get("PE_COVER_REAL") != "1":
        pytest.skip("set PE_COVER_REAL=1 to run the real slicer and renderers")
    baseline, target, rejected, candidate, worse = (
        tmp_path / name for name in ("baseline", "target", "wrong-recipe", "rounded", "worse")
    )
    baseline.mkdir()
    target.mkdir()
    box = Box(36, 24, 20, align=(Align.CENTER, Align.CENTER, Align.MIN))
    rounded = fillet(box.edges().filter_by(lambda e: all(v.Z > 0 for v in e.vertices())), 4)
    _stl(box, str(baseline / "part.stl"))
    _write(baseline / "print.json", {"parts": {"part.stl": {"up": [0, 0, 1]}}})
    _write(baseline / "assembly.json", {"steps": [{"add": ["part.stl"]}], "fixed": ["part.stl"]})
    _write(baseline / "mates.json", [])
    _write(baseline / "interfaces.json", {"part.stl": {}})
    _write(baseline / "print-engineer.json", {"join": "glue", "around": []})
    shutil.copytree(baseline, candidate)
    (candidate / "style").mkdir()
    _stl(box, str(candidate / "style" / "box.stl"))
    _stl(rounded, str(candidate / "style" / "rounded.stl"))
    _stl(rounded, str(target / "target.stl"))
    _write(target / "target.json", {"mesh": "target.stl", "palette": {"white": [255, 255, 255]},
                                   "parts": {"part.stl": "white"}})
    recipe = {"skin_before": "style/box.stl", "skin": "style/rounded.stl", "bed_z": 0, "ops": []}
    _write(candidate / "style.json", {"parts": {"part.stl": recipe}})
    shutil.copytree(candidate, worse)
    _write(worse / "style.json", {"parts": {"part.stl": dict(recipe, skin="style/box.stl")}})
    shutil.copytree(candidate, rejected)
    recipe["skin_before"] = "style/rounded.stl"
    _write(rejected / "style.json", {"parts": {"part.stl": recipe}})

    result = subprocess.run([sys.executable, "-m", "print_engineer",
                             *_command(baseline, target, [rejected, candidate, worse])],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    output = baseline / "cover-result"
    report = _read(output / "report.json")
    failed, winner, non_improver = report["candidates"]
    assert (failed["stage"], failed["exit_code"], failed["total"]) == ("style", 1, None)
    assert winner["improvement"] >= 0.0001
    assert report["selected"] == "rounded"
    assert non_improver["improvement"] <= 0
    assert _read(output / "winner" / "printable.json")["status"] == "PASS"
    assert (output / "winner" / "check.json").is_file()
    print(f"Real CLI: baseline {report['baseline']['total']}, "
          f"rounded {winner['total']}, worse {non_improver['total']}, improvement {winner['improvement']}")


def test_real_cover_sealed_socket(tmp_path):
    """A candidate built from the wrong part is rejected; the one built from the real part wins."""
    if os.environ.get("PE_COVER_REAL") != "1":
        pytest.skip("set PE_COVER_REAL=1 to run the real slicer and renderers")
    from build123d import Cylinder, Pos
    align = (Align.CENTER, Align.CENTER, Align.MIN)
    socket = {"socket": {"void": [[9, 0, 3], [9, 0, 9]], "solid": [[5, 0, 6]], "margin_mm": 0.3}}

    def solid(radius=0, hole=True):
        box = Box(36, 24, 12, align=align)
        if radius:
            box = fillet(box.edges().filter_by(Axis.Z), radius)
        return box - Pos(9, 0, 6) * Cylinder(1.7, 14) if hole else box

    def project(path, part, skin=None):
        path.mkdir()
        _stl(part, str(path / "part.stl"))
        _write(path / "print.json", {"parts": {"part.stl": {"up": [0, 0, 1]}}})
        _write(path / "assembly.json", {"steps": [{"add": ["part.stl"]}], "fixed": ["part.stl"]})
        _write(path / "mates.json", [])
        _write(path / "print-engineer.json", {"join": "glue", "around": []})
        if skin is not None:
            (path / "style").mkdir()
            _stl(skin, str(path / "style" / "skin.stl"))
            _write(path / "style.json", {"parts": {"part.stl": {
                "skin_before": "part.stl", "skin": "style/skin.stl", "ops": []}}})

    baseline, target, wrong, right = (tmp_path / n for n in ("baseline", "target", "wrong", "right"))
    project(baseline, solid())
    _write(baseline / "interfaces.json", {"part.stl": socket})
    target.mkdir()
    _stl(solid(7, False), str(target / "target.stl"))
    _write(target / "target.json", {"mesh": "target.stl", "palette": {"w": [240, 240, 240]},
                                   "parts": {"part.stl": "w"}})
    project(wrong, solid(0, False), solid(7, False))
    project(right, solid(), solid(7))
    result = subprocess.run([sys.executable, "-m", "print_engineer", *_command(baseline, target, [wrong, right])],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    report = _read(baseline / "cover-result" / "report.json")
    assert report["selected"] == "right"
    assert (report["candidates"][0]["stage"], report["candidates"][0]["status"]) == ("source", "failed")


def test_result_is_never_more_open_than_a_private_candidate(tmp_path, monkeypatch):
    names = ("a",)
    baseline, target, candidates = _setup(tmp_path, names)
    baseline.chmod(0o755)
    candidates[0].chmod(0o700)
    monkeypatch.setattr(cover, "_child", _stub({"baseline": 100, "candidate-0": 200}))
    main(_command(baseline, target, candidates))
    assert (baseline / "cover-result").stat().st_mode & 0o777 == 0o700


def test_copy_into_another_group_drops_the_group_bits(tmp_path):
    if os.getuid() != 0:
        pytest.skip("needs root to set a group")
    source = tmp_path / "f"
    source.write_bytes(b"x")
    source.chmod(0o750)
    os.chown(source, -1, 1)
    target = tmp_path / "g"
    target.write_bytes(b"x")
    owned.copy_mode(source, target)
    assert target.stat().st_mode & 0o777 == 0o700


def test_a_failed_winner_copy_still_writes_the_report(tmp_path, monkeypatch):
    real = shutil.copytree
    def copytree(src, dst, *args, **kwargs):
        if Path(dst).name == "winner":
            Path(dst).mkdir()
            (Path(dst) / "part.stl").write_bytes(b"half")
            raise OSError("disk full")
        return real(src, dst, *args, **kwargs)
    monkeypatch.setattr(cover.shutil, "copytree", copytree)
    code, report, baseline = _run(monkeypatch, tmp_path, {"baseline": 100, "candidate-0": 200}, names=("a",))
    assert code == 2 and report["selected"] is None and report["candidates"][0]["status"] == "scored"
    assert not (baseline / "cover-result" / "winner").exists()


def test_input_check_reads_no_geometry(tmp_path):
    """A stock part whose shape fails is the check's failure (exit 1), not a malformed file (exit 2)."""
    folder = _project(tmp_path / "p")
    _assembled(folder)       # pin.stl holds no real mesh: only the check stage may judge it
    cover._readable(folder, cover._load(folder, False))


def test_a_step_that_is_not_a_list_is_an_error_row(tmp_path, monkeypatch):
    """The guard cannot read it, so it is an input error (exit 2) with the reason, never a misleading "missing part"."""
    baseline, target, candidates = _setup(tmp_path, ("a",))
    _write(candidates[0] / "assembly.json", {"steps": [{"add": "part.stl"}]})
    monkeypatch.setattr(cover, "_child", _stub({"baseline": 100, "candidate-0": 200}))
    code = main(_command(baseline, target, candidates))
    row = _read(baseline / "cover-result" / "report.json")["candidates"][0]
    assert (code, row["status"], row["reason"]) == (2, "error", 'assembly.json: a step is {"add": [...]}')


@pytest.mark.parametrize("assembly", [
    {"steps": [{"add": []}]}, {"steps": []}, {"steps": {}}, {"steps": ""}, {}, None, {"stepz": []},
    {"steps": [{"add": ["part.stl"]}, {"add": ["trim.stl"]}]}, {"steps": [{"add": ["part.stl"], "down": "-z"}]},
])
def test_an_assembly_hold_would_refuse_is_an_input_error(tmp_path, assembly):
    """Same shape rules as hold, read before any geometry: never a "failed" design or an empty assembly."""
    folder = _project(tmp_path / "p")
    _write(folder / "assembly.json", assembly)
    with pytest.raises(ValueError, match="assembly.json"):
        cover._assembly(folder)
