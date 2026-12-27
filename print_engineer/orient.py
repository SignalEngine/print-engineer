"""Which way up should one part print? The six axis-aligned poses, each judged by printable.check_part.
Rank: PASS, fewest support blocks, largest bed contact, lowest height, then the order of POSES."""
import json
import os
import sys

import trimesh

from print_engineer import jobs, names, printable, printers, report

POSES = (("+z", [0, 0, 1]), ("-z", [0, 0, -1]), ("+x", [1, 0, 0]),
         ("-x", [-1, 0, 0]), ("+y", [0, 1, 0]), ("-y", [0, -1, 0]))


def rank(row):
    blocks, bed = row["support_blocks"], row["bed_contact_mm2"]
    return (row["status"] != "PASS", float("inf") if blocks is None else blocks, -(bed or 0), row["height_mm"],
            row["order"])


def poses(path, profile=(), settings=None):
    """The six judged poses, best first, each sliced at `settings` (the part's print.json walls and infill)."""
    extents = trimesh.load(path, force="mesh").extents
    rows = []
    for order, (name, up) in enumerate(POSES):
        height = round(float(extents["xyz".index(name[1])]), 2)
        rows.append({**printable.check_part(path, {**(settings or {}), "up": up}, None, profile), "pose": name, "up": up,
                     "height_mm": height, "order": order})
    return sorted(rows, key=rank)


def _write(path, up):
    target = os.path.join(os.path.realpath(os.path.dirname(path) or "."), "print.json")
    data = {"parts": {}}
    if os.path.exists(target):
        with open(target, encoding="utf-8") as f:
            data = json.load(f)
    data["parts"].setdefault(os.path.basename(path), {})["up"] = up
    report.write_text(target, json.dumps(data, indent=1) + "\n")


def main(path, printer=None, write=False):
    try:
        if not os.path.isfile(path):
            raise printers.SetupError(f"{path}: no such file")
        name = os.path.basename(path)
        problem = names.plus_problem(name, "print.json")
        if problem:
            raise printers.SetupError(problem)
        try:
            group = next((g for g in jobs.joined(os.path.realpath(os.path.dirname(path) or ".")) if name in g), None)
        except ValueError:
            group = None        # mates.json is judged by check, not here
        if group:
            raise printers.SetupError(f"{name} prints joined in the job {'+'.join(group)}: orient does not guess, "
                                      "set its up in print.json by hand")
        settings = {}
        target = os.path.join(os.path.realpath(os.path.dirname(path) or "."), "print.json")
        try:
            if os.path.exists(target):
                with open(target, encoding="utf-8") as f:
                    parts = json.load(f)["parts"]
                entry = parts.get(name, {})
                if not isinstance(entry, dict):     # _write sets entry["up"]: check that shape, not less
                    raise TypeError("entry is not an object")
                settings = {k: entry[k] for k, _, _ in jobs.SETTINGS if k in entry}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            if write:       # fail before six slices, not after them
                raise printers.SetupError("print.json: not a readable parts list") from None
        problem = jobs.settings_problem(name, settings)
        if problem:
            raise printers.SetupError(problem)
        with printers.chosen(printer) as (profile, label):
            print(f"printer: {label}", flush=True)
            rows = poses(path, profile, settings)
    except printers.SetupError as e:
        print(e, file=sys.stderr)
        return 2
    print("up  result  support_blocks  bed_contact_mm2  height_mm")
    for r in rows:
        print(f"{r['pose']:<3} {r['status']:<7} {str(r['support_blocks']):<15} {str(r['bed_contact_mm2']):<16} "
              f"{r['height_mm']}  {r['reason']}".rstrip())
    best = rows[0]
    if best["status"] != "PASS":
        if any(r["status"] == "TIMEOUT" for r in rows):
            print(f"TIMEOUT: no pose passed in time\n{printable.more_time()}")
            return 3
        print("FAIL: no pose prints without a problem")
        return 1
    print("print.json: " + json.dumps({os.path.basename(path): {"up": best["up"]}}))
    if write:
        _write(path, best["up"])
        print("written to print.json")
    return 0
