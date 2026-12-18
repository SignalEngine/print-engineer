"""Fix round 2 F3: a part name with "+" could collide with the key of a joined job ("a.stl+b.stl"), so every declared
name with "+" is refused where the files are read."""
import json
import os
import subprocess
import sys

import pytest
import trimesh

from print_engineer import hold, jobs

MESSAGE = ('part name a.stl+b.stl in {file} has "+": "+" joins the names of parts that print as one job; '
           'rename the part')


def _folder(tmp_path, glued=False):
    for name, x in (("a.stl", 0), ("b.stl", 10), ("a.stl+b.stl", 40)):
        trimesh.creation.box((10, 10, 10)).apply_translation((x, 0, 5)).export(tmp_path / name)
    (tmp_path / "print.json").write_text(json.dumps({"parts": {
        "a.stl": {"up": [0, 0, 1]}, "b.stl": {"up": [0, 0, 1]}, "a.stl+b.stl": {"up": [1, 0, 0]}}}))
    (tmp_path / "mates.json").write_text(json.dumps(
        [{"a": "a.stl", "b": "b.stl", "kind": "glue" if glued else "print-in-place", "material": "PLA"}]))
    (tmp_path / "assembly.json").write_text(json.dumps({"steps": [{"add": ["a.stl", "b.stl", "a.stl+b.stl"]}],
                                                        "fixed": ["a.stl"], **({"glued": [["a.stl", "b.stl"]]} if glued else {})}))
    return tmp_path


def test_the_reviewers_case_is_refused_by_jobs_read(tmp_path):
    with pytest.raises(ValueError, match="^" + MESSAGE.format(file="print.json").replace("+", r"\+").replace(".", r"\.") + "$"):
        jobs.read(str(_folder(tmp_path)))


@pytest.mark.parametrize("file", ["mates.json", "assembly.json"])
def test_a_plus_name_in_mates_or_assembly_alone_is_refused(tmp_path, file):
    folder = _folder(tmp_path)
    (folder / "print.json").write_text(json.dumps({"parts": {"a.stl": {"up": [0, 0, 1]}, "b.stl": {"up": [0, 0, 1]}}}))
    if file == "mates.json":
        (folder / "assembly.json").write_text(json.dumps({"steps": [{"add": ["a.stl", "b.stl"]}], "fixed": ["a.stl"]}))
        (folder / "mates.json").write_text(json.dumps([{"a": "a.stl", "b": "a.stl+b.stl", "kind": "glue", "material": "PLA"}]))
    assert jobs.name_problem(str(folder)) == MESSAGE.format(file=file)


def test_the_hold_bodies_path_is_refused(tmp_path):
    """hold.py keys glued bodies by "+".join(members): a separate a.stl+b.stl would replace the glued body."""
    with pytest.raises(ValueError, match="rename the part$"):
        hold._read(str(_folder(tmp_path, glued=True)))


def test_check_names_it_in_one_line_and_exits_2(tmp_path):
    folder = _folder(tmp_path, glued=True)
    r = subprocess.run([sys.executable, "-B", "-m", "print_engineer", "check", str(folder)], capture_output=True,
                       text=True, env=dict(os.environ, ENG_VIEW="0"))
    assert (r.returncode, r.stderr.strip()) == (2, MESSAGE.format(file="print.json")), r.stdout + r.stderr


def test_names_without_plus_are_no_problem(tmp_path):
    folder = _folder(tmp_path)
    (folder / "print.json").write_text(json.dumps({"parts": {"a.stl": {"up": [0, 0, 1]}, "b.stl": {"up": [0, 0, 1]}}}))
    (folder / "assembly.json").write_text(json.dumps({"steps": [{"add": ["a.stl", "b.stl"]}], "fixed": ["a.stl"]}))
    assert jobs.name_problem(str(folder)) is None
    assert [j["name"] for j in jobs.read(str(folder))] == ["a.stl+b.stl"]
