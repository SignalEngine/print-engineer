import contextlib
import json
import os
import zipfile
import xml.etree.ElementTree as ET

import pytest
import trimesh

from print_engineer import export


def _setup(tmp_path, monkeypatch, *, sweep=None, fail=False, truthy_support=False):
    folder = tmp_path / "design"
    folder.mkdir()
    # Unequal X/Z spans make a turn toward +X observable in the exported STL.
    mesh = trimesh.creation.box(extents=[10, 4, 2])
    mesh.export(folder / "part.stl")
    (folder / "print.json").write_text(json.dumps({"parts": {"part.stl": {"up": [1, 0, 0], "infill": 37}}}))
    if sweep is not None:
        (folder / "sweep.json").write_text(json.dumps(sweep))
    target = folder / "print-projects"
    target.mkdir()
    (target / "plate-001.3mf").write_bytes(b"old")
    profiles = tmp_path / "profiles"
    profiles.mkdir()
    for kind, name in (("machine", "Machine"), ("process", "Process"), ("filament", "Filament")):
        (profiles / f"{kind}.json").write_text(json.dumps({"name": name, "type": kind,
            "sparse_infill_density": "15%", "enable_support": "1" if truthy_support else "0", "support_type": "normal(auto)",
            "print_host": "host-fixture", "printhost_address": "address-fixture"}))

    @contextlib.contextmanager
    def chosen(_printer=None):
        yield (["--machine", str(profiles / "machine.json"), "--process", str(profiles / "process.json"),
                "--filament", str(profiles / "filament.json")], "Machine / Process / Filament")

    monkeypatch.setattr(export.printers, "chosen", chosen)
    monkeypatch.setattr(export.orca, "problem", lambda *_: None)
    monkeypatch.setattr(export.orca, "find", lambda: "/fake/orca")
    commands = []
    loaded_processes = []
    oriented_extents = []

    class Result:
        returncode = 1 if fail else 0
        stdout = ""
        stderr = "failed" if fail else ""

    def run(command, **kwargs):
        commands.append((command, kwargs))
        oriented_extents.append(trimesh.load(command[-1], force="mesh").extents)
        if fail:
            return Result()
        args = command
        out = args[args.index("--export-3mf") + 1]
        machine, process = args[args.index("--load-settings") + 1].split(";")
        filament = args[args.index("--load-filaments") + 1]
        config = {"printer_settings_id": "Machine", "print_settings_id": "Process", "filament_settings_id": "Filament"}
        with open(os.path.join(kwargs["cwd"], process), encoding="utf-8") as stream:
            process_config = json.load(stream)
        loaded_processes.append(process_config)
        config.update(process_config)
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("3D/3dmodel.model", "<model/>")
            z.writestr("Metadata/project_settings.config", json.dumps(config))
            z.writestr("Metadata/model_settings.config", '<config><plate><metadata key="plater_id" value="1"/><model_instance/></plate></config>')
        return Result()

    monkeypatch.setattr(export.subprocess, "run", run)
    monkeypatch.setattr(export.shutil, "which", lambda _: None)
    return folder, commands, loaded_processes, oriented_extents


def _sweep(*, printer="Machine / Process / Filament", parts=None):
    if parts is None:
        parts = {"part.stl": {"winner": 0, "rows": [
        {"status": "PASS", "up": [0, 0, 1], "supports": "tree", "infill": 62}]}}
    return {"printer": printer, "parts": parts}


def test_no_sweep_uses_fallback_settings_and_applies_orientation(tmp_path, monkeypatch):
    folder, commands, loaded, extents = _setup(tmp_path, monkeypatch)
    assert export.run(str(folder)) is None
    cmd, kwargs = commands[0]
    assert "--arrange" in cmd and cmd[cmd.index("--arrange") + 1] == "1"
    assert "--orient" in cmd and cmd[cmd.index("--orient") + 1] == "0"
    assert "--slice" not in cmd and "--export-3mf" in cmd
    cfg = loaded[0]
    assert cfg["enable_support"] == "0" and cfg["sparse_infill_density"] == "37%"
    assert pytest.approx(extents[0][2], abs=1e-5) == 10
    assert "print_host" not in cfg and "printhost_address" not in cfg


def test_saved_winner_overrides_print_json(tmp_path, monkeypatch):
    folder, commands, loaded, _ = _setup(tmp_path, monkeypatch, sweep=_sweep())
    export.run(str(folder))
    cfg = loaded[0]
    assert cfg["sparse_infill_density"] == "62%" and cfg["support_type"] == "tree(auto)"
    assert cfg["enable_support"] == "1"


