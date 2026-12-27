"""Export editable, one-part-per-plate OrcaSlicer project 3MFs."""
import contextlib
import json
import math
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

from print_engineer import jobs, orca, printable, printers, slice_gate


class InputError(ValueError):
    pass


class TimedOut(RuntimeError):
    pass


@contextlib.contextmanager
def _lock(path):
    """Persistent sibling advisory lock; never unlink it (Windows flock pattern mirrors bought.py)."""
    flags = os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    try:
        # Exclusive creation cannot follow a link, including on Windows.
        fd = os.open(path, flags | os.O_CREAT | os.O_EXCL, 0o660)
    except FileExistsError:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            raise InputError("export lock must be a regular file")
        fd = os.open(path, flags)
    with os.fdopen(fd, "r+b") as f:
        opened, current = os.fstat(f.fileno()), os.lstat(path)
        if not stat.S_ISREG(current.st_mode) or not os.path.samestat(opened, current):
            raise InputError("export lock must be a regular file")
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == "nt":
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(f, fcntl.LOCK_UN)


def _read_json(path, label):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        raise InputError(f"{label}: {e}") from e


def _parts(folder, work):
    """[(job name, mesh path, entry)]: one per print job (jobs.py), joined members as one merged mesh in `work`."""
    data = _read_json(os.path.join(folder, "print.json"), "print.json")
    entries = data.get("parts") if isinstance(data, dict) else None
    if not isinstance(entries, dict) or not entries:
        raise InputError('print.json: "parts" must be a nonempty object')
    result = []
    root = os.path.realpath(folder)
    for name, entry in entries.items():
        if not isinstance(name, str) or os.path.isabs(name):
            raise InputError(f"print.json part path must be relative: {name!r}")
        path = os.path.realpath(os.path.join(folder, name))
        if os.path.commonpath((root, path)) != root:
            raise InputError(f"print.json part path escapes design folder: {name}")
        if not os.path.isfile(path):
            raise InputError(f"print.json part file missing: {name}")
        if not isinstance(entry, dict):
            raise InputError(f"print.json entry for {name} must be an object")
        problem = jobs.settings_problem(name, entry)
        if problem:
            raise InputError(problem)
    try:
        for name, length in jobs.stock(folder).items():
            print(f"NOTE {name}: {jobs.note(length)}, not printed")
        todo = jobs.read(folder)
        for job in todo:
            if job["problem"]:
                raise InputError(job["problem"])
            result.append((job["name"], jobs.stl(folder, job, work), job["entry"]))
    except Exception as e:      # bad input of any shape is one line, never a traceback
        raise InputError(str(e)) from e
    return result


def _winner(folder, parts, label):
    path = os.path.join(folder, "sweep.json")
    if not os.path.exists(path):
        return {name: {"up": entry.get("up"), "supports": "none",
                       "infill": entry.get("infill"), "walls": entry.get("walls"), "from_sweep": False}
                for name, _, entry in parts}
    try:
        d = _read_json(path, "sweep.json")
    except InputError as e:
        raise InputError(f"sweep.json is malformed ({e}); rerun slice-sweep") from e
    if not isinstance(d, dict) or d.get("printer") != label or not isinstance(d.get("parts"), dict):
        raise InputError(f"sweep.json printer or structure mismatch; rerun slice-sweep")
    out = {}
    members = {j["name"]: j["members"] for j in jobs.read(folder)}
    for name, _, entry in parts:
        rowset = d["parts"].get(name)
        if "+" in name and isinstance(rowset, dict) and rowset.get("members") != jobs.member_key(members[name]):
            rowset = None       # a joined key alone cannot say which parts it joined
        if not isinstance(rowset, dict):
            raise InputError(f"sweep.json has no winner for {name}; rerun slice-sweep")
        i, rows = rowset.get("winner"), rowset.get("rows")
        if i is None and isinstance(rows, list) and any(isinstance(r, dict) and r.get("status") == "TIMEOUT" for r in rows):
            raise TimedOut(f"TIMEOUT {name}: slice-sweep ran out of time and has no winner; rerun slice-sweep")
        if type(i) is not int or i < 0 or not isinstance(rows, list) or i >= len(rows):
            raise InputError(f"sweep.json winner index invalid for {name}; rerun slice-sweep")
        row = rows[i]
        if not isinstance(row, dict) or row.get("status") != "PASS":
            raise InputError(f"sweep.json winner for {name} is not PASS; rerun slice-sweep")
        up, supports, infill = row.get("up"), row.get("supports"), row.get("infill")
        if not (isinstance(up, list) and len(up) == 3 and all(type(x) in (int, float) and math.isfinite(x) for x in up) and any(up)):
            raise InputError(f"sweep.json winner up invalid for {name}; rerun slice-sweep")
        if supports not in ("none", "tree", "normal"):
            raise InputError(f"sweep.json winner supports invalid for {name}; rerun slice-sweep")
        if "infill" not in row or (infill is not None and (type(infill) is not int or not 0 <= infill <= 100)):   # None: the preset's; a missing key is no request
            raise InputError(f"sweep.json winner infill invalid for {name}; rerun slice-sweep")
        out[name] = {"up": up, "supports": supports, "infill": infill, "walls": entry.get("walls"), "from_sweep": True}
    return out


