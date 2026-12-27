#!/usr/bin/env python3
"""Slice gate: "watertight" is not the same as "slices clean". Refuses meshes
OrcaSlicer itself would silently slice anyway (it does not refuse non-manifold
input — verified in practice), then runs a real headless slice (default: Bambu
Lab A1, generic PLA) and reports print time + filament use.

Usage: python3 slice_gate.py <model.stl|.3mf|.step> [--filament "Generic PLA @BBL A1"]
       python3 slice_gate.py <model> --machine M.json --process P.json --filament F.json   (any vendor's profiles, full
       paths)
Exit 0 = sliced clean. Exit 1 = refused (non-manifold) or slicer failed. Exit 2 = OrcaSlicer not found (orca.py).
"""
import os, sys, argparse, subprocess, shutil, tempfile, re
import trimesh

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from print_engineer import orca, slop  # noqa: E402

ORCA_BIN = orca.find()                       # None when OrcaSlicer is not installed
PROFILES_ROOT = orca.profiles_root(ORCA_BIN)
PROFILES = os.path.join(PROFILES_ROOT, "BBL")
_NAME_INDEX = {}


def _kind_root(directory):
    """<profiles>/<vendor>/<machine|process|filament> for any directory at or under it (some vendors nest by series:
    Elegoo/machine/EC2/...); a directory outside the profiles tree is its own root."""
    rel = os.path.relpath(os.path.abspath(directory), PROFILES_ROOT).split(os.sep)
    return os.path.join(PROFILES_ROOT, *rel[:2]) if len(rel) >= 2 and rel[0] != ".." else directory


def _by_name(root, name):
    """The profile json under `root` (searched through its sub-folders) whose own "name" is `name`: some vendors name
    the file differently from the profile (Creality's "0.20mm Standard @Creality Ender-3 V3" lives in
    "...Ender3V3 0.4 nozzle.json")."""
    import json
    if root not in _NAME_INDEX:
        index = {}
        for folder, _, files in sorted(os.walk(root)):
            for fn in sorted(files):
                if fn.endswith(".json"):
                    try:
                        with open(os.path.join(folder, fn)) as f:
                            index.setdefault(json.load(f).get("name"), os.path.join(folder, fn))
                    except (OSError, ValueError):
                        pass
        _NAME_INDEX[root] = index
    return _NAME_INDEX[root].get(name)


def find_profile(directory, name):
    """Path of the profile called `name`: the file of that name in `directory`, else the profile of that name anywhere
    in the same vendor's machine/process/filament tree, else the same in Orca's shared filament library (a vendor's
    filament may inherit from it). None when nothing has it."""
    direct = os.path.join(directory, f"{name}.json")
    if os.path.exists(direct):
        return direct
    root = _kind_root(directory)
    found = _by_name(root, name)
    if not found and os.path.basename(root) == "filament":
        library = os.path.join(PROFILES_ROOT, "OrcaFilamentLibrary", "filament")
        if os.path.abspath(root) != library:
            return find_profile(library, name)
    return found


def resolve_profile(path):
    """One profile merged with its whole `inherits` chain (child wins), from any vendor's directory. Raises
    FileNotFoundError when a parent is missing and ValueError on an inherits loop: a half-resolved profile would
    silently fall back to the slicer's defaults (bed size, temperatures)."""
    import json
    chain, p, seen = [], path, set()
    while p:
        if p in seen:
            raise ValueError(f"inherits loop at {p}")
        seen.add(p)
        with open(p) as f:
            d = json.load(f)
        chain.append(d)
        parent = d.get("inherits")
        if parent:
            nxt = find_profile(os.path.dirname(p), parent)
            if not nxt:
                raise FileNotFoundError(f"{os.path.basename(p)} inherits {parent!r}, which is not in its vendor's profiles")
            p = nxt
        else:
            p = None
    merged = {}
    for d in reversed(chain):
        merged.update(d)
    merged.pop("inherits", None)
    return merged


def flatten_profile(path, outdir):
    """Merge a system profile with its `inherits` parents (child wins) into one json under outdir and return that path.
    Orca's CLI loads a profile file as-is, so without this every inherited value (bed size, skirt, brim, temperatures)
    silently falls back to a default."""
    import json
    out = os.path.join(tempfile.mkdtemp(dir=outdir), "flat-" + os.path.basename(path))   # two profiles can share a file name
    with open(out, "w") as f:
        json.dump(resolve_profile(path), f)
    return out


