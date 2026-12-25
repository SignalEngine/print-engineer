import os
import subprocess
import sys

import pytest
import trimesh

from print_engineer import orca


def test_open_packed_and_broken_profiles(tmp_path):
    assert "ORCA_PROFILES" in orca.problem("orca", tmp_path)
    (tmp_path / "BBL").mkdir()
    assert "not complete" in orca.problem("orca", tmp_path)
    (tmp_path / "BBL.opc").write_bytes(b"x")
    assert orca.problem("orca", tmp_path) == orca.PACKED
    (tmp_path / "BBL" / "machine").mkdir()
    assert orca.problem("orca", tmp_path) is None


@pytest.mark.skipif(orca.find() is None or orca.problem(orca.find(), orca.profiles_root(orca.find())) is not None,
                    reason="needs OrcaSlicer with open profiles")
def test_own_flat_profiles_need_no_profile_folder(tmp_path):
    from print_engineer import printers, slice_gate
    with printers.chosen("a1") as (a, _):
        machine, process, filament = slice_gate.flatten_for_cli(a[1], a[3], a[5], str(tmp_path))
    trimesh.creation.box((20, 20, 5)).export(tmp_path / "box.stl")
    empty = tmp_path / "empty"
    empty.mkdir()

    def run(*profile):
        return subprocess.run([sys.executable, "-B", slice_gate.__file__, str(tmp_path / "box.stl"), *profile], text=True,
                              capture_output=True, env={**os.environ, "ORCA_PROFILES": str(empty)})
    own = run("--machine", machine, "--process", process, "--filament", filament)
    assert own.returncode == 0, own.stdout + own.stderr
    assert run().returncode == 2
