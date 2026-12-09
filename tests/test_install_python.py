"""install.sh honours PYTHON for the version check and the venv; a missing one exits 2 with one line."""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_a_missing_python_exits_2_with_one_line(tmp_path):
    r = subprocess.run(["bash", str(ROOT / "install.sh")], capture_output=True, text=True, timeout=60,
                       env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "PYTHON": "no-such-python3.12"})
    assert r.returncode == 2
    assert r.stdout == "" and r.stderr.splitlines() == ["no-such-python3.12 not found: set PYTHON to a Python 3.12 or newer"]


def test_an_old_python_exits_2(tmp_path):
    old = tmp_path / "python-old"
    old.write_text("#!/bin/sh\nexit 1\n")             # fails the version check, as Python 3.10 would
    old.chmod(0o755)
    r = subprocess.run(["bash", str(ROOT / "install.sh")], capture_output=True, text=True, timeout=60,
                       env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "PYTHON": str(old)})
    assert r.returncode == 2 and r.stderr.splitlines() == [f"{old} is older than Python 3.12 (set PYTHON to a newer one)"]
    assert not (tmp_path / ".claude").exists()
