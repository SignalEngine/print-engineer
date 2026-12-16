"""Deliverable 3: the python blocks of drawing.md, run in order as one script, make a folder that check and printable pass."""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from print_engineer import fits, orca

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "skills" / "print-engineer" / "references" / "drawing.md"
sys.path.insert(0, str(Path(__file__).parent))
from test_no_typed_gaps import python_blocks  # noqa: E402


def pe(*args):
    return subprocess.run([sys.executable, "-B", "-m", "print_engineer", *args], capture_output=True, text=True,
                          env=dict(os.environ, ENG_VIEW="0"))


@pytest.fixture(scope="module")
def drawn(tmp_path_factory):
    blocks = python_blocks(GUIDE.read_text(encoding="utf-8"))
    assert blocks, "drawing.md has no python block"
    folder = tmp_path_factory.mktemp("drawn")
    script = folder / "design.py"
    script.write_text("".join(blocks), encoding="utf-8")
    r = subprocess.run([sys.executable, "-B", str(script)], cwd=folder, capture_output=True, text=True,
                       env=dict(os.environ, PYTHONPATH=str(ROOT)))
    assert r.returncode == 0, r.stdout + r.stderr
    return folder


def test_the_example_writes_every_file(drawn):
    assert {"assembly.json", "box.stl", "lid.stl", "mates.json", "print-engineer.json", "print.json"} <= {
        p.name for p in drawn.iterdir()}


def test_check_passes(drawn):
    r = pe("check", str(drawn))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "PASS box.stl~lid.stl slide/PLA" in r.stdout
    gap = float(re.search(r"PASS box\.stl~lid\.stl slide/PLA gap=(\S+)", r.stdout).group(1))
    assert abs(gap - fits.gap("slide", "PLA")[0]) <= 0.03, r.stdout     # measured play equals the table's gap


@pytest.mark.skipif(orca.find() is None, reason="OrcaSlicer not installed")
def test_printable_passes(drawn):
    r = pe("printable", str(drawn))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "PASS: 2/2 parts printable" in r.stdout
