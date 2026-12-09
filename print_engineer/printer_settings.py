#!/usr/bin/env python3
"""Print settings for any printer in the catalog, as one Bambu/Orca project_settings.config.

Flattens a machine, a process and a filament profile (each with its whole `inherits` chain) into one file of the same
shape as the Metadata/project_settings.config inside a saved project 3MF: it opens in Bambu Studio
or OrcaSlicer with that printer, its bed and its print settings already chosen.

Usage: printer_settings.py --machine M.json --process P.json --filament F.json --out project_settings.config
  Each path is absolute, or relative to OrcaSlicer's profiles directory (how printers.json stores them).
"""
import argparse, json, os, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from print_engineer.slice_gate import PROFILES_ROOT, resolve_profile  # noqa: E402

# what a profile says about ITSELF, not a setting: the project file has its own
BOOKKEEPING = ("name", "from", "type", "setting_id", "instantiation", "description", "compatible_printers",
               "compatible_printers_condition", "compatible_prints", "compatible_prints_condition", "renamed_from")


def _profile(path):
    path = path if os.path.isabs(path) else os.path.join(PROFILES_ROOT, path)
    return resolve_profile(path)


def build(machine_path, process_path, filament_path):
    machine, process, filament = _profile(machine_path), _profile(process_path), _profile(filament_path)
    out = {}
    for profile in (machine, process, filament):
        out.update({k: v for k, v in profile.items() if k not in BOOKKEEPING})
    if not out.get("printable_area") or not out.get("printable_height"):
        raise ValueError(f"{machine_path} resolves to no bed")
    out.update({"name": "project_settings", "from": "project",
                "printer_settings_id": machine["name"], "print_settings_id": process["name"],
                "filament_settings_id": [filament["name"]], "default_filament_profile": [filament["name"]],
                "default_print_profile": process["name"],
                # three presets, none changed from the vendor's own: nothing for the slicer to flag as modified
                "different_settings_to_system": ["", "", ""], "inherits_group": ["", "", ""]})
    if filament.get("filament_id"):
        out["filament_ids"] = [filament["filament_id"]]
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    for flag in ("--machine", "--process", "--filament", "--out"):
        ap.add_argument(flag, required=True)
    a = ap.parse_args(argv)
    try:
        settings = build(a.machine, a.process, a.filament)
    except (OSError, ValueError) as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1
    with open(a.out, "w") as f:
        json.dump(settings, f, indent=4)
        f.write("\n")
    print(json.dumps({"out": a.out, "printer": settings["printer_settings_id"], "process": settings["print_settings_id"],
                      "filament": settings["filament_settings_id"][0]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
