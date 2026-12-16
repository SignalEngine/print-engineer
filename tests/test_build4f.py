"""Build 4f: a loose mate says when its opening is out of round; a design folder carries its bought parts."""
import json

import pytest
import trimesh

from print_engineer import bought, slop
from print_engineer.cli import main
from print_engineer.parts import cradle

PART = {"size": [10.0, 11.0, 12.0], "source": "datasheet", "ref": "https://example.test/servo.pdf"}


@pytest.fixture(autouse=True)
def _empty_user_registry(tmp_path, monkeypatch):
    monkeypatch.setenv("ENG_VIEW", "0")
    user = tmp_path / "user-bought.json"
    user.write_text('{"parts": {}, "caliper": {}}')
    monkeypatch.setenv("PRINT_ENGINEER_BOUGHT", str(user))
    return user


def box(x0, x1, y0, y1, z0, z1):
    m = trimesh.creation.box((x1 - x0, y1 - y0, z1 - z0))
    m.apply_translation(((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2))
    return m


def pin_and_hole(roof):
    """A 2 x 2 x 20 pin along x in a 2.6 x 2.6 hole (0.3 per side), the hole `roof` taller upward only."""
    pin = box(-10, 10, -1, 1, -1, 1)
    plate = trimesh.boolean.difference([box(-3, 3, -5, 5, -5, 5), box(-4, 4, -1.3, 1.3, -1.3, 1.3 + roof)])
    return pin, plate


# ---- Item 1 ----------------------------------------------------------------------------------------------------------

def test_a_round_hole_has_no_uneven_play_and_a_roofed_one_names_it():
    round_hole = slop.check_mate(*(slop.manifold(m) for m in pin_and_hole(0)), "rotate", "PLA")
    roofed = slop.check_mate(*(slop.manifold(m) for m in pin_and_hole(0.14)), "rotate", "PLA")
    assert round_hole["status"] == "PASS" and "uneven_play" not in round_hole, round_hole
    assert (roofed["status"], roofed["loose"], roofed["play"]) == ("FAIL", 0.47, [0.3, 0.37]), roofed
    assert roofed["uneven_play"] == {"axis": "z", "play": 0.37, "other_axis": "y", "other": 0.3}


def test_check_prints_and_saves_the_uneven_play_opening(tmp_path, capsys):
    pin, plate = pin_and_hole(0.14)
    pin.export(tmp_path / "pin.stl")
    plate.export(tmp_path / "plate.stl")
    (tmp_path / "mates.json").write_text(json.dumps([{"a": "pin.stl", "b": "plate.stl", "kind": "rotate", "material": "PLA"}]))
    (tmp_path / "assembly.json").write_text(json.dumps(
        {"steps": [{"add": ["plate.stl"], "down": "-z"}, {"add": ["pin.stl"]}], "fixed": ["plate.stl"]}))
    code = main(["check", str(tmp_path)])
    out = capsys.readouterr().out
    line = next(l for l in out.splitlines() if l.startswith("FAIL pin.stl~plate.stl"))
    assert code == 1 and line.endswith(" loosest along z - it moves more along z (0.37) than along y (0.3): "
                                       "if a pin turns in this hole, a teardrop or flat roof adds play there; keep the hole round"), line
    saved = json.loads((tmp_path / "check.json").read_text())["checks"][0]
    assert saved["uneven_play"] == {"axis": "z", "play": 0.37, "other_axis": "y", "other": 0.3}


# ---- Item 2 ----------------------------------------------------------------------------------------------------------

def servo_design(folder):
    """A shell with a glued servo, as test_bought_add.test_good_add_is_used_by_check."""
    folder.mkdir()
    outer = trimesh.creation.box((14, 15, 16))
    cavity = trimesh.creation.box((10.4, 11.4, 20)).apply_translation((0, 0, 3.8))
    trimesh.boolean.difference([outer, cavity]).export(folder / "shell.stl")
    (folder / "mates.json").write_text(json.dumps([{"a": "shell.stl", "b": "bought:new-servo", "kind": "glue", "material": "PLA"}]))
    (folder / "assembly.json").write_text(json.dumps({"steps": [{"add": ["shell.stl"], "down": "-z"}, {"add": [
        {"part": "bought:new-servo", "pos": [0, 0, 0], "rot": [0, 0, 0]}]}], "fixed": ["shell.stl"],
        "glued": [["shell.stl", "bought:new-servo"]]}))
    return folder


def folder_file(folder, parts):
    (folder / "bought-parts.json").write_text(json.dumps({"parts": parts, "caliper": {}}))


def test_check_finds_a_part_kept_in_the_design_folder(tmp_path, capsys):
    folder = servo_design(tmp_path / "eng")
    folder_file(folder, {"new-servo": PART})
    assert main(["check", str(folder)]) == 0, capsys.readouterr()
    (folder / "bought-parts.json").unlink()
    code = main(["check", str(folder)])
    assert code == 1 and "unknown bought part 'new-servo'" in capsys.readouterr().out


def test_a_part_in_both_files_with_different_sizes_is_an_error(tmp_path, capsys, _empty_user_registry):
    folder = servo_design(tmp_path / "eng")
    folder_file(folder, {"new-servo": PART})
    _empty_user_registry.write_text(json.dumps({"parts": {"new-servo": PART}, "caliper": {}}))
    assert bought.load(str(folder))["parts"]["new-servo"] == PART      # the same entry twice is fine
    _empty_user_registry.write_text(json.dumps({"parts": {"new-servo": dict(PART, size=[10, 11, 13])}, "caliper": {}}))
    with pytest.raises(bought.RegistryError) as e:
        bought.load(str(folder))
    assert str(folder / "bought-parts.json") in str(e.value) and str(_empty_user_registry) in str(e.value)
    assert main(["check", str(folder)]) == 2
    assert capsys.readouterr().err.startswith(f"{folder / 'bought-parts.json'}: new-servo: differs")


def test_a_broken_folder_file_is_an_input_error(tmp_path, capsys):
    folder = servo_design(tmp_path / "eng")
    (folder / "bought-parts.json").write_text("{")
    assert main(["check", str(folder)]) == 2
    assert capsys.readouterr().err.startswith(f"{folder / 'bought-parts.json'}:")


def test_bought_add_folder_writes_there_and_not_to_the_user_registry(tmp_path, capsys, _empty_user_registry):
    folder = tmp_path / "eng"
    folder.mkdir()
    before = _empty_user_registry.read_bytes()
    assert main(["bought", "add", "new-servo", "--size", "10", "11", "12", "--source", "datasheet",
                 "--ref", PART["ref"], "--folder", str(folder)]) == 0
    assert json.loads((folder / "bought-parts.json").read_text())["parts"]["new-servo"] == PART
    assert _empty_user_registry.read_bytes() == before
    assert main(["bought", "add", "x", "--size", "1", "1", "1", "--source", "caliper", "--ref", "measured",
                 "--folder", str(tmp_path / "nope")]) == 2
    assert capsys.readouterr().err == f"no such folder: {tmp_path / 'nope'}\n"


def test_cradle_with_a_folder_finds_the_part(tmp_path):
    folder_file(tmp_path, {"new-servo": PART})
    with pytest.raises(ValueError, match="unknown bought part"):
        cradle.build({"part": "new-servo", "over": "cover.stl"})
    joint = cradle.build({"part": "new-servo", "over": "cover.stl", "folder": str(tmp_path)})
    assert joint["assembly"][1]["add"][0]["pos"][2] == 1.2 + 6


def test_probe_and_the_around_note_read_the_folder_file(tmp_path):
    from print_engineer import around, probe
    folder = servo_design(tmp_path / "eng")
    folder_file(folder, {"new-servo": PART})
    assert probe.probe(str(folder))["bought"]["new-servo"]["size"] == PART["size"]
    assert "bought:new-servo: nothing checks that its plugs and openings can be reached" in around.notes(str(folder))


def test_check_run_names_a_broken_folder_file_in_a_hold_row(tmp_path):
    from print_engineer import check
    folder = servo_design(tmp_path / "eng")
    (folder / "bought-parts.json").write_text("{")
    row = next(r for r in check.run(str(folder))["hold"] if r["part"] == "bought-parts.json")
    assert row["status"] == "FAIL" and str(folder / "bought-parts.json") in row["why"], row


def test_bought_add_folder_refuses_a_broken_file_and_a_shipped_name(tmp_path, capsys):
    folder = tmp_path / "eng"
    folder.mkdir()
    (folder / "bought-parts.json").write_text("{")
    assert main(["bought", "add", "x", "--size", "1", "1", "1", "--source", "caliper", "--ref", "measured",
                 "--folder", str(folder)]) == 2
    assert capsys.readouterr().err.startswith(f"{folder / 'bought-parts.json'}:")
    folder_file(folder, {"sg90": PART})
    with pytest.raises(bought.RegistryError, match="sg90: already a shipped part"):
        bought.load(str(folder))


def test_bought_add_folder_refuses_a_name_the_user_registry_sizes_differently(tmp_path, capsys, _empty_user_registry):
    folder = tmp_path / "eng"
    folder.mkdir()
    add = ["bought", "add", "new-servo", "--size", "10", "11", "12", "--source", "datasheet", "--ref", PART["ref"],
           "--folder", str(folder)]
    _empty_user_registry.write_text(json.dumps({"parts": {"new-servo": dict(PART, size=[10.0, 11.0, 13.0])}, "caliper": {}}))
    assert main(add) == 2
    assert "new-servo: differs from the entry in" in capsys.readouterr().err
    assert not (folder / "bought-parts.json").exists()     # refused before writing, so the folder still loads
    _empty_user_registry.write_text(json.dumps({"parts": {"new-servo": PART}, "caliper": {}}))
    assert main(add) == 0 and bought.load(str(folder))["parts"]["new-servo"] == PART   # the same entry twice is fine


@pytest.mark.parametrize("user_text", ['{}', '{"parts": [], "caliper": {}}'])
def test_bought_add_folder_refuses_a_broken_user_registry(tmp_path, capsys, _empty_user_registry, user_text):
    folder = tmp_path / "eng"
    folder.mkdir()
    _empty_user_registry.write_text(user_text)
    assert main(["bought", "add", "motor", "--size", "10", "11", "12", "--source", "caliper", "--ref", "measured",
                 "--folder", str(folder)]) == 2
    assert capsys.readouterr().err.startswith(f"{_empty_user_registry}:")
    assert not (folder / "bought-parts.json").exists()


def test_a_caliper_note_in_one_file_and_a_size_in_the_other_is_a_clash(tmp_path, _empty_user_registry):
    folder = servo_design(tmp_path / "eng")
    (folder / "bought-parts.json").write_text(json.dumps({"parts": {}, "caliper": {"new-servo": {"measure": "case", "why": "older note"}}}))
    _empty_user_registry.write_text(json.dumps({"parts": {"new-servo": PART}, "caliper": {}}))
    with pytest.raises(bought.RegistryError, match="new-servo: differs from the entry in"):
        bought.load(str(folder))
    (folder / "bought-parts.json").write_text(json.dumps({"parts": {"new-servo": PART}, "caliper": {}}))
    _empty_user_registry.write_text(json.dumps({"parts": {}, "caliper": {"new-servo": {"measure": "case", "why": "older note"}}}))
    with pytest.raises(bought.RegistryError, match="new-servo: differs from the entry in"):
        bought.load(str(folder))


def test_a_linked_folder_file_is_refused_on_load_and_add(tmp_path, capsys):
    folder = servo_design(tmp_path / "eng")
    shared = tmp_path / "shared.json"
    shared.write_text(json.dumps({"parts": {"new-servo": PART, "other": PART}, "caliper": {}}))
    (folder / "bought-parts.json").symlink_to(shared)
    assert main(["check", str(folder)]) == 2
    assert "must be a regular file in the design folder, not a link" in capsys.readouterr().err
    assert main(["bought", "add", "x", "--size", "1", "1", "1", "--source", "caliper", "--ref", "measured",
                 "--folder", str(folder)]) == 2
    assert (folder / "bought-parts.json").is_symlink() and "x" not in json.loads(shared.read_text())["parts"]


def test_a_folder_add_where_the_user_registry_is_the_folder_file_does_not_hang(tmp_path, monkeypatch):
    import threading
    folder = tmp_path / "eng"
    folder.mkdir()
    folder_file(folder, {})
    monkeypatch.setenv("PRINT_ENGINEER_BOUGHT", str(folder / "bought-parts.json"))
    result = []
    t = threading.Thread(target=lambda: result.append(main(
        ["bought", "add", "foot", "--size", "1", "2", "3", "--source", "caliper", "--ref", "measured", "--folder", str(folder)])),
        daemon=True)
    t.start()
    t.join(10)
    assert result == [0] and "foot" in json.loads((folder / "bought-parts.json").read_text())["parts"]