def test_no_sweep_explicitly_disables_profile_supports(tmp_path, monkeypatch):
    folder, _, loaded, _ = _setup(tmp_path, monkeypatch, truthy_support=True)
    export.run(str(folder))
    assert loaded[0]["enable_support"] == "0"


def test_saved_none_winner_with_profile_supports_is_rejected(tmp_path, monkeypatch):
    sweep = _sweep()
    sweep["parts"]["part.stl"]["rows"][0]["supports"] = "none"
    folder, _, _, _ = _setup(tmp_path, monkeypatch, sweep=sweep, truthy_support=True)
    with pytest.raises(export.InputError, match="supports are off|supports off"):
        export.run(str(folder))


@pytest.mark.parametrize("sweep, message", [
    (_sweep(printer="Other"), "printer"),
    (_sweep(parts={}), "no winner"),
])
def test_mismatched_or_missing_winner_is_input_error(tmp_path, monkeypatch, sweep, message):
    folder, _, _, _ = _setup(tmp_path, monkeypatch, sweep=sweep)
    with pytest.raises(export.InputError, match=message):
        export.run(str(folder))
    assert (folder / "print-projects/plate-001.3mf").read_bytes() == b"old"


def test_malformed_sweep_requests_fresh_sweep(tmp_path, monkeypatch):
    folder, _, _, _ = _setup(tmp_path, monkeypatch)
    (folder / "sweep.json").write_text("{")
    with pytest.raises(export.InputError, match="malformed.*rerun slice-sweep"):
        export.run(str(folder))


def test_orca_failure_preserves_previous_output(tmp_path, monkeypatch):
    folder, _, _, _ = _setup(tmp_path, monkeypatch, fail=True)
    with pytest.raises(RuntimeError, match="part.stl"):
        export.run(str(folder))
    assert (folder / "print-projects/plate-001.3mf").read_bytes() == b"old"


@pytest.mark.parametrize("error", [OSError, KeyboardInterrupt])
def test_second_publish_failure_restores_old_directory(tmp_path, monkeypatch, error):
    folder, _, _, _ = _setup(tmp_path, monkeypatch)
    real_replace = os.replace
    failed = False

    def replace(src, dst):
        nonlocal failed
        if not failed and os.fspath(dst) == str(folder / "print-projects") and ".print-projects-stage-" in os.fspath(src):
            failed = True
            raise error("simulated interrupted publish")
        return real_replace(src, dst)

    monkeypatch.setattr(export.os, "replace", replace)
    with pytest.raises(error, match="simulated interrupted publish"):
        export.run(str(folder))
    assert failed
    assert (folder / "print-projects/plate-001.3mf").read_bytes() == b"old"


def test_reexport_preserves_edited_and_extra_plates(tmp_path, monkeypatch):
    folder, _, _, _ = _setup(tmp_path, monkeypatch)
    (folder / "print-projects/plate-042.3mf").write_bytes(b"edited")
    export.run(str(folder))
    assert (folder / "print-projects/plate-001.3mf").read_bytes() != b"old"
    assert (folder / "print-projects-previous-001/plate-001.3mf").read_bytes() == b"old"
    assert (folder / "print-projects-previous-001/plate-042.3mf").read_bytes() == b"edited"


def test_interrupt_after_backup_rename_restores_active_projects(tmp_path, monkeypatch):
    folder, _, _, _ = _setup(tmp_path, monkeypatch)
    real_replace = os.replace

    def replace(src, dst):
        real_replace(src, dst)
        if os.path.basename(dst) == "print-projects-previous-001":
            raise KeyboardInterrupt

    monkeypatch.setattr(export.os, "replace", replace)
    with pytest.raises(KeyboardInterrupt):
        export.run(str(folder))
    assert (folder / "print-projects/plate-001.3mf").read_bytes() == b"old"


def test_rejects_symlink_lock_without_creating_target(tmp_path, monkeypatch):
    folder, _, _, _ = _setup(tmp_path, monkeypatch)
    target = tmp_path / "outside-lock"
    try:
        (folder / ".print-projects.lock").symlink_to(target)
    except OSError as error:
        pytest.skip(str(error))
    with pytest.raises(export.InputError, match="regular file"):
        export.run(str(folder))
    assert not target.exists()


# Build 6A: per-part walls ("walls" in print.json -> Orca wall_loops)
def _walls(folder, walls):
    entry = {"up": [1, 0, 0], "infill": 37}
    if walls is not None:
        entry["walls"] = walls
    (folder / "print.json").write_text(json.dumps({"parts": {"part.stl": entry}}))