def _profile_names(printer):
    if printer and os.path.exists(printer):
        try:
            with zipfile.ZipFile(printer) as z:
                d = json.loads(z.read("Metadata/project_settings.config"))
            f = d["filament_settings_id"]
            if isinstance(f, list) and len(f) != 1:
                raise InputError("--printer project must have exactly one filament_settings_id")
            if isinstance(f, str):
                good = bool(f.strip())
            elif isinstance(f, list):
                good = isinstance(f[0], str) and bool(f[0].strip())
            else:
                good = False
            if not good:
                raise InputError("--printer project has invalid filament_settings_id")
        except InputError:
            raise
        except (OSError, ValueError, KeyError, TypeError, IndexError, zipfile.BadZipFile):
            raise InputError("--printer project has invalid filament_settings_id or is not a readable project 3MF") from None


def _safe_destination(path):
    if not os.path.lexists(path):
        return
    if os.path.islink(path) or not os.path.isdir(path):
        raise InputError("print-projects must be a real directory")
    for name in os.listdir(path):
        p = os.path.join(path, name)
        if os.path.islink(p) or not os.path.isfile(p) or not re.fullmatch(r"plate-\d{3,}\.3mf", name):
            raise InputError(f"print-projects contains unexpected content: {name}")


def _validate(path, part, presets, infill, support, walls=None):
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            if "3D/3dmodel.model" not in names:
                raise ValueError("missing 3D model")
            cfg = json.loads(z.read("Metadata/project_settings.config"))
            for key, expected in zip(("printer_settings_id", "print_settings_id", "filament_settings_id"), presets):
                value = cfg.get(key)
                if isinstance(value, list) and len(value) == 1:
                    value = value[0]
                if value != expected:
                    raise ValueError(f"unexpected {key}")
            if infill is not None and cfg.get("sparse_infill_density") != f"{infill}%":
                raise ValueError("unexpected infill")
            if walls is not None and cfg.get("wall_loops") != str(walls):
                raise ValueError("unexpected walls")
            enabled = cfg.get("enable_support")
            if support == "none":
                if enabled not in ("0", 0, False):
                    raise ValueError("unexpected support setting")
            elif enabled not in ("1", 1, True) or cfg.get("support_type") != f"{support}(auto)":
                raise ValueError("unexpected support setting")
            xml = ET.fromstring(z.read("Metadata/model_settings.config"))
            plates = xml.findall("plate")
            plater_id = plates[0].find("metadata[@key='plater_id']") if plates else None
            instances = plates[0].findall("model_instance") if plates else []
            if len(plates) != 1 or plater_id is None or plater_id.get("value") != "1" or len(instances) != 1:
                raise ValueError("expected one plate and one model instance")
            if any(n.lower().endswith((".gcode", ".gcode.3mf")) for n in names):
                raise ValueError("project contains G-code")
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile, ET.ParseError) as e:
        raise RuntimeError(f"{part}: invalid Orca project: {e}") from e


def _clean_connections(profile):
    return {k: v for k, v in profile.items() if not k.startswith(("print_host", "printhost"))}


