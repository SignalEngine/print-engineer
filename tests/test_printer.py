"""Item 3: a catalog printer and a saved project 3MF both slice a part, with that printer's own bed and settings."""
import json
import os
import subprocess
import sys
import zipfile

import pytest
import trimesh

from print_engineer import orca

pytestmark = pytest.mark.skipif(orca.find() is None, reason="OrcaSlicer not installed")


def _slice(stl, printer):
    from print_engineer import printers, slice_gate
    with printers.chosen(printer) as (profile, label):
        r = subprocess.run([sys.executable, "-B", slice_gate.__file__, str(stl), "--supports", "tree", *profile],
                           capture_output=True, text=True)
    return r, label


def _box(path, *size):
    trimesh.creation.box(size).export(path)
    return path


def _save_project(stl, out, printer):
    """A project 3MF written by OrcaSlicer itself."""
    from print_engineer import printers, slice_gate
    with printers.chosen(printer) as (a, _):
        machine, process, filament = slice_gate.flatten_for_cli(a[1], a[3], a[5], str(out))
        subprocess.run(["xvfb-run", "-a", slice_gate.ORCA_BIN, "--datadir", str(out / "data"), "--load-settings",
                        f"{machine};{process}", "--load-filaments", filament, "--slice", "0", "--export-3mf",
                        "saved.3mf", "--outputdir", str(out), str(stl)], cwd=out, check=True, capture_output=True)
    return str(out / "saved.3mf")


def _edit(project, out, **changes):
    with zipfile.ZipFile(project) as z:
        config = json.loads(z.read("Metadata/project_settings.config"))
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("Metadata/project_settings.config", json.dumps({**config, **changes}))
    return str(out)


def test_prusa_catalog_printer_slices(tmp_path):
    r, label = _slice(_box(tmp_path / "cube.stl", 20, 20, 10), "Prusa MK4")
    assert r.returncode == 0, r.stdout + r.stderr
    assert label.startswith("Prusa MK4 0.4 nozzle / ") and "Generic PLA" in label
    assert "support feature blocks: 0" in r.stdout


def test_saved_project_3mf_slices_with_its_own_bed_and_settings(tmp_path):
    cube = _box(tmp_path / "cube.stl", 20, 20, 10)
    wide = _box(tmp_path / "wide.stl", 200, 200, 5)       # fits the A1 and MK4 beds, not the 180 mm MINI bed
    project = _save_project(cube, tmp_path, "Prusa MINI")
    r, label = _slice(cube, project)
    assert r.returncode == 0, r.stdout + r.stderr
    assert label.startswith("Prusa MINI 0.4 nozzle / ")
    assert _slice(wide, project)[0].returncode == 1       # the project's bed, not the default one
    assert _slice(wide, "Prusa MK4")[0].returncode == 0
    thick = _edit(project, tmp_path / "thick.3mf", layer_height="0.3")
    layers = [float(_slice(cube, p)[0].stdout.split("print hours: ")[1].split()[0]) for p in (project, thick)]
    assert layers[1] < layers[0]                          # a setting changed in the project reaches the slicer


def test_unknown_printer_and_bad_3mf_are_setup_errors(tmp_path):
    from print_engineer import printers
    bad = tmp_path / "bad.3mf"
    bad.write_bytes(b"not a zip")
    for spec in ("No Such Printer 9000", str(bad)):
        with pytest.raises(printers.SetupError):
            with printers.chosen(spec):
                pass

