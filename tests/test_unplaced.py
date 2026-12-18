"""Review P1: check FAILs a part that mates.json or print.json declares but no assembly.json step adds."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def _check(folder):
    r = subprocess.run([sys.executable, "-B", "-m", "print_engineer", "check", str(folder)], capture_output=True,
                       text=True, env=dict(os.environ, ENG_VIEW="0"))
    return r.returncode, r.stdout


def test_a_part_left_out_of_the_assembly_fails(tmp_path):
    folder = shutil.copytree(EXAMPLES / "openscad-box" / "after", tmp_path / "after")
    (folder / "assembly.json").write_text(json.dumps({"steps": [{"add": ["box.stl"]}], "fixed": ["box.stl"]}))
    code, out = _check(folder)
    assert code == 1, out
    assert "FAIL assembly lid.stl is in mates.json and print.json but in no assembly.json step" in out.split("\n"), out
    assert out.rstrip().split("\n")[-1].startswith("FAIL:"), out


def test_the_shipped_assembly_has_no_such_line(tmp_path):
    folder = shutil.copytree(EXAMPLES / "openscad-box" / "after", tmp_path / "after")
    code, out = _check(folder)
    assert code == 0 and "FAIL assembly" not in out, out


def test_a_bought_part_added_as_a_placed_entry_counts(tmp_path):
    from print_engineer import check
    (tmp_path / "mates.json").write_text(json.dumps([{"a": "shell.stl", "b": "bought:servo", "kind": "glue", "material": "PLA"}]))
    (tmp_path / "assembly.json").write_text(json.dumps({"steps": [{"add": ["shell.stl"], "down": "-z"},
                                                        {"add": [{"part": "bought:servo", "pos": [0, 0, 0], "rot": [0, 0, 0]}]}]}))
    assert check.unplaced(tmp_path) == []
    (tmp_path / "assembly.json").write_text(json.dumps({"steps": [{"add": ["shell.stl"]}]}))
    assert check.unplaced(tmp_path) == ["bought:servo is in mates.json but in no assembly.json step"]


import pytest  # noqa: E402


@pytest.mark.parametrize("name, text", [
    ("assembly.json", '{"steps": [{"add": ["shell.stl"]}, {"add": [["lid.stl"]]}]}'),
    ("assembly.json", '{"steps": [{"add": ["shell.stl"]}, {"add": [{"part": [1]}]}]}'),
    ("assembly.json", '{"steps": 1}'),
    ("assembly.json", '{"steps": [{"add": 1}]}'),
    ("assembly.json", '{"steps": [1]}'),
    ("print.json", "{oops"),
    ("print.json", '{"parts": 5}'),
])
def test_malformed_input_is_left_to_the_other_rows(tmp_path, name, text):
    """Before this check, these inputs gave FAIL rows with their reason (or PASS for "parts": 5); never a traceback."""
    from print_engineer import check
    (tmp_path / "mates.json").write_text(json.dumps([{"a": "shell.stl", "b": "lid.stl", "kind": "slide", "material": "PLA"}]))
    (tmp_path / "assembly.json").write_text('{"steps": [{"add": ["shell.stl", "lid.stl"]}]}')
    (tmp_path / name).write_text(text)
    assert check.unplaced(tmp_path) == []


@pytest.mark.parametrize("steps", [1, [{"add": 1}]])
def test_malformed_steps_give_the_normal_fail_row(tmp_path, steps):
    """Review F4: the openscad-box example with a bad "steps" exits 1 with FAIL rows and writes check.json."""
    folder = shutil.copytree(EXAMPLES / "openscad-box" / "after", tmp_path / "after")
    (folder / "assembly.json").write_text(json.dumps({"steps": steps}))
    code, out = _check(folder)
    assert code == 1 and "Traceback" not in out, out
    assert any(line.startswith("FAIL hold ") for line in out.split("\n")), out
    assert out.rstrip().split("\n")[-1].startswith("FAIL:"), out
    assert (folder / "check.json").exists()