def flatten_for_cli(machine, process, filament, outdir):
    """The three profiles as flat jsons under outdir, ready for --load-settings / --load-filaments.
    Orca's CLI does not resolve a system profile's `inherits` chain (16 Sep 2026: the A1 machine json inherits
    printable_area 256x256, but the CLI sliced on the 200x200 default bed, so wide parts failed with -102/-50), so each
    is flattened into one json first.
    A vendor that pairs profiles by a condition on the machine (Prusa: printer_notes=~/.*MK4S.*/) leaves the process's
    compatible_printers EMPTY. The CLI does not evaluate the condition: it only looks the machine's name up in that
    list, and refuses with exit -17 (measured 11 Oct 2026 on "0.20mm SPEED @MK4S 0.4"). So an EMPTY list is filled
    with the machine being sliced; a process that names its printers is still held to them."""
    import json
    machine, process, filament = (flatten_profile(p, outdir) for p in (machine, process, filament))
    with open(process) as f:
        proc = json.load(f)
    if not proc.get("compatible_printers"):
        with open(machine) as f:
            proc["compatible_printers"] = [json.load(f)["name"]]
        with open(process, "w") as f:
            json.dump(proc, f)
    return machine, process, filament


def load_any(path):
    if path.lower().endswith((".step", ".stp")):
        from build123d import import_step, export_stl
        fd, tmp = tempfile.mkstemp(suffix=".stl"); os.close(fd)
        export_stl(import_step(path), tmp, tolerance=0.01, angular_tolerance=0.1)
        m = trimesh.load(tmp, force="mesh"); os.unlink(tmp)
        return m
    return trimesh.load(path, force="mesh")


