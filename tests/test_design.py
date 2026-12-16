"""Assembly writer parity with the hand-authored example folders."""

import json
import os
import re
import shutil
import subprocess
import sys

import pytest

from print_engineer import orca
from print_engineer.design import Assembly

ROOT = os.path.dirname(os.path.dirname(__file__))
EXAMPLES = {
    "drawer-rattle": {
        "mates": [("torso.stl", "drawer.stl", "slide", "PLA"),
                  ("torso.stl", "foot_r.stl", "glue", "PLA"),
                  ("torso.stl", "foot_l.stl", "glue", "PLA"),
                  ("foot_r.stl", "lid_r0.stl", "glue", "PLA"),
                  ("foot_r.stl", "lid_r1.stl", "glue", "PLA"),
                  ("foot_l.stl", "lid_l0.stl", "glue", "PLA"),
                  ("foot_l.stl", "lid_l1.stl", "glue", "PLA")],
        "assembly": {"fixed": ["torso.stl"], "covers": [],
                     "glued": [["torso.stl", "foot_r.stl"], ["torso.stl", "foot_l.stl"],
                               ["foot_r.stl", "lid_r0.stl"], ["foot_r.stl", "lid_r1.stl"],
                               ["foot_l.stl", "lid_l0.stl"], ["foot_l.stl", "lid_l1.stl"]],
                     "motion": {"drawer.stl": {"axis": "y", "travel": 31.8}},
                     "flex": [{"part": "torso.stl", "box": [[-4.1, -2.83, 10.64], [4.1, 18.77, 16.74]],
                               "length_mm": 20, "thickness_mm": 2.4, "width_mm": 6,
                               "material": "PLA", "layers": "along", "repeated": True,
                               "bend_axis": "z"}],
                     "steps": [{"add": ["torso.stl"], "down": "+z"},
                               {"add": ["foot_r.stl", "foot_l.stl"], "down": "+z"},
                               {"add": ["lid_r0.stl", "lid_r1.stl", "lid_l0.stl", "lid_l1.stl"], "down": "+z"},
                               {"add": ["drawer.stl"]}]},
        "parts": [(name, [0, 0, 1]) for name in
                  ("torso.stl", "drawer.stl", "foot_r.stl", "foot_l.stl", "lid_r0.stl", "lid_r1.stl", "lid_l0.stl", "lid_l1.stl")],
        "supports": [],
    },
    "falls-apart": {
        "mates": [("pin.stl", "base.stl", "rotate", "PETG-CF"),
                  ("part.stl", "base.stl", "glue", "PLA")],
        "assembly": {"fixed": ["base.stl"], "glued": [["part.stl", "base.stl"]], "stock": {"pin.stl": 1.75},
                     "steps": [{"add": ["base.stl"], "down": "-z"},
                               {"add": ["pin.stl"], "down": "-z"}, {"add": ["part.stl"]}]},
        "parts": [("base.stl", [0, 0, 1]), ("part.stl", [0, 0, -1])],
    },
    "openscad-box": {
        "mates": [("box.stl", "lid.stl", "slide", "PLA")],
        "assembly": {"fixed": ["box.stl"],
                     "motion": {"lid.stl": {"axis": "y", "travel": 45, "sign": -1}},
                     "steps": [{"add": ["box.stl"], "down": "-z"}, {"add": ["lid.stl"]}]},
        "parts": [("box.stl", [0, 0, 1]), ("lid.stl", [0, 0, -1])],
    },
}
FILES = ("mates.json", "assembly.json", "print.json")


def build(name, folder):
    data = EXAMPLES[name]
    assembly_values = data["assembly"]
    options = {key: assembly_values[key] for key in
               ("fixed", "covers", "glued", "motion", "chains", "flex") if key in assembly_values}
    if "supports" in data:
        options["supports"] = data["supports"]
    writer = Assembly(**options)
    for part, diameter in assembly_values.get("stock", {}).items():
        writer.stock(part, diameter=diameter)
    for part, up in data["parts"]:
        writer.part(part, up=up)
    for a, b, kind, material in data["mates"]:
        writer.mate(a, b, kind, material)
    for row in assembly_values["steps"]:
        fields = dict(row)
        add = fields.pop("add")
        down = fields.pop("down", None)
        writer.step(add, down=down, **fields)
    writer.write(folder)
    return writer


