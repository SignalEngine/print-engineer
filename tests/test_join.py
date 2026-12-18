"""Join style: one saved answer per eng folder; insert and screw are accepted and reported as not checked."""
import json
import re
from pathlib import Path

import pytest
import trimesh

from print_engineer import check, cli

ROOT = Path(__file__).resolve().parents[1]
NOT_CHECKED = "NOTE insert/screw joins with no screw mate: not checked (use parts.screw_boss or nut_trap)"
NOT_SAVED = "NOTE no join style saved: the skill asks once"


def folder(tmp_path, style=None, mate_join=None):
    """Two glued blocks 0.15 mm apart: a passing assembly, so only the join style differs between runs."""
    box = trimesh.creation.box((10, 10, 10))
    box.export(tmp_path / "a.stl")
    box.apply_translation((10.15, 0, 0))
    box.export(tmp_path / "b.stl")
    mate = {"a": "a.stl", "b": "b.stl", "kind": "glue", "material": "PLA"}
    if mate_join:
        mate.update(join=mate_join, why="a door that must open")
    (tmp_path / "mates.json").write_text(json.dumps([mate]))
    (tmp_path / "assembly.json").write_text(json.dumps(
        {"steps": [{"add": ["a.stl", "b.stl"]}], "fixed": ["a.stl"], "glued": [["a.stl", "b.stl"]]}))
    if style is not None:
        (tmp_path / "print-engineer.json").write_text(json.dumps({"join": style}))
    return str(tmp_path)


def run(path, capsys):
    code = cli.main(["check", path])
    out = capsys.readouterr()
    return code, out.out.splitlines(), out.err


@pytest.fixture(autouse=True)
def no_viewer(monkeypatch):
    monkeypatch.setenv("ENG_VIEW", "0")


@pytest.mark.parametrize("style", ["clip", "glue"])
def test_a_proven_style_prints_no_note(tmp_path, capsys, style):
    code, out, _ = run(folder(tmp_path, style), capsys)
    assert code == 0 and not [line for line in out if line.startswith("NOTE") and not line.startswith("NOTE fits:")], out


def test_no_saved_style_prints_the_note_and_does_not_fail(tmp_path, capsys):
    code, out, _ = run(folder(tmp_path), capsys)
    assert code == 0 and NOT_SAVED in out and NOT_CHECKED not in out, out


@pytest.mark.parametrize("style,mate_join", [("insert", None), ("screw", None), ("glue", "insert"), ("clip", "screw")])
def test_insert_and_screw_are_reported_as_not_checked(tmp_path, capsys, style, mate_join):
    path = folder(tmp_path, style, mate_join)
    code, out, _ = run(path, capsys)
    assert code == 0 and out.count(NOT_CHECKED) == 1, out
    assert check.run(path)["status"] == "PASS"


@pytest.mark.parametrize("style,mate_join,name", [("velcro", None, "print-engineer.json"), ("glue", "velcro", "mates.json")])
def test_an_unknown_style_is_an_input_error(tmp_path, capsys, style, mate_join, name):
    code, _, err = run(folder(tmp_path, style, mate_join), capsys)
    assert code == 2 and err.startswith(f'{name}: "join" must be one of'), err


def test_skill_step_0_asks_and_names_the_file():
    text = (ROOT / "skills" / "print-engineer" / "SKILL.md").read_text(encoding="utf-8")
    step = re.search(r"^## Step 0.*?(?=^## )", text, re.M | re.S).group()
    for needed in ("AskUserQuestion", "clips, melt-in threaded inserts, glue or screws?", "print-engineer.json"):
        assert needed in step, needed
