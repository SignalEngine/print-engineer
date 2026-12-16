"""A design of one printed part has no joints: check passes with a NOTE, and only when it is one solid body with no other part."""
import json
import os
import zipfile

import pytest
import trimesh

from print_engineer import check, hold, probe, sweep
from print_engineer.design import Assembly


def design(folder):
    trimesh.creation.box((40, 20, 10)).export(folder / "tray.stl")
    a = Assembly(fixed=["tray.stl"])
    a.part("tray.stl", up=[0, 0, 1])
    a.step(["tray.stl"])
    a.write(folder)
    (folder / "print-engineer.json").write_text('{"join": "glue"}')


def test_one_part_passes_with_a_note(tmp_path, capsys):
    design(tmp_path)
    assert check.main(str(tmp_path)) == 0
    assert "NOTE one part, no joints: there is no fit to check" in capsys.readouterr().out


def _edit(folder, name, change):
    data = json.loads((folder / name).read_text())
    change(data)
    (folder / name).write_text(json.dumps(data))


def second_mesh(folder):
    trimesh.creation.box((5, 5, 5)).export(folder / "lid.stl")


def second_mesh_upper_case(folder):
    trimesh.creation.box((5, 5, 5)).export(folder / "lid.STL", file_type="stl")


def second_mesh_obj(folder):
    trimesh.creation.box((5, 5, 5)).export(folder / "lid.obj")


def second_mesh_3mf(folder):
    trimesh.creation.box((5, 5, 5)).export(folder / "lid.3mf")


def second_mesh_hidden(folder):
    trimesh.creation.box((5, 5, 5)).export(folder / "._lid.stl")


def second_mesh_in_a_saved_project(folder):
    second_mesh_3mf(folder)
    with zipfile.ZipFile(folder / "lid.3mf", "a") as z:
        z.writestr("Metadata/project_settings.config", "{}")


def _rename(folder, name):
    _edit(folder, "assembly.json", lambda d: d.update(fixed=[name], steps=[{"add": [name]}]))
    _edit(folder, "print.json", lambda d: d.update(parts={name: {"up": [0, 0, 1]}}))


def part_outside_the_folder(folder):
    (folder / "tray.stl").rename(folder.parent / "shared.stl")
    _rename(folder, "../shared.stl")


def part_by_absolute_path(folder):
    (folder / "tray.stl").rename(folder.parent / "shared.stl")
    _rename(folder, str(folder.parent / "shared.stl"))


def second_item(folder):
    _edit(folder, "assembly.json", lambda d: d["steps"][0]["add"].append(
        {"part": "bought:sg90", "pos": [0, 0, 50], "rot": [0, 0, 0]}))


def second_printed(folder):
    _edit(folder, "print.json", lambda d: d["parts"].update({"lid.stl": {"up": [0, 0, 1]}}))


def printed_as_a_list(folder):
    (folder / "print.json").write_text('{"parts": ["tray.stl"]}')


def two_bodies_in_one_file(folder):
    a, b = trimesh.creation.box((20, 20, 8)), trimesh.creation.box((20, 20, 8))
    b.apply_translation((20.02, 0, 0))
    trimesh.util.concatenate([a, b]).export(folder / "tray.stl")


def no_print_file(folder):
    (folder / "print.json").unlink()


@pytest.mark.parametrize("spoil", [second_mesh, second_mesh_upper_case, second_mesh_obj, second_mesh_3mf,
                                   second_mesh_hidden, second_mesh_in_a_saved_project,
                                   part_outside_the_folder, part_by_absolute_path, second_item, second_printed, no_print_file,
                                   printed_as_a_list, two_bodies_in_one_file])
def test_empty_mates_still_fail_when_anything_else_is_there(tmp_path, capsys, spoil):
    design(tmp_path)
    spoil(tmp_path)
    assert check.main(str(tmp_path)) == 1
    assert "no mates declared" in capsys.readouterr().out


def hollow(folder):
    shell, void = trimesh.creation.box((40, 20, 10)), trimesh.creation.box((30, 10, 5))
    void.invert()
    trimesh.util.concatenate([shell, void]).export(folder / "tray.stl")


def not_files(folder):
    (folder / "._tray.stl").write_bytes(b"\x00\x05\x16\x07 macOS metadata")
    (folder / "archive.obj").mkdir()
    (folder / "archive.stl").mkdir()
    os.mkfifo(folder / "incoming.3mf")      # opening it would hang


def dotted_name(folder):
    _rename(folder, "./tray.stl")


@pytest.mark.parametrize("still_one", [hollow, not_files, dotted_name])
def test_still_one_part(tmp_path, still_one):
    design(tmp_path)
    still_one(tmp_path)
    assert check.main(str(tmp_path)) == 0


def sliding(folder, wall=None, slider="slider.stl"):
    """A slider that moves from x=40 to x=60; a wall at x=55 that no file declares is in its way."""
    folder.mkdir(exist_ok=True)
    for name, x, size in (("base.stl", 0, 10), (slider, 40, 5), (wall, 55, 5)):
        if name:
            box = trimesh.creation.box((size, size, size))
            box.apply_translation((x, 0, 0))
            box.export(folder / name, file_type="stl")
    (folder / "assembly.json").write_text(json.dumps({
        "fixed": ["base.stl"], "motion": {"./" + slider: {"axis": "x", "travel": 20}},
        "steps": [{"add": ["base.stl", "./" + slider]}]}))
    return [r["status"] for r in sweep.run(str(folder))]


@pytest.mark.parametrize("where, wall", [("d", "wall.stl"), ("d", "wall.STL"), ("d", "._wall.stl"), ("a[1]", "wall.stl")])
def test_an_undeclared_wall_jams_whatever_its_name(tmp_path, where, wall):
    assert "FAIL" in sliding(tmp_path / where, wall)
    assert wall in probe.probe(str(tmp_path / where))["meshes"]


@pytest.mark.parametrize("slider", ["slider.stl", ".slider.stl"])
def test_a_part_is_not_swept_against_itself(tmp_path, slider):
    assert "FAIL" not in sliding(tmp_path / "d", slider=slider)
    assert hold.models(tmp_path / "d", besides=["base.stl", "./" + slider]) == []
