#!/usr/bin/env python3
"""Does each printed part print? Separate from check.py because slicing is slow. Usage: print-engineer printable <folder>
<folder>/print.json = {"parts": {"a.stl": {"up": [x, y, z]}}, "supports": [{"part": "a.stl", "reason": "..."}]}
Every printed part (not "bought:") named in mates.json or assembly.json needs an entry. Each part is turned so `up` is
+z and sliced with tree supports: 0 support blocks passes. A part with blocks that is not listed in supports is sliced
again with supports that skip bridges, and passes only if that gives 0 blocks, every unsupported region is a measurable two-end bridge and
every span is at most BRIDGE_MAX_MM. Spans are measured only when that second slice gives 0 blocks. Too little bed contact also FAILS.
Min wall: WALL_SAMPLES surface points each cast a ray inward; a reading counts only when the face it hits is within
OPPOSITE_DEG of opposite to the start face. WALL_THIN_COUNT or more counted readings under MIN_WALL_MM FAIL.
Known limits: knife edges and wedges are NOT judged (their two faces are not opposite); a wall too small to catch
WALL_THIN_COUNT samples is missed. Needs embreex (pip install embreex): without it every wall FAILs.
Parts linked by a print-in-place or pivot-hold mate are one job (jobs.py): sliced as one mesh in place, row keyed
"a.stl+b.stl", failing rows end with the job size; walls stay per part. Cut stock (assembly.json "stock") is a NOTE.
TIMEOUT is its own result: the time limit (--time-limit) ran out and no fault was found, so nothing is said about the part.
Prints one line per part and per wall, writes <folder>/printable.json. Exit 0 = every part and wall passes, 1 = a fault,
3 = no fault, but time ran out."""
import contextlib
import json
import math
import os
import re
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import numpy as np  # noqa: E402
import trimesh  # noqa: E402

from print_engineer import bridges, jobs, report, slop, support_spots  # noqa: E402

SLICE_GATE = os.path.join(HERE, "slice_gate.py")
VERIFY = os.path.join(HERE, "verify_model.py")
TIMEOUT_S = 300
BED_MIN_MM2, BED_SOURCE = 25, "default, revised after real prints"
BRIDGE_MAX_MM = 10                                             # published FDM design rule
SAMPLE_MM = 0.4                                                # bridges.unsupported sub-face size
MIN_WALL_MM = 0.8                                              # 2 perimeters at a 0.4 nozzle
WALL_SAMPLES, WALL_THIN_COUNT, OPPOSITE_DEG = 20000, 5, 30