def parse_hours(time_str):
    """'21m 38s' / '2h 51m 3s' / '15h 14m 45s' / '1d 2h 3m' -> float hours."""
    units = {"d": 24, "h": 1, "m": 1 / 60, "s": 1 / 3600}
    total = 0.0
    for value, unit in re.findall(r"(\d+)\s*([dhms])", time_str):
        total += int(value) * units[unit]
    return total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("--nozzle", default="0.4")
    ap.add_argument("--machine",
                    help="full path to any vendor's machine profile (default: the Bambu Lab A1 at --nozzle)")
    ap.add_argument("--process", default="0.20mm Standard @BBL A1",
                    help="a BBL process profile name, or a full path to any vendor's process profile")
    ap.add_argument("--filament", default="Generic PLA @BBL A1",
                    help="a BBL filament profile name, or a full path to any vendor's filament profile")
    ap.add_argument("--max-hours", type=float, default=None)
    ap.add_argument("--max-grams", type=float, default=None)
    ap.add_argument("--allow-open", action="store_true",
                    help="slice a non-watertight mesh as-is (a part you did not model); WARNs instead of FAILing")
    ap.add_argument("--supports", choices=["none", "tree", "normal"], default="none",
                     help="enable supports for this slice (default none)")
    ap.add_argument("--bridges-free", action="store_true",
                    help="with --supports: normal(auto) supports that skip bridges, so only overhangs get them")
    ap.add_argument("--infill", type=int, default=None, help="sparse infill percent (default: the process profile's)")
    ap.add_argument("--walls", type=int, choices=range(1, 21), metavar="1..20", default=None,
                    help="wall loops (default: the process profile's)")
    a = ap.parse_args()

    problem = orca.problem(ORCA_BIN, PROFILES_ROOT)
    own = all(p and os.path.isfile(p) for p in (a.machine, a.process, a.filament))     # full paths need no profile folder
    if problem and not (ORCA_BIN and own):
        print(problem)
        sys.exit(2)

    m = slop.clean(load_any(a.model))
    if not m.is_watertight and a.allow_open:
        print("WARN: mesh is not watertight — slicing it as-is (--allow-open); OrcaSlicer repairs what it can.")
    elif not m.is_watertight:
        print("FAIL: mesh is not watertight/manifold — refusing to slice. OrcaSlicer will slice a "
              "broken mesh WITHOUT complaint, so this gate catches it upstream. Fix the geometry "
              "(see verify_model.py) before slicing.")
        sys.exit(1)

    # is_watertight passes each shell individually — it does NOT catch two
    # separate watertight bodies that self-intersect (e.g. embedded
    # multi-colour text/parts). WARN only: an embedded shell is often
    # legitimate (the slicer merges overlapping shells at slice time).
    if m.body_count > 1:
        bodies = m.split(only_watertight=False)
        sum_vol = sum(b.volume for b in bodies if b.is_watertight)
        try:
            union_vol = trimesh.boolean.union(bodies, check_volume=False).volume
        except Exception:
            union_vol = None
        if union_vol is not None and sum_vol > 0 and union_vol < 0.999 * sum_vol:
            print(f"WARN: {m.body_count} shells overlap — union volume {union_vol:.2f}mm^3 vs "
                  f"sum-of-bodies {sum_vol:.2f}mm^3. Fine for text/colour parts embedded in the "
                  "body (the slicer merges overlapping shells); check it's intended otherwise.")

    with tempfile.TemporaryDirectory() as outdir:
        machine = a.machine or os.path.join(PROFILES, "machine", f"Bambu Lab A1 {a.nozzle} nozzle.json")
        process = a.process if a.process.endswith(".json") else os.path.join(PROFILES, "process", f"{a.process}.json")
        filament = a.filament if a.filament.endswith(".json") else os.path.join(PROFILES, "filament", f"{a.filament}.json")
        label = (f"A1 {a.nozzle}nozzle" if not a.machine else os.path.basename(machine)[:-5]) + " / " + " / ".join(
            os.path.basename(p)[:-5] if p.endswith(".json") else p for p in (a.process, a.filament))
        for p in (machine, process, filament):
            if not os.path.exists(p):
                print(f"FAIL: profile not found: {p}")
                sys.exit(1)
        machine, process, filament = flatten_for_cli(machine, process, filament, outdir)

        import json
        if a.infill is not None or a.walls is not None:   # into `process` itself, so the no-support re-slice below gets it too
            with open(process) as f:
                merged = json.load(f)
            if a.infill is not None:
                merged["sparse_infill_density"] = f"{a.infill}%"
            if a.walls is not None:
                merged["wall_loops"] = str(a.walls)
            with open(process, "w") as f:
                json.dump(merged, f)

        settings = f"{machine};{process}"
        if a.supports != "none":
            merged = json.load(open(process))
            merged["enable_support"] = "1"
            merged["support_type"] = f"{a.supports}(auto)"
            if a.bridges_free:   # tree supports ignore bridge_no_support; max_bridge_length did not free the coupons (intent only)
                merged.update(support_type="normal(auto)", bridge_no_support="1", max_bridge_length="10")
            support_process = os.path.join(outdir, "process_with_supports.json")
            with open(support_process, "w") as f:
                json.dump(merged, f)
            settings = f"{machine};{support_process}"

        cmd = [
            ORCA_BIN, "--datadir", os.path.join(outdir, "datadir"),
            "--load-settings", settings,
            "--load-filaments", filament,
            "--slice", "0",
            "--export-3mf", "sliced.3mf",
            "--outputdir", outdir,
            os.path.abspath(a.model),
        ]
        if shutil.which("xvfb-run"):
            cmd = ["xvfb-run", "-a"] + cmd

        proc = subprocess.run(cmd, cwd=outdir, capture_output=True, text=True, timeout=1200)
        gcode_path = os.path.join(outdir, "plate_1.gcode")
        if proc.returncode != 0 or not os.path.exists(gcode_path):
            print("FAIL: slice did not produce gcode.")
            print(proc.stdout[-2000:]); print(proc.stderr[-2000:])
            sys.exit(1)

        gcode = open(gcode_path, "r", errors="ignore").read()
        # Bambu's gcode header says "total estimated time: 21m 38s"; every other flavour "estimated printing time (normal mode) = 38m 38s"
        time_m = (re.search(r"total estimated time:\s*([\ddhms ]+)", gcode)
                  or re.search(r"estimated printing time \(normal mode\)\s*=\s*([\ddhms ]+)", gcode))
        fil_g = re.search(r"filament used \[g\]\s*=\s*([\d.]+)", gcode)
        fil_cm3 = re.search(r"filament used \[cm3\]\s*=\s*([\d.]+)", gcode)
        print(f"file: {a.model}")
        print(f"profile: {label}")
        print(f"supports: {a.supports}")
        time_str = time_m.group(1).strip() if time_m else "unknown"
        print(f"estimated print time: {time_str}")
        fil = f"{fil_g.group(1)}g" if fil_g else (f"{fil_cm3.group(1)}cm3" if fil_cm3 else "unknown")
        print(f"filament: {fil}")

        # "supports: tree" above is just this script's own flag echoed back —
        # it says nothing about whether the slicer actually emitted support
        # material. Count the support feature blocks OrcaSlicer writes into
        # the gcode itself so the gate can't false-PASS on a slice that never
        # generated supports (e.g. geometry didn't need them despite the flag).
        support_blocks = len(re.findall(r"^;\s*(?:FEATURE:\s*Support|TYPE:Support)", gcode, re.MULTILINE))
        print(f"support feature blocks: {support_blocks}")
        if a.supports != "none" and a.bridges_free and support_blocks > 0:     # where they are (support_spots.py)
            from print_engineer import support_spots
            for spot_line in support_spots.slice_lines(gcode_path, os.path.join(outdir, "sliced.3mf")):
                print(spot_line)

        hours = parse_hours(time_str) if time_m else None
        if hours == 0:
            # An unrecognised time format (e.g. HH:MM:SS) parses to 0 and would pass --max-hours
            # silently; treat it as unknown instead.
            print(f"WARN: could not parse print time {time_str!r}; hours unknown")
            hours = None
        if fil_g:
            grams = float(fil_g.group(1))
        elif fil_cm3:
            # ponytail: PLA density (1.24 g/cm3) only — PETG is 1.27, ABS 1.04.
            grams = float(fil_cm3.group(1)) * 1.24
        else:
            grams = None

        support_grams = 0.0 if support_blocks == 0 else None
        if a.supports != "none" and support_blocks > 0 and grams is not None:
            # Best-effort: re-slice with supports off to report the filament delta — only when the
            # slicer actually emitted support material (one slice, not two, when it needed none).
            # Skip silently if the baseline slice itself fails.
            try:
                base_out = os.path.join(outdir, "baseline")
                os.makedirs(base_out, exist_ok=True)
                base_cmd = [
                    ORCA_BIN, "--datadir", os.path.join(outdir, "datadir"),
                    "--load-settings", f"{machine};{process}",
                    "--load-filaments", filament,
                    "--slice", "0",
                    "--export-3mf", "sliced.3mf",
                    "--outputdir", base_out,
                    os.path.abspath(a.model),
                ]
                if shutil.which("xvfb-run"):
                    base_cmd = ["xvfb-run", "-a"] + base_cmd
                base_proc = subprocess.run(base_cmd, cwd=outdir, capture_output=True, text=True, timeout=1200)
                base_gcode_path = os.path.join(base_out, "plate_1.gcode")
                if base_proc.returncode == 0 and os.path.exists(base_gcode_path):
                    base_gcode = open(base_gcode_path, "r", errors="ignore").read()
                    base_fil_g = re.search(r"filament used \[g\]\s*=\s*([\d.]+)", base_gcode)
                    base_fil_cm3 = re.search(r"filament used \[cm3\]\s*=\s*([\d.]+)", base_gcode)
                    if base_fil_g:
                        base_grams = float(base_fil_g.group(1))
                    elif base_fil_cm3:
                        base_grams = float(base_fil_cm3.group(1)) * 1.24
                    else:
                        base_grams = None
                    if base_grams is not None:
                        print(f"filament delta vs no supports: {grams - base_grams:+.1f}g")
                        support_grams = max(0.0, grams - base_grams)
            except Exception:
                pass  # reported as "support grams: unknown" below
        if a.supports != "none":
            print("support grams: " + ("unknown" if support_grams is None else f"{support_grams:.1f}"))

        fails = []
        if hours is not None:
            print(f"print hours: {hours:.2f}")
            if a.max_hours is not None and hours > a.max_hours:
                fails.append(f"print hours {hours:.2f} > --max-hours {a.max_hours}")
        if grams is not None:
            print(f"material: {grams:.1f}g")
            if a.max_grams is not None and grams > a.max_grams:
                fails.append(f"material {grams:.1f}g > --max-grams {a.max_grams}")

        if fails:
            for reason in fails:
                print(f"FAIL: {reason}")
            print("RESULT: FAIL")
            sys.exit(1)

        print("RESULT: PASS")
        sys.exit(0)


if __name__ == "__main__":
    main()
