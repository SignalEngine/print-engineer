#!/usr/bin/env python3
"""Printer catalog: every 0.4 mm printer OrcaSlicer ships a profile for, with its bed and the three profiles a slice needs.

Walks <profiles>/*/machine/*.json and writes a JSON array of
  {id, brand, name, bed: [w, d, h], machine, process, filament}
`bed` is whole mm (the extent of printable_area, and printable_height); the three profiles are paths relative to the
profiles root, so the same entry works on any machine (join with printer_settings.PROFILES_ROOT).

  process  = the machine's own default print profile when it is a 0.20 mm one for this machine, else the vendor's one
             0.20 mm "Standard" profile that lists the machine.
  filament = the machine's default filament when that is a generic PLA, else the vendor's one plain generic PLA that
             lists the machine, else Orca's "Generic PLA @System".

A machine is SKIPPED, with one line on stderr, when its bed is not a rectangle (a delta's round bed has no w x d), or no
process can be picked by the rule above: never a guessed bed or profile.

Usage: printer_catalog.py [--out printers.json]     (stdout when --out is absent)
"""
import argparse, glob, json, os, re, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from print_engineer.slice_gate import PROFILES_ROOT, find_profile, resolve_profile  # noqa: E402

NOZZLE = 0.4
LAYER = 0.2
ORCA_GENERIC_PLA = os.path.join("OrcaFilamentLibrary", "filament", "Generic PLA @System.json")
# a vendor directory whose name is not how the maker's printers are named
BRANDS = {"BBL": "Bambu Lab"}


def _load(path):
    with open(path) as f:
        return json.load(f)


def _first(value):
    """Orca stores some single values as a one-item list ("default_filament_profile": ["Generic PLA"])."""
    return (value[0] if value else None) if isinstance(value, list) else value


def _num(value):
    try:
        return float(_first(value))
    except (TypeError, ValueError):
        return None


def bed_of(machine):
    """[w, d, h] in whole mm, or None when the bed is not an axis-aligned rectangle or the height is missing."""
    area = machine.get("printable_area")
    if isinstance(area, str):
        area = area.split(",")
    try:
        pts = [tuple(float(n) for n in p.split("x")) for p in area or []]
        height = float(machine.get("printable_height"))
    except (TypeError, ValueError, AttributeError):
        return None
    if len(pts) != 4 or any(len(p) != 2 for p in pts):
        return None
    xs, ys = sorted({p[0] for p in pts}), sorted({p[1] for p in pts})
    if len(xs) != 2 or len(ys) != 2 or {(x, y) for x in xs for y in ys} != set(pts):
        return None
    bed = [int(round(xs[1] - xs[0])), int(round(ys[1] - ys[0])), int(round(height))]
    return bed if all(v > 0 for v in bed) else None


def _instances(directory):
    """Every usable (instantiation: true) profile in a vendor directory and its sub-folders, resolved: [(path, merged)]."""
    out = []
    for path in sorted(glob.glob(os.path.join(directory, "**", "*.json"), recursive=True)):
        try:
            if _load(path).get("instantiation") != "true":
                continue
            out.append((path, resolve_profile(path)))
        except (OSError, ValueError):
            continue
    return out


def pick_process(machine, vendor_dir, processes):
    """(path, why) or (None, reason)."""
    name = machine["name"]
    is_layer = lambda p: _num(p.get("layer_height")) == LAYER
    default = _first(machine.get("default_print_profile"))
    path = find_profile(os.path.join(vendor_dir, "process"), default) if default else None
    if path:
        try:
            prof = resolve_profile(path)
        except (OSError, ValueError):
            prof = None
        listed = prof.get("compatible_printers") if prof else None
        # no list = the vendor matches by a condition on the machine (Prusa): its own default is taken at its word
        if prof and is_layer(prof) and (not listed or name in listed):
            return path, "default"
    standard = [p for p, prof in processes if is_layer(prof) and name in (prof.get("compatible_printers") or [])
                and "standard" in (prof.get("name") or "").lower()]
    if len(standard) == 1:
        return standard[0], "standard"
    return None, f"no 0.20 mm process: default {default!r} is not one for it, and {len(standard)} 'Standard' profiles list it"