def _run(deadline, script, *args):
    """(exit code, output). Its own process group: a timeout must also kill xvfb-run and the slicer under it."""
    proc = subprocess.Popen([sys.executable, "-B", script, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, errors="replace", start_new_session=True)
    try:
        out = proc.communicate(timeout=max(0, deadline - time.monotonic()))[0]
    except BaseException:
        with contextlib.suppress(ProcessLookupError):   # it may exit first; keep the original error
            os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        raise
    return proc.returncode, out


def _result(reason, status="FAIL", support_blocks=None, bed_contact_mm2=None, bridge_max_mm=None,
            support_blocks_bridges_free=None, spots=None):
    return {**({"support_spots": spots} if spots else {}), "status": status, "support_blocks": support_blocks, "bed_contact_mm2": bed_contact_mm2,
            "support_blocks_bridges_free": support_blocks_bridges_free, "bridge_max_mm": bridge_max_mm,
            "reason": reason}


def _oriented(path, up, out):
    if not (isinstance(up, list) and len(up) == 3 and all(type(c) in (int, float) and math.isfinite(c) for c in up)
            and any(up)):
        raise ValueError('"up" must be 3 numbers, not all zero')
    mesh = trimesh.load(path, force="mesh")
    rotation = trimesh.geometry.align_vectors([c / math.hypot(*up) for c in up], [0, 0, 1])
    mesh.apply_transform(rotation)
    low, high = mesh.bounds
    shift = [-(low[0] + high[0]) / 2, -(low[1] + high[1]) / 2, -low[2]]
    mesh.apply_translation(shift)
    mesh.export(out)
    return rotation, shift


def _slice(deadline, stl, why, *flags, spots=None, run=None):
    """The support block count, or None with the slicer fault appended to `why`. `spots` collects the support spots."""
    code, out = (run or _run)(deadline, SLICE_GATE, stl, "--supports", "tree", *flags)
    if spots is not None:
        spots += support_spots.parse(out)
    found = re.search(r"^support feature blocks: (\d+)$", out, re.MULTILINE)
    if code != 0:
        why.append(f"slice_gate.py exit {code}: {' '.join(out.split())[-300:]}")
    elif found is None:
        why.append('slice_gate.py printed no "support feature blocks" line')
    return int(found.group(1)) if found else None


def check_part(path, entry, listed, profile=(), run=None):
    """`listed` is the declared reason when the part may have supports, else None. `profile` is slice_gate's
    --machine/--process/--filament arguments (printers.py); empty means its default. `run` stands in for _run."""
    run = run or _run
    blocks = free = bed = span = None
    why, spots, late = [], [], False
    deadline = time.monotonic() + TIMEOUT_S      # one budget per part, for both scripts and the spans
    try:
        with tempfile.TemporaryDirectory() as work:
            stl = os.path.join(work, "part.stl")
            turn = _oriented(path, entry["up"], stl)
            found = re.search(r"bed contact: (\d+) mm\^2", run(deadline, VERIFY, stl)[1])    # its exit code judges other things
            if not found:
                why.append("verify_model.py gave no bed contact figure")
            else:
                bed = int(found.group(1))
                if bed < BED_MIN_MM2:
                    why.append(f"bed contact {bed} mm2 < {BED_MIN_MM2} ({BED_SOURCE})")
            faults = len(why)
            flags = jobs.slice_flags(entry)      # the part's own walls and infill, as slice-sweep and export use them
            blocks = _slice(deadline, stl, why, *flags, *profile, run=run)
            judge = len(why) == faults and blocks > 0 and listed is None    # tree supports: is it only bridges?
            if judge:
                free = _slice(deadline, stl, why, "--bridges-free", *flags, *profile, spots=spots, run=run)
                judge = len(why) == faults
            if judge and free != 0:     # no spans: a badly turned large part needs about 12 GB to measure them
                why.append(f"needs supports ({blocks} tree / {free} bridges-free blocks)")
            elif judge:     # spans only here: a part that passes on the tree slice never meets this code (review P3)
                found = bridges.spans(trimesh.load(stl, force="mesh"))
                measured = [s for s in found if s is not None]
                span = round(float(max(measured)), 2) if measured else None
                unread = len(found) - len(measured)
                if not found:
                    why.append("supports only under bridges but no bridge span measured (fail closed)")
                elif unread:
                    why.append(f"{unread} of {len(found)} unsupported regions are not a measurable two-end bridge "
                               "(fail closed)")
                elif span > BRIDGE_MAX_MM + SAMPLE_MM:
                    why.append(f"bridge {span} mm > {BRIDGE_MAX_MM} (FDM design rules: clean to ~10 mm)")
            if time.monotonic() > deadline:      # the spans run in-process: nothing else can cut them off
                raise subprocess.TimeoutExpired("bridge spans", TIMEOUT_S)
    except subprocess.TimeoutExpired:
        late = not why       # a fault found before the time ran out is still a fault
        why.append(f"timeout after {TIMEOUT_S} s")
    except Exception as e:  # fail closed
        why.append(f"{type(e).__name__}: {e}")
    try:
        spots = support_spots.to_design(spots, *turn) if spots else None
    except Exception as e:  # fail closed: a sliced file we cannot read back is not trusted
        why.append(f"support spots: {type(e).__name__}: {e}")
        spots, late = None, False
    return _result("; ".join(why) if why else listed or "", "TIMEOUT" if late else "FAIL" if why else "PASS", blocks, bed, span, free, spots)


def check_wall(path, seed=0):
    """The wall row of one STL, read in its own frame so min_xyz points into the model."""
    row = {"status": "FAIL", "thin_count": None, "min_mm": None, "min_xyz": None, "counted": 0, "no_hit": 0, "why": ""}
    try:
        mesh = slop.clean(trimesh.load(path, force="mesh"))
        if not mesh.is_watertight:
            return dict(row, why="not watertight")
        if type(mesh.ray).__module__ != "trimesh.ray.ray_pyembree":  # the rtree engine needs minutes and GBs
            return dict(row, why="embreex not installed (pip install embreex)")
        points, faces = trimesh.sample.sample_surface(mesh, WALL_SAMPLES, seed=seed)
        normals = mesh.face_normals[faces]
        where, ray, face = mesh.ray.intersects_location(points - normals * 1e-4, -normals, multiple_hits=False)
        opposite = (mesh.face_normals[face] * normals[ray]).sum(1) < -math.cos(math.radians(OPPOSITE_DEG))
        thick = np.linalg.norm(where - points[ray], axis=1)[opposite]
        kept = points[ray][opposite]
        row.update(counted=len(thick), no_hit=len(points) - len(ray))
        if not len(thick):
            return dict(row, why="wall not checked: no ray met an opposite face")
        thinnest = int(thick.argmin())
        thin = int((thick < MIN_WALL_MM).sum())
        row.update(thin_count=thin, min_mm=round(float(thick[thinnest]), 3),
                   min_xyz=[round(float(c), 2) for c in kept[thinnest]])
        if thin >= WALL_THIN_COUNT:
            return dict(row, why=f"{thin} samples under {MIN_WALL_MM} mm")
        return dict(row, status="PASS")
    except Exception as e:  # fail closed
        return dict(row, why=f"{type(e).__name__}: {e}")


def _json(folder, name):
    with open(os.path.join(folder, name), encoding="utf-8") as f:
        return json.load(f)


def _declared(folder):
    """The printed parts that mates.json and assembly.json name. A file that is there but unreadable raises."""
    names = []
    if os.path.exists(os.path.join(folder, "mates.json")):
        names += [m[k] for m in _json(folder, "mates.json") for k in ("a", "b")]
    if os.path.exists(os.path.join(folder, "assembly.json")):
        names += [p for step in _json(folder, "assembly.json")["steps"] for p in step["add"] if isinstance(p, str)]
    return [n for n in dict.fromkeys(names) if not n.startswith("bought:")]


def overall(statuses):
    """PASS when all pass, TIMEOUT when the only thing missing is time, else FAIL."""
    left = set(statuses) - {"PASS"}
    return "PASS" if not left else "TIMEOUT" if left == {"TIMEOUT"} else "FAIL"


def more_time():
    return (f"TIMEOUT is not a fault in the design: the {TIMEOUT_S} s limit ran out. Try a coarser mesh, a quieter computer "
            "or a higher --time-limit")


def run(folder, profile=()):
    """Jobs (jobs.py) are sliced, parts are wall-checked. A cut-stock part is not printed: it is a NOTE."""
    results, notes = {}, []
    try:
        data = _json(folder, "print.json")
        entries = data["parts"]
        if not isinstance(entries, dict) or not entries:
            raise ValueError('"parts" must be an object with at least one part')
        listed = {}
        for s in data.get("supports", []):
            if s["part"] not in entries or not isinstance(s["reason"], str) or not s["reason"].strip():
                raise ValueError(f"a supports entry needs a part from \"parts\" and a reason: {s}")
            listed[s["part"]] = s["reason"]
        cut = jobs.stock(folder)
        todo = jobs.read(folder)
    except Exception as e:
        return {"status": "FAIL", "parts": {"print.json": _result(f"{type(e).__name__}: {e}")}}
    notes = [f"{name}: {jobs.note(length)}, not printed" for name, length in cut.items()]
    try:
        for name in _declared(folder):
            if name not in entries and name not in cut:
                results[name] = _result("no entry in print.json")
    except Exception as e:
        results["mates.json/assembly.json"] = _result(f"{type(e).__name__}: {e}")
    with tempfile.TemporaryDirectory() as work:
        for job in todo:
            if job["problem"]:
                results[job["name"]] = _result(job["problem"])
                continue
            try:
                path = jobs.stl(folder, job, work)
                row = check_part(path, job["entry"], job["listed"], profile)
                if row["status"] != "PASS" and job["joined"]:
                    row["reason"] += jobs.size_text(path)
            except Exception as e:  # fail closed
                row = _result(f"{type(e).__name__}: {e}")
            results[job["name"]] = row
    walls = {name: check_wall(os.path.join(folder, name)) for name in entries}
    status = overall([r["status"] for r in [*results.values(), *walls.values()]])
    return {"status": status, "parts": results, "walls": walls, "notes": notes}


def input_error(folder):
    """One line when print.json is missing or unreadable (exit 2), else None."""
    if not os.path.isdir(folder):
        return f"{folder}: not a folder"
    try:
        _json(folder, "print.json")
    except (OSError, ValueError) as e:
        return f"print.json: {'missing' if isinstance(e, FileNotFoundError) else 'not valid JSON'}"
    return None


def main(folder, printer=None):
    from print_engineer import printers      # here: it loads the OrcaSlicer profiles
    problem = input_error(folder)
    if problem:
        print(problem, file=sys.stderr)
        return 2
    try:
        with printers.chosen(printer) as (profile, label):
            print(f"printer: {label}", flush=True)
            result = run(folder, profile)
    except printers.SetupError as e:
        print(e, file=sys.stderr)
        return 2
    for name, r in result["parts"].items():
        print(f"{r['status']} {name} support_blocks={r['support_blocks']} bed_contact={r['bed_contact_mm2']} mm2 "
              f"{r['reason']}".rstrip())
        for line in support_spots.lines(name, r):
            print(line)
    for name, w in result.get("walls", {}).items():
        print(f"{w['status']} wall {name} thin={w['thin_count']} min={w['min_mm']} at {w['min_xyz']} "
              f"counted={w['counted']} no_hit={w['no_hit']} {w['why']}".rstrip())
    for line in result.get("notes", []):
        print(f"NOTE {line}")
    report.write_text(os.path.join(folder, "printable.json"), json.dumps(result, indent=1))
    print(f"{result['status']}: {sum(r['status'] == 'PASS' for r in result['parts'].values())}/{len(result['parts'])} "
          "parts printable")
    if result["status"] == "TIMEOUT":
        print(more_time())
    return {"PASS": 0, "TIMEOUT": 3}.get(result["status"], 1)


if __name__ == "__main__":
    from print_engineer import cli
    sys.exit(cli.main(["printable", *sys.argv[1:]]))
