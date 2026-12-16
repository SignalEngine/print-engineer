import builtins
import json
import os

import trimesh

from print_engineer import check, hold, probe

MARK = b"\x00\x05\x16\x07"


def mesh(path, mark=False):
    trimesh.creation.box((1, 1, 1)).export(path)
    if mark:
        data = bytearray(open(path, "rb").read())
        data[:4] = MARK         # a binary STL header may hold anything
        open(path, "wb").write(bytes(data))


def test_a_mark_skips_a_metadata_file_but_not_a_mesh(tmp_path):
    (tmp_path / "._a.stl").write_bytes(MARK + b"\x00" * 200)
    mesh(tmp_path / "._real.stl", mark=True)
    (tmp_path / "._short.stl").write_bytes(MARK)
    assert hold.models(str(tmp_path)) == ["._real.stl"]


def test_a_part_is_found_by_file_not_by_spelling(tmp_path):
    mesh(tmp_path / "a.stl")
    mesh(tmp_path / "b.stl")
    os.symlink(tmp_path / "a.stl", tmp_path / "link.stl")
    assert hold.models(str(tmp_path), besides=["./a.stl"]) == ["b.stl"]
    assert hold.models(str(tmp_path), besides=["a.stl", "missing.stl"]) == ["b.stl"]


def test_an_unreadable_file_counts_as_a_model_file(tmp_path, monkeypatch):
    mesh(tmp_path / "._x.stl", mark=True)
    real = builtins.open

    def refuse(path, *a, **k):
        if str(path).endswith("._x.stl"):
            raise PermissionError(13, "denied")
        return real(path, *a, **k)

    monkeypatch.setattr(builtins, "open", refuse)
    assert hold.models(str(tmp_path)) == ["._x.stl"]
    assert probe.probe(str(tmp_path))["meshes"]["._x.stl"]["error"]


def test_the_one_part_rule_compares_files_not_path_text(tmp_path):
    """sub is a link to another folder, so sub/../a.stl is that folder's neighbour, not a.stl here."""
    folder, other = tmp_path / "design", tmp_path / "other"
    (other / "deep").mkdir(parents=True)
    folder.mkdir()
    mesh(folder / "a.stl")
    mesh(other / "a.stl")
    os.symlink(other / "deep", folder / "sub")
    for part, status in (("./a.stl", "PASS"), ("sub/../a.stl", "FAIL")):
        (folder / "mates.json").write_text("[]")
        (folder / "assembly.json").write_text(json.dumps({"steps": [{"add": [part]}], "fixed": [part]}))
        (folder / "print.json").write_text(json.dumps({"parts": {part: {"up": [0, 0, 1]}}}))
        assert check.run(str(folder))["status"] == status, part
