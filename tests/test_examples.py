"""Item 6: every example prints exactly its expected.txt, and its broken design really fails."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
# the line each broken design must be caught by
DEFECT = {"drawer-rattle": "FAIL torso.stl~drawer.stl slide/PLA",
          "falls-apart": "FAIL hold step=2 pin.stl +z",
          "openscad-box": "FAIL box.stl~lid.stl slide/PLA"}


@pytest.mark.parametrize("name", sorted(DEFECT))
def test_example_prints_expected(name, tmp_path):
    folder = shutil.copytree(EXAMPLES / name, tmp_path / name)      # check writes check.json: not into the repo
    r = subprocess.run(["bash", str(folder / "run.sh")], capture_output=True,
                       env=dict(os.environ, PE=f"{sys.executable} -B -m print_engineer"))
    assert r.stdout == (EXAMPLES / name / "expected.txt").read_bytes(), r.stdout.decode() + r.stderr.decode()
    before, after = r.stdout.decode().split("== after\n")
    assert r.returncode == 0, r.stderr.decode()
    assert DEFECT[name] in before and before.endswith("exit 1\n")
    assert "FAIL" not in after and after.endswith("exit 0\n")


def test_four_json_files_in_every_design():
    for folder in sorted(EXAMPLES.glob("*/*/")):
        assert sorted(p.name for p in folder.glob("*.json") if p.name not in ("check.json", "printable.json", "sweep.json")) == [    # the ones the commands write
            "assembly.json", "mates.json", "print-engineer.json", "print.json"], folder


def test_from_a_request_prints_expected(tmp_path):
    """S7: the design the skill drew for request.txt still passes check, and its print projects are there."""
    folder = shutil.copytree(EXAMPLES / "from-a-request", tmp_path / "from-a-request")
    r = subprocess.run(["bash", str(folder / "run.sh")], capture_output=True,
                       env=dict(os.environ, PE=f"{sys.executable} -B -m print_engineer"))
    assert r.stdout == (EXAMPLES / "from-a-request" / "expected.txt").read_bytes(), r.stdout.decode() + r.stderr.decode()
    assert r.stdout.decode().endswith("exit 0\n") and r.returncode == 0
    assert sorted(p.name for p in (folder / "design" / "print-projects").glob("*.3mf")) == ["plate-001.3mf", "plate-002.3mf", "plate-003.3mf"]


@pytest.mark.parametrize("name", sorted(DEFECT) + ["from-a-request"])
def test_run_fails_when_the_check_cannot_run(name):
    r = subprocess.run(["bash", str(EXAMPLES / name / "run.sh")], capture_output=True, env=dict(os.environ, PE="false"))
    assert r.returncode != 0


def test_from_a_request_redraws_into_a_new_folder(tmp_path):
    """The README's redraw command: design.py makes the folder and the same parts and JSON."""
    import trimesh
    out = tmp_path / "new" / "design"
    r = subprocess.run([sys.executable, "-B", str(EXAMPLES / "from-a-request" / "design.py"), str(out)], capture_output=True)
    assert r.returncode == 0, r.stderr.decode()
    shipped = EXAMPLES / "from-a-request" / "design"
    for stl in ("box.stl", "lid.stl", "plug.stl", "pin.stl"):
        a, b = trimesh.load(shipped / stl, force="mesh").volume, trimesh.load(out / stl, force="mesh").volume
        assert abs(a - b) <= 0.001 * a, stl
    for name in ("mates.json", "assembly.json", "print.json", "print-engineer.json"):
        assert (out / name).read_bytes() == (shipped / name).read_bytes(), name