def _one(folder, name, source, settings, profiles, index, scratch):
    spec = settings[name]
    part_dir = os.path.join(scratch, f"part-{index:03d}")
    os.makedirs(part_dir)
    oriented = os.path.join(part_dir, Path(source).stem + ".stl")
    try:
        printable._oriented(source, spec["up"], oriented)
    except (OSError, ValueError, TypeError) as e:
        raise InputError(f"{name}: invalid mesh or up vector: {e}") from e
    # printers.chosen returns the CLI flag/value sequence used by the existing slicing commands.
    profile_paths = [profiles[profiles.index(flag) + 1] for flag in ("--machine", "--process", "--filament")]
    machine, process, filament = slice_gate.flatten_for_cli(*profile_paths, part_dir)
    for kind, profile in zip(("machine", "process", "filament"), (machine, process, filament)):
        p = _read_json(profile, "Orca profile")
        p = _clean_connections(p)
        if profile == process:
            if spec["infill"] is not None:          # omitted: the preset's own value
                p["sparse_infill_density"] = f"{spec['infill']}%"
            if spec["walls"] is not None:
                p["wall_loops"] = str(spec["walls"])     # Orca stores process values as strings
            if spec["supports"] == "none":
                if spec.get("from_sweep") and p.get("enable_support") in (True, 1, "1", "true"):
                    raise InputError(f"{name}: saved none winner conflicts with supports enabled in process preset; rerun slice-sweep with a preset whose supports are off, or a supported winning row")
                p["enable_support"] = "0"
            else:
                p["enable_support"] = "1"
                p["support_type"] = f"{spec['supports']}(auto)"
        with open(os.path.join(part_dir, f"{kind}.json"), "w", encoding="utf-8") as f:
            json.dump(p, f)
    out = os.path.join(folder, "print-projects", f"plate-{index:03d}.3mf")
    cmd = [orca.find(), "--datadir", os.path.join(part_dir, "datadir"), "--load-settings", "machine.json;process.json",
           "--load-filaments", "filament.json", "--arrange", "1", "--orient", "0", "--export-3mf", out, oriented]
    if shutil.which("xvfb-run"):
        cmd = [shutil.which("xvfb-run"), "-a", *cmd]
    try:
        result = subprocess.run(cmd, cwd=part_dir, capture_output=True, text=True, timeout=printable.TIMEOUT_S)
    except subprocess.TimeoutExpired as e:
        raise TimedOut(f"TIMEOUT {name}: OrcaSlicer timed out after {printable.TIMEOUT_S} seconds") from e
    if result.returncode:
        detail = " ".join((result.stderr or result.stdout).split())[-500:]
        raise RuntimeError(f"{name}: OrcaSlicer export failed ({result.returncode}): {detail}")
    if not os.path.isfile(out):
        raise RuntimeError(f"{name}: OrcaSlicer did not write the project")
    presets = [_read_json(path, "Orca profile").get("name") for path in (machine, process, filament)]
    _validate(out, name, presets, spec["infill"], spec["supports"], spec["walls"])


def run(folder, printer=None):
    folder = os.path.realpath(folder)
    if not os.path.isdir(folder):
        raise InputError(f"{folder}: not a folder")
    lock_path = os.path.join(folder, ".print-projects.lock")
    with _lock(lock_path), tempfile.TemporaryDirectory(prefix=".print-projects-jobs-", dir=folder) as work:
        parts = _parts(folder, work)
        dest = os.path.join(folder, "print-projects")
        _safe_destination(dest)
        _profile_names(printer)
        problem = orca.problem(orca.find(), slice_gate.PROFILES_ROOT)
        if problem:
            raise InputError(problem)
        with printers.chosen(printer) as (paths, label):
            settings = _winner(folder, parts, label)
            with tempfile.TemporaryDirectory(prefix=".print-projects-stage-", dir=folder) as parent:
                stage = os.path.join(parent, "print-projects")
                os.mkdir(stage)
                for i, (name, source, _) in enumerate(parts, 1):
                    _one(parent, name, source, settings, paths, i, parent)
                previous = None
                if os.path.exists(dest):
                    index = 1
                    previous = os.path.join(folder, f"print-projects-previous-{index:03d}")
                    while os.path.lexists(previous):
                        index += 1
                        previous = os.path.join(folder, f"print-projects-previous-{index:03d}")
                try:
                    if previous is not None:
                        os.replace(dest, previous)
                    os.replace(stage, dest)
                except BaseException:
                    if previous is not None and not os.path.lexists(dest) and os.path.exists(previous):
                        os.replace(previous, dest)
                    raise
                if previous is not None:
                    print(f"Previous projects: {os.path.basename(previous)}")
                for i, (name, _, _) in enumerate(parts, 1):
                    print(f"{os.path.join('print-projects', f'plate-{i:03d}.3mf')}: {name}")


def main(folder, printer=None):
    try:
        run(folder, printer)
        return 0
    except InputError as e:
        print(str(e), file=sys.stderr)
        return 2
    except (printers.SetupError, FileNotFoundError) as e:
        print(str(e), file=sys.stderr)
        return 2
    except TimedOut as e:
        print(f"{e}\n{printable.more_time()}", file=sys.stderr)
        return 3
    except Exception as e:
        print(str(e), file=sys.stderr)
        return 1