@pytest.mark.parametrize("name", EXAMPLES)
def test_legacy_fixture_canonical_bytes_and_cli_parity(name, tmp_path):
    fixture = os.path.join(ROOT, "examples", name, "after")
    generated = tmp_path / "generated"
    original_copy = tmp_path / "original"
    generated.mkdir()
    original_copy.mkdir()
    shutil.copytree(fixture, generated, dirs_exist_ok=True)
    shutil.copytree(fixture, original_copy, dirs_exist_ok=True)
    original_json = {filename: open(os.path.join(fixture, filename), encoding="utf-8").read()
                     for filename in FILES}
    writer = build(name, generated)
    for filename in FILES:
        canonical = (json.dumps(json.loads(original_json[filename]), indent=1, allow_nan=False) + "\n").encode()
        assert (generated / filename).read_bytes() == canonical
    assert (generated / "print-engineer.json").read_bytes() == open(
        os.path.join(fixture, "print-engineer.json"), "rb").read()
    for part, up in EXAMPLES[name]["parts"]:
        with pytest.raises(ValueError):
            writer.part(part, up=[0, 0, 1])

    env = dict(os.environ, ENG_VIEW="0", PYTHONPATH=ROOT)
    commands = ("check", "printable") if orca.find() else ("check",)
    for command in commands:
        results = []
        for folder in (generated, original_copy):
            result = subprocess.run([sys.executable, "-B", "-m", "print_engineer", command, str(folder)],
                                    capture_output=True, text=True, env=env)
            verdicts = [line.strip() for line in (result.stdout + result.stderr).splitlines()
                        if re.match(r"\s*(PASS|FAIL|NOTE):?\b", line)]
            assert result.returncode in (0, 1) and verdicts, result.stdout + result.stderr
            results.append((result.returncode, verdicts))
        assert results[0] == results[1], f"{name} {command}: {results}"


def test_serialization_error_preserves_existing_files(tmp_path):
    folder = tmp_path / "nested" / "metadata"
    writer = Assembly(fixed=["base.stl"])
    writer.part("base.stl", up=[0, 0, 1])
    writer.write(folder)
    before = {name: (folder / name).read_bytes() for name in FILES}
    writer.options["motion"] = {"lid.stl": {"travel": float("nan")}}
    with pytest.raises(ValueError, match="Out of range float values"):
        writer.write(folder)
    assert {name: (folder / name).read_bytes() for name in FILES} == before
    assert not list(folder.glob("*.tmp")) and not list(folder.glob(".*.tmp"))


def test_directory_target_leaves_earlier_metadata_untouched(tmp_path):
    (tmp_path / "mates.json").write_text("old mates")
    (tmp_path / "assembly.json").mkdir()
    writer = Assembly(fixed=["base.stl"])
    with pytest.raises(IsADirectoryError):
        writer.write(tmp_path)
    assert (tmp_path / "mates.json").read_text() == "old mates"
    assert not (tmp_path / "print.json").exists()


def test_writer_supports_print_in_place_and_per_part_infill(tmp_path):
    writer = Assembly(fixed=[])
    writer.part("lid.stl", up=[0, 0, 1], infill=40)
    writer.mate("box.stl", "lid.stl", "print-in-place", "PLA")
    writer.write(tmp_path, include_assembly=False)
    assert not (tmp_path / "assembly.json").exists()
    assert json.loads((tmp_path / "print.json").read_text())["parts"]["lid.stl"]["infill"] == 40
    existing = tmp_path / "assembly.json"
    existing.write_text("existing assembly")
    with pytest.raises(FileExistsError):
        writer.write(tmp_path, include_assembly=False)
    assert existing.read_text() == "existing assembly"


def test_write_replaces_symlink_without_touching_target_directory(tmp_path):
    directory = tmp_path / "source"
    directory.mkdir()
    target = tmp_path / "assembly.json"
    try:
        target.symlink_to(directory, target_is_directory=True)
    except OSError as error:
        pytest.skip(str(error))
    writer = Assembly(fixed=["base.stl"])
    writer.write(tmp_path)
    assert not target.is_symlink()
    assert json.loads(target.read_text())["fixed"] == ["base.stl"]
    assert directory.is_dir() and not list(directory.iterdir())
