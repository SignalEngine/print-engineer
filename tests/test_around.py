import json

import pytest

from print_engineer import around, finish
from print_engineer.cli import main


def folder(tmp_path, style, placed=()):
    (tmp_path / "print-engineer.json").write_text(json.dumps(style))
    add = [{"part": p, "pos": [0, 0, 0], "rot": [0, 0, 0]} for p in placed] or ["a.stl"]
    (tmp_path / "assembly.json").write_text(json.dumps({"steps": [{"add": add}]}))
    return str(tmp_path)


@pytest.mark.parametrize("style", [{"join": "glue"}, {"around": "none"}, {"around": [{"what": "desk"}]},
                                   {"around": [{"what": "desk", "size_from": "web: 25 mm"}]},
                                   {"around": [{"what": "desk", "size_from": "user:  "}]}, {"around": [5]},
                                   {"around": [{"what": "desk", "size_from": "user: 25 mm", "extra": 1}]}])
def test_finish_needs_a_valid_around(tmp_path, style, capsys):
    assert finish.run(folder(tmp_path, style)) == 2
    err = capsys.readouterr().err
    assert err.startswith("finish stopped (exit 2): ") and err.count("\n") == 1 and "around" in err


def test_around_must_match_what_is_placed(tmp_path):
    assert around.error(folder(tmp_path, {"around": []})) is None
    assert "missing from around" in around.error(folder(tmp_path, {"around": []}, ["bought:sg90"]))
    assert "does not place" in around.error(folder(tmp_path, {"around": ["bought:sg90"]}))
    assert around.error(folder(tmp_path, {"around": ["bought:sg90", {"what": "desk edge", "size_from": "user: 25 mm"}]},
                               ["bought:sg90"])) is None


def test_a_sized_object_is_a_note_and_check_alone_needs_no_around(tmp_path):
    f = folder(tmp_path, {"around": [{"what": "desk edge", "size_from": "user: 25 mm"}]})
    assert around.notes(f) == ["not checked: fit to desk edge (user: 25 mm)"]
    assert around.error(folder(tmp_path, {"join": "glue"})) is not None      # finish stops, check does not read it
