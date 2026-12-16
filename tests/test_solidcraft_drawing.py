"""The optional SolidCraft guide independently reproduces the worked sliding-lid assembly."""
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import trimesh

from print_engineer import fits, orca

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "skills" / "print-engineer" / "references" / "drawing.md"
SECTION = "## Draw it in SolidCraft"
sys.path.insert(0, str(Path(__file__).parent))
from test_drawing_guide import pe  # noqa: E402
from test_no_typed_gaps import python_blocks, typed_gaps  # noqa: E402

JSON_FILES = ("assembly.json", "mates.json", "print.json", "print-engineer.json")


def solidcraft_section():
    guide = GUIDE.read_text(encoding="utf-8")
    assert SECTION in guide, "drawing.md has no SolidCraft section"
    return guide.split(SECTION, 1)[1]


def solidcraft_script():
    blocks = re.findall(r"^```text\n(.*?)^```", solidcraft_section(), re.M | re.S)
    assert len(blocks) == 1, "SolidCraft section must contain one runnable text fence"
    return blocks[0]


def test_solidcraft_guide_script_contract():
    script = solidcraft_script()
    assert "sys.argv[1]" in script
    assert "allow_paths=[str(output_dir)]" in script
    assert '"parameters.add"' in script
    assert script.count('"solid.box"') == 5
    assert '"file.save"' in script and '"design.sc"' in script
    assert '"file.export_stl"' in script
    assert typed_gaps(script) == []
    for name in JSON_FILES:
        assert name in solidcraft_section()
    assert "check" in solidcraft_section() and "printable" in solidcraft_section()
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert config["project"]["optional-dependencies"]["solidcraft"] == ["solidcraft==0.59.0"]
    assert all(not requirement.lower().startswith("solidcraft")
               for requirement in config["project"]["dependencies"])


@pytest.fixture(scope="module")
def solidcraft_cli():
    pytest.importorskip("solidcraft")
    from solidcraft import SolidCraftError
    from solidcraft._mcp import find_cli

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("SOLIDCRAFT_NO_DOWNLOAD", "1")
        try:
            cli = Path(find_cli()).resolve(strict=True)
        except (OSError, SolidCraftError) as error:
            pytest.skip(str(error))
        if not cli.is_file() or not os.access(cli, os.X_OK):
            pytest.skip("optional SolidCraft CLI is not executable")
        return cli


@pytest.fixture(scope="module")
def drawing_folders(tmp_path_factory, solidcraft_cli):
    tmp_path = tmp_path_factory.mktemp("solidcraft_drawing")
    default_folder = tmp_path / "build123d"
    default_folder.mkdir()
    default_blocks = python_blocks(GUIDE.read_text(encoding="utf-8"))
    assert default_blocks, "drawing.md has no build123d Python blocks"
    default_script = tmp_path / "worked_example.py"
    default_script.write_text("".join(default_blocks), encoding="utf-8")
    default_run = subprocess.run([sys.executable, "-B", str(default_script)], cwd=default_folder,
                                 capture_output=True, text=True,
                                 env=dict(os.environ, PYTHONPATH=str(ROOT), SOLIDCRAFT_NO_DOWNLOAD="1"))
    assert default_run.returncode == 0, default_run.stdout + default_run.stderr
    assert set(JSON_FILES) <= {path.name for path in default_folder.iterdir()}

    output_dir = tmp_path / "solidcraft"
    output_dir.mkdir()
    script = tmp_path / "design_script.py"
    script.write_text(solidcraft_script(), encoding="utf-8")
    solidcraft_run = subprocess.run(
        [sys.executable, "-B", str(script), str(output_dir)], cwd=tmp_path, capture_output=True, text=True,
        env=dict(os.environ, PYTHONPATH=str(ROOT), SOLIDCRAFT_NO_DOWNLOAD="1",
                 SOLIDCRAFT_CLI=str(solidcraft_cli)))
    assert solidcraft_run.returncode == 0, solidcraft_run.stdout + solidcraft_run.stderr
    assert (output_dir / "design.sc").is_file()
    assert set(JSON_FILES) <= {path.name for path in output_dir.iterdir()}
    for name in ("assembly.json", "mates.json", "print.json"):
        assert (output_dir / name).read_bytes() == (default_folder / name).read_bytes(), name

    return default_folder, output_dir


def test_solidcraft_matches_build123d_and_passes_check(drawing_folders):
    default_folder, output_dir = drawing_folders
    for name in ("box.stl", "lid.stl"):
        baseline = trimesh.load(default_folder / name, force="mesh")
        candidate = trimesh.load(output_dir / name, force="mesh")
        assert baseline.is_watertight, f"build123d {name} is not watertight"
        assert candidate.is_watertight, f"{name} is not watertight"
        assert abs(candidate.volume - baseline.volume) / abs(baseline.volume) < 0.01, name
        assert candidate.bounds == pytest.approx(baseline.bounds, abs=0.01), name

    for folder in drawing_folders:
        checked = pe("check", str(folder))
        assert checked.returncode == 0, checked.stdout + checked.stderr
        match = re.search(r"PASS box\.stl~lid\.stl slide/PLA gap=(\S+)", checked.stdout)
        assert match, checked.stdout
        assert abs(float(match.group(1)) - fits.gap("slide", "PLA")[0]) <= 0.03, checked.stdout

@pytest.mark.skipif(orca.find() is None, reason="OrcaSlicer not installed")
def test_solidcraft_and_build123d_are_printable(drawing_folders):
    for folder in drawing_folders:
        printable = pe("printable", str(folder))
        assert printable.returncode == 0, f"{folder}: {printable.stdout}{printable.stderr}"
        assert "PASS: 2/2 parts printable" in printable.stdout