def test_walls_reach_the_process_and_absent_walls_keep_the_preset(tmp_path, monkeypatch):
    folder, _, loaded, _ = _setup(tmp_path, monkeypatch)
    _walls(folder, 3)
    export.run(str(folder))
    assert loaded[0]["wall_loops"] == "3"
    _walls(folder, None)
    export.run(str(folder))
    assert "wall_loops" not in loaded[1]          # the fake preset has none: nothing is added


def test_walls_from_print_json_apply_with_a_saved_sweep(tmp_path, monkeypatch):
    folder, _, loaded, _ = _setup(tmp_path, monkeypatch, sweep=_sweep())
    _walls(folder, 4)
    export.run(str(folder))
    assert loaded[0]["wall_loops"] == "4" and loaded[0]["sparse_infill_density"] == "62%"


@pytest.mark.parametrize("walls", [0, 21, "3", 2.5, True, None])
def test_bad_walls_is_one_line_input_error(tmp_path, monkeypatch, walls):
    folder, commands, _, _ = _setup(tmp_path, monkeypatch)
    (folder / "print.json").write_text(json.dumps({"parts": {"part.stl": {"up": [1, 0, 0], "walls": walls}}}))
    with pytest.raises(export.InputError) as e:
        export.run(str(folder))
    assert str(e.value) == "print.json walls for part.stl must be an integer from 1 to 20" and not commands


def test_validate_rejects_a_project_without_the_walls(tmp_path, monkeypatch):
    folder, _, _, _ = _setup(tmp_path, monkeypatch)
    _walls(folder, 3)
    real = export._one

    def drop(folder_, name, source, settings, profiles, index, scratch):
        settings[name]["walls"] = None                      # Orca gets no wall_loops ...
        real(folder_, name, source, settings, profiles, index, scratch)
        export._validate(os.path.join(folder_, "print-projects", f"plate-{index:03d}.3mf"), name,
                         ["Machine", "Process", "Filament"], 37, "none", 3)    # ... so a check for 3 fails
    monkeypatch.setattr(export, "_one", drop)
    with pytest.raises(RuntimeError, match="unexpected walls"):
        export.run(str(folder))


needs_orca = pytest.mark.skipif(export.orca.find() is None, reason="OrcaSlicer not installed")


@needs_orca
def test_g1_real_orca_project_has_the_walls(tmp_path):
    """G1: a walls:3 part's real 3MF says wall_loops 3; a part without walls keeps the preset's own value."""
    folder = tmp_path / "design"
    folder.mkdir()
    trimesh.creation.box(extents=[20, 20, 10]).export(folder / "a.stl")
    trimesh.creation.box(extents=[20, 20, 10]).export(folder / "b.stl")
    (folder / "print.json").write_text(json.dumps({"parts": {"a.stl": {"up": [0, 0, 1], "walls": 3},
                                                             "b.stl": {"up": [0, 0, 1]}}}))

    def loops(plate):
        with zipfile.ZipFile(folder / "print-projects" / plate) as z:
            return json.loads(z.read("Metadata/project_settings.config"))["wall_loops"]
    export.run(str(folder))
    assert loops("plate-001.3mf") in ("3", 3)
    assert loops("plate-002.3mf") in ("2", 2)        # the A1 0.20 Standard preset's own value


# Fix round 2 F5: an omitted infill is the process preset's own value, never 15
def _preset_infill(tmp_path, value):
    path = tmp_path / "profiles" / "process.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "sparse_infill_density": value}))


def test_omitted_infill_keeps_the_preset_value(tmp_path, monkeypatch):
    folder, _, loaded, _ = _setup(tmp_path, monkeypatch)
    _preset_infill(tmp_path, "30%")
    (folder / "print.json").write_text(json.dumps({"parts": {"part.stl": {"up": [1, 0, 0]}}}))
    export.run(str(folder))
    assert loaded[0]["sparse_infill_density"] == "30%"


def test_a_sweep_winner_at_the_preset_infill_keeps_the_preset_value(tmp_path, monkeypatch):
    sweep = _sweep(parts={"part.stl": {"winner": 0, "rows": [
        {"status": "PASS", "up": [0, 0, 1], "supports": "tree", "infill": None}]}})
    folder, _, loaded, _ = _setup(tmp_path, monkeypatch, sweep=sweep)
    _preset_infill(tmp_path, "30%")
    export.run(str(folder))
    assert loaded[0]["sparse_infill_density"] == "30%"