def _plain_generic_pla(profile_name, vendor):
    """True for "Generic PLA", "Generic PLA @BBL A1", "Creality Generic PLA @Ender-3V3-all"; False for Silk, Matte, CF, High Speed."""
    base = profile_name.split("@")[0].strip()
    if base.lower().startswith(vendor.lower() + " "):
        base = base[len(vendor) + 1:]
    return base.lower() == "generic pla"


def pick_filament(machine, vendor, vendor_dir, filaments):
    name = machine["name"]
    is_pla = lambda f: _first(f.get("filament_type")) == "PLA"
    default = _first(machine.get("default_filament_profile"))
    path = find_profile(os.path.join(vendor_dir, "filament"), default) if default else None
    if path and "generic" in default.lower():
        try:
            if is_pla(resolve_profile(path)):
                return path
        except (OSError, ValueError):
            pass
    plain = [p for p, f in filaments if is_pla(f) and name in (f.get("compatible_printers") or [])
             and _plain_generic_pla(f.get("name") or "", vendor)]
    if len(plain) == 1:
        return plain[0]
    return os.path.join(PROFILES_ROOT, ORCA_GENERIC_PLA)


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def brand_and_name(vendor, model):
    brand = BRANDS.get(vendor, vendor)
    if model.lower().startswith(brand.lower() + " ") and model[len(brand) + 1:].strip():
        return model[:len(brand)], model[len(brand) + 1:].strip()
    return brand, model


def build(root=PROFILES_ROOT, log=lambda line: print(line, file=sys.stderr)):
    found = []   # (vendor, model, machine name, entry)
    for vendor in sorted(os.listdir(root)):
        vendor_dir = os.path.join(root, vendor)
        if not os.path.isdir(os.path.join(vendor_dir, "machine")):
            continue
        processes = filaments = None
        for path, machine in _instances(os.path.join(vendor_dir, "machine")):
            if machine.get("type") != "machine" or _num(machine.get("nozzle_diameter")) != NOZZLE or not machine.get("name"):
                continue
            bed = bed_of(machine)
            if not bed:
                log(f"skipped {vendor}/{machine['name']}: bed is not a rectangle with a height")
                continue
            if processes is None:
                processes = _instances(os.path.join(vendor_dir, "process"))
                filaments = _instances(os.path.join(vendor_dir, "filament"))
            process, why = pick_process(machine, vendor_dir, processes)
            if not process:
                log(f"skipped {vendor}/{machine['name']}: {why}")
                continue
            rel = lambda p: os.path.relpath(p, root)
            found.append((vendor, machine.get("printer_model") or machine["name"], machine["name"],
                          {"bed": bed, "machine": rel(path), "process": rel(process),
                           "filament": rel(pick_filament(machine, vendor, vendor_dir, filaments))}))
    per_model = {}
    for vendor, model, _, _ in found:
        per_model[(vendor, model)] = per_model.get((vendor, model), 0) + 1
    out, ids = [], set()
    for vendor, model, machine_name, entry in found:
        # one 0.4 preset for the model: the model's own name; several (one per bed or hotend): each preset's name
        brand, name = brand_and_name(vendor, model if per_model[(vendor, model)] == 1 else machine_name)
        pid = slug(f"{brand} {name}")
        if not pid or pid in ids:
            log(f"skipped {vendor}/{machine_name}: its id {pid!r} is already taken")
            continue
        ids.add(pid)
        out.append({"id": pid, "brand": brand, "name": name, **entry})
    return sorted(out, key=lambda p: (p["brand"].lower(), p["name"].lower()))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    text = json.dumps(build(), indent=1, ensure_ascii=False) + "\n"
    if a.out:
        with open(a.out, "w") as f:
            f.write(text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
