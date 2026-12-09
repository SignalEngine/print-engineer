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
    assert DEFECT[name] in before and before.endswith("exit 1\n")
    assert "FAIL" not in after and after.endswith("exit 0\n")


def test_four_json_files_in_every_design():
    for folder in sorted(EXAMPLES.glob("*/*/")):
        assert sorted(p.name for p in folder.glob("*.json") if p.name not in ("check.json", "printable.json")) == [    # the two the commands write
            "assembly.json", "mates.json", "print-engineer.json", "print.json"], folder
