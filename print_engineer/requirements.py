"""requirements.json: what a design must survive, as numbers with a source, and the rows that judge them.
A load row without "check" gives the allowed MPa and names the test piece (every such load uses the across-layer value,
because the slicer sweep may turn the part). A load row with "check" is computed by loads.py (references/loads.md).
The form is described in skills/print-engineer/references/materials.md. No file = no rows."""
import json
import math
import os
import sys

from print_engineer import loads as loadcalc, materials
from print_engineer.materials import number

RISKS = ("injury", "fire", "road", "pressure", "mains", "child", "food")
KEYS = ("consequence", "if_it_breaks", "risks", "material", "part_materials", "environment", "motion", "loads")
ENVIRONMENT = ("max_temp_c", "outdoor_sun", "humid", "source")
MOTION = ("torque_nm", "speed_rpm", "travel_mm", "cycles")
LOAD = ("part", "force_n", "stress_axis", "source")
CHECK_KEYS = {
    "snap": ("length_mm", "thickness_mm", "deflection_mm", "repeated", "shape"),
    "beam": ("length_mm", "width_mm", "thickness_mm", "force_n"),
    "pin": ("pin_d_mm", "wall_mm", "width_mm", "edge_mm", "force_n", "pin"),
    "buckling": ("length_mm", "end", "section", "force_n", "width_mm", "thickness_mm"),
    "torsion": ("torque_nm", "section"),
    "gear": ("teeth", "module_mm", "face_mm", "torque_nm", "rpm"),
    "bush": ("bore_mm", "length_mm", "force_n", "rpm", "bush"),
    "creep": ("force_n",),
}
SECTION_KEYS = {"rect": ("width_mm", "thickness_mm"), "round": ("d_mm",), "d-flat": ("d_mm",)}
CHECK_COMMON = ("part", "check", "source")
CHECK_OPTIONAL = ("layers", "allowable", "allowable_source")
ENUMS = {"shape": tuple(loadcalc.DEFLECTION_K), "pin": ("steel", "printed"), "bush": ("printed", "iglidur-G"),
         "end": tuple(loadcalc.EULER_K), "layers": ("along", "across")}
AXES = {s + "xyz"[i]: [(1 if s == "+" else -1) * (i == j) for j in range(3)] for i in range(3) for s in "+-"}
HINTS = {**dict.fromkeys([f"motion.{k}" for k in MOTION], '(a number or "none")'), "environment.max_temp_c": "(a number)",
         "loads": '(a list or "none")'}


class Refused(Exception):
    """print-engineer does not design this part; str() is the reason."""


def _clean(s):
    """One line: control and unprintable characters become \\xNN (or \\uNNNN) escapes."""
    return "".join(c if c.isprintable() else f"\\x{ord(c):02x}" if ord(c) < 256 else f"\\u{ord(c):04x}" for c in str(s))


def _need(ok, message):
    if not ok:
        raise ValueError(_clean(f"requirements.json: {message}"))


class _Duplicate(ValueError):
    pass


def _no_duplicates(pairs):
    seen = set()
    for key, _ in pairs:
        if key in seen:
            raise _Duplicate(f"requirements.json: duplicate key {_clean(key)}")
        seen.add(key)
    return dict(pairs)


def _finite(x):
    try:
        return type(x) in (int, float) and math.isfinite(x)
    except OverflowError:       # a huge JSON int
        return False


def _vector(v):
    return isinstance(v, list) and len(v) == 3 and all(_finite(c) for c in v)


def _text(x):
    return isinstance(x, str) and bool(x.strip())


def _keys(block, keys, prefix="", optional=()):
    _need(isinstance(block, dict), f"{prefix.rstrip('.') or 'the file'} must be an object")
    for k in keys:
        _need(k in block, f"{prefix}{k} missing {HINTS.get(prefix + k, '')}".rstrip())
    extra = sorted(set(block) - set(keys) - set(optional))
    _need(not extra, f"unknown key {prefix}{extra[0] if extra else ''}")


def _no_coupon(row, kind):
    """Why a coupon cannot be judged on this row (loads.py gives it no formula), else ""."""
    if kind == "creep":
        return "creep has no formula here, so a coupon cannot be judged"
    if kind == "torsion" and row["section"] == "d-flat":
        return "torsion d-flat has no formula here, so a coupon cannot be judged"
    try:
        if kind == "torsion" and row["section"] == "rect" and loadcalc.roark_key(row["width_mm"], row["thickness_mm"]) is None:
            return "torsion rect (a/b not 1, 1.5 or 2) has no formula here, so a coupon cannot be judged"
    except ArithmeticError:
        return "numbers too large to judge"
    return ""


def _check_row(row, at):
    """One loads row that has "check": its keys, enums and numbers (the rest of loads.py trusts them)."""
    _need(isinstance(row, dict), f"{at.rstrip('.')} must be an object")
    kind = row["check"]
    _need(isinstance(kind, str) and kind in CHECK_KEYS, f"{at}check must be one of {', '.join(CHECK_KEYS)}")
    keys, optional = list(CHECK_COMMON + CHECK_KEYS[kind]), list(CHECK_OPTIONAL)
    if kind == "torsion":
        _need(isinstance(row.get("section"), str) and row["section"] in SECTION_KEYS, f"{at}section must be one of {', '.join(SECTION_KEYS)}" if "section" in row
              else f"{at}section missing")
        keys += SECTION_KEYS[row["section"]]
    if kind == "gear":
        optional += ["lewis_y", "lewis_y_source"]
    _keys(row, keys, at, optional)
    _need(_text(row["part"]), f"{at}part must be a part name")
    _need(_text(row["source"]), f"{at}source is empty")
    for k, allowed in ENUMS.items():
        _need(k not in row or isinstance(row[k], str) and row[k] in allowed, f"{at}{k} must be one of {', '.join(allowed)}")
    if kind == "buckling":
        _need(row["section"] == "rect", f"{at}section must be rect")
    if kind == "snap":
        _need(isinstance(row["repeated"], bool), f"{at}repeated must be true or false")
    for k in row:
        if k.endswith(("_mm", "_nm", "_n")) or k in ("teeth", "rpm", "allowable", "lewis_y"):
            _need(_finite(row[k]) and row[k] > 0, f"{at}{k} must be a number above 0")
    _need("teeth" not in row or type(row["teeth"]) is int, f"{at}teeth must be a whole number of 1 or more")
    _need(("allowable" in row) == ("allowable_source" in row) and ("allowable_source" not in row or _text(row["allowable_source"])),
          f"{at}{kind}: coupon needs both allowable and allowable_source")
    _need(("lewis_y" in row) == ("lewis_y_source" in row), f"{at}lewis_y and lewis_y_source come together")
    _need("lewis_y_source" not in row or _text(row["lewis_y_source"]), f"{at}lewis_y_source is empty")
    if "allowable" in row:
        why = _no_coupon(row, kind)
        _need(not why, f"{at}{kind}: allowable cannot be used here: {why}")


def load(folder):
    """The checked form, None when there is no file. Raises ValueError (one line) on the first problem."""
    path = os.path.join(folder, "requirements.json")
    if not os.path.lexists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            req = json.load(f, object_pairs_hook=_no_duplicates)
    except _Duplicate:
        raise
    except RecursionError as e:
        raise ValueError("requirements.json: nested too deeply") from e
    except OSError as e:        # a link to a file that is gone, a folder, no permission: never "no file"
        raise ValueError("requirements.json: cannot be read") from e
    except ValueError as e:
        raise ValueError("requirements.json: not valid JSON") from e
    _keys(req, KEYS)
    _need(req["consequence"] in ("low", "medium", "high"), "consequence must be low, medium or high")
    _need(_text(req["if_it_breaks"]), "if_it_breaks must say what happens")
    _need(isinstance(req["risks"], list) and all(r in RISKS for r in req["risks"]),
          f"risks must be a list from {', '.join(RISKS)}")
    known = materials.names()
    _need(req["material"] in known, f"material must be one of {', '.join(known)}")
    _need(isinstance(req["part_materials"], dict), 'part_materials must be an object, {} for none')
    for part, material in req["part_materials"].items():
        _need(material in known, f"part_materials.{part} must be one of {', '.join(known)}")
    env = req["environment"]
    _keys(env, ENVIRONMENT, "environment.")
    _need(_finite(env["max_temp_c"]), "environment.max_temp_c must be a number")
    for k in ("outdoor_sun", "humid"):
        _need(isinstance(env[k], bool), f"environment.{k} must be true or false")
    _need(_text(env["source"]), "environment.source is empty")
    motion = req["motion"]
    _keys(motion, (*MOTION, "source"), "motion.")
    for k in MOTION:
        _need(motion[k] == "none" or _finite(motion[k]) and motion[k] >= 0, f'motion.{k} must be a number >= 0 or "none"')
    _need(_text(motion["source"]) or motion["source"] == "" and all(motion[k] == "none" for k in MOTION),
          "motion.source is empty")
    _need(req["loads"] == "none" or isinstance(req["loads"], list), 'loads must be a list or "none"')
    for i, row in enumerate(req["loads"] if req["loads"] != "none" else []):
        at = f"loads[{i}]."
        if isinstance(row, dict) and "check" in row:
            _check_row(row, at)
            continue
        _keys(row, LOAD, at)
        _need(_text(row["part"]), f"{at}part must be a part name")
        _need(_finite(row["force_n"]) and row["force_n"] > 0, f"{at}force_n must be a number above 0")
        axis = row["stress_axis"]       # an all-zero axis gets its own FAIL row, which names the part
        _need(_vector(axis) or isinstance(axis, str) and axis in AXES, f"{at}stress_axis must be one of {' '.join(AXES)} or 3 numbers")
        _need(_text(row["source"]), f"{at}source is empty")
    return req


def safety_factor(req):
    # research ST b8 proposal (UFL handout + course slides), INFER: low 2, medium 4, high refused
    if req["risks"] or req["consequence"] == "high":
        raise Refused(", ".join(req["risks"]) or "high")
    return {"low": 2, "medium": 4}[req["consequence"]]


def mate_factor(folder):
    """The safety factor a snap mate's force check uses: None without a requirements.json, or when it is bad or refused."""
    try:
        req = load(folder)
        return None if req is None else safety_factor(req)
    except (ValueError, Refused):
        return None


def allowable(material, layers, req):
    """(allowed MPa, "XY 59 MPa / SF 2 (source)")."""
    mpa, text = materials.strength(material, layers)
    factor = safety_factor(req)
    value, _, source = text.partition(" (")
    return mpa / factor, f"{value} / SF {factor} ({source}"


def _readable(folder, name):
    """The file's JSON, None when it is missing, False when it is not valid JSON."""
    try:
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError):
        return False


def _printed(folder):
    """(print.json "parts", the problem): parts None when there is no print.json; a file with no readable parts has none."""
    if not os.path.lexists(os.path.join(folder, "print.json")):
        return None, None
    data = _readable(folder, "print.json")      # None here is a JSON null or a link to nothing, never "absent"
    if not isinstance(data, dict):
        return {}, "print.json: not a JSON object (or not valid JSON)"
    parts = data.get("parts")
    return (parts if isinstance(parts, dict) else {}), None


def _exported(folder, part, entry):
    """The settings export prints `part` with: a saved sweep.json winner beats print.json (export._winner), also under a
    joined job's name. Infill is None (the pin check asks for a test piece) unless print.json and the saved winner agree,
    because finish checks before it resweeps and export may print either one."""
    entry = entry if isinstance(entry, dict) else {}
    if not os.path.lexists(os.path.join(folder, "sweep.json")):
        return entry
    from print_engineer import jobs
    data = _readable(folder, "sweep.json")
    try:
        names = [j["name"] for j in jobs.read(folder) if part in j["members"]] or [part]
    except (ValueError, OSError, KeyError, TypeError, AttributeError):
        names = [part]
    try:
        rowset = data["parts"][names[0]]
        row = rowset["rows"][rowset["winner"]]
        agreed = row.get("status") == "PASS" and row["infill"] == entry.get("infill")     # finish checks before it resweeps
        return {**entry, "infill": row["infill"] if agreed else None}
    except (KeyError, IndexError, TypeError, AttributeError):       # any odd shape: infill unknown, test piece
        return {**entry, "infill": None}


def _stock(folder):
    """The names declared as stock in assembly.json: cut from filament, not sliced (check judges the declaration)."""
    data = _readable(folder, "assembly.json")
    stock = data.get("stock") if isinstance(data, dict) else None
    return stock if isinstance(stock, dict) else {}


def _added(folder):
    """The part names assembly.json steps add (a bought: part has no printed material); {} for a missing or odd file."""
    data = _readable(folder, "assembly.json")
    steps = data.get("steps") if isinstance(data, dict) else None
    adds = [p.get("part") if isinstance(p, dict) else p for s in steps if isinstance(s, dict) and isinstance(s.get("add"), list)
            for p in s["add"]] if isinstance(steps, list) else []
    return {p for p in adds if isinstance(p, str) and not p.startswith("bought:")}


def _mated(folder):
    """The part names mates.json joins (a and b; not bought:); empty for a missing or odd file."""
    mates = _readable(folder, "mates.json")
    names = [m.get(k) for m in mates if isinstance(m, dict) for k in ("a", "b")] if isinstance(mates, list) else []
    return {n for n in names if isinstance(n, str) and not n.startswith("bought:")}


def _list(v):
    return f"[{', '.join(number(c) for c in v)}]"


def _load_row(row, printed, req):
    part, axis = row["part"], row["stress_axis"]
    axis = AXES[axis] if isinstance(axis, str) else axis
    if printed is not None and part not in printed:
        return "FAIL", f"layers {part}: not a part of this design"
    if not any(axis):
        return "FAIL", f"layers {part}: stress_axis is all 0"
    # export may turn the part (slice-sweep); print.json has no fixed-orientation key, so the weaker across-layer value is used
    mpa, text = allowable(req["part_materials"].get(part, req["material"]), "across", req)
    return "NOTE", (f"layers {part}: {number(row['force_n'])} N, stress axis {_list(axis)} across layers "
                    f"(the slicer sweep may turn the part): allowed {number(mpa)} MPa = {text}; "
                    "stress not computed: give the row a \"check\" (references/loads.md); test piece: standing-hook pull")


def _mate_rows(folder, req):
    mates = _readable(folder, "mates.json")
    for m in mates if isinstance(mates, list) else []:
        if not (isinstance(m, dict) and "material" in m and all(isinstance(m.get(k), str) for k in ("a", "b"))):
            continue        # check reports a malformed mate
        name, says = f"mate {m['a']}~{m['b']}", m["material"]
        flexing = (m["a"],) if m.get("kind") == "snap" else (m["a"], m["b"])     # strength.py flexes part a only
        given = {p: req["part_materials"].get(p, req["material"]) for p in flexing if not p.startswith("bought:")}
        if says not in materials.names():
            yield f"{name} says {says}: no material row; known: {', '.join(materials.names())}"
        elif given and says not in given.values():
            yield f"{name} says {says}; requirements.json gives {' and '.join(f'{p} {g}' for p, g in given.items())}"


def _choices(hot):
    out = []
    for name in materials.names():
        r, (limit, _) = materials.row(name), materials.heat(name)
        # at or above the limit is a FAIL for every kind; below a Tg is only a NOTE (Tg is not a load limit)
        status = "NOTE" if limit is None else "FAIL" if hot >= limit else "NOTE" if r["heat_kind"] == "Tg" else "PASS"
        heat = "not sourced" if limit is None else f"{number(limit)} C {r['heat_kind']}"
        z = number(materials.strength(name, "across")[0]) + (f" ({materials.Z_DEFAULT} x XY, INFER)" if r["z_mpa"] is None else "")
        out.append((status, f"choose {name}: heat {heat}; XY {number(r['xy_mpa'])} / Z {z} MPa"))
    if all(status != "PASS" for status, _ in out):
        out.append(("NOTE", "choose none: no printed material passes heat: use a bought metal part (research P5)"))
    return out


def rows(folder, chooser=False):
    """[{"status": PASS|FAIL|NOTE, "kind", "text"}], [] without a requirements.json. Never raises on a bad file."""
    out = []

    def add(status, kind, text):
        out.append({"status": status, "kind": kind, "text": _clean(text)})

    try:
        req = load(folder)
    except ValueError as e:
        add("FAIL", "file", str(e))
        return out
    if req is None:
        return out
    try:
        factor = safety_factor(req)
    except Refused as e:
        add("FAIL", "consequence", f"consequence refused ({e}): print-engineer does not design parts whose failure can injure "
            "someone, start a fire, or involve a road vehicle, pressure, mains power, a child or food; use a certified bought part")
        return out
    basis = {2: "research ST b8 proposal, INFER", 4: "INFER: research proposal"}[factor]
    add("PASS", "consequence", f"consequence {req['consequence']}: safety factor {factor} ({basis})")
    env, loads = req["environment"], req["loads"]
    hot, hot_c = env["max_temp_c"], number(env["max_temp_c"])
    (printed, bad), stock = _printed(folder), _stock(folder)
    if bad:
        add("FAIL", "print", bad)
    pm = req["part_materials"]
    # every part of the design: print.json parts, assembly.json stock, the parts its steps add and the parts mates.json joins (not bought:)
    others = _added(folder) | _mated(folder)
    printed_parts = set(printed or ()) | (others - set(stock))
    # None: no print.json and no other file names a part, so names cannot be judged
    known = printed_parts | set(stock) if printed is not None or printed_parts or stock else None
    # the default counts when any part has no override; with no parts known at all it stays in (with the unstocked overrides)
    sliced = {pm.get(p, req["material"]) for p in printed_parts} if printed_parts else {req["material"], *(m for p, m in pm.items() if p not in stock)}
    used = sorted(sliced | {pm.get(p, req["material"]) for p in stock} | {m for p, m in pm.items() if p in stock})
    data = {name: materials.row(name) for name in used}
    for name in used:
        limit, text = materials.heat(name)
        if limit is None:
            add("NOTE", "heat", f"heat {name}: no sourced softening temperature; test piece: hang the real load at {hot_c} C for 1 week")
        elif hot >= limit:
            add("FAIL", "heat", f"heat {name}: {hot_c} C is not below {number(limit)} C ({text})")
        elif data[name]["heat_kind"] == "Tg":
            add("NOTE", "heat", f"heat {name}: no sourced HDT; heat under load not proven (Tg {number(limit)} C; {materials.short(data[name]['heat_source'])}); "
                f"test piece: hang the real load at {hot_c} C for 1 week")
        else:
            add("PASS", "heat", f"heat {name}: {hot_c} C is below {number(limit)} C ({text})")
    if any(req["motion"][k] != "none" for k in ("torque_nm", "speed_rpm")):
        add("NOTE", "motion", "motor or friction heat: put the measured surface temperature in environment.max_temp_c")
    for name in used if env["outdoor_sun"] else []:
        if data[name]["uv_note"]:
            add("NOTE", "uv", f"uv {name}: {materials.short(data[name]['uv_note'])}; research P5 picks ASA for outdoor parts")
        elif name != "ASA":
            add("NOTE", "uv", f"uv {name}: no sourced outdoor data")
    for name in used if env["humid"] else []:
        if data[name]["humid_note"]:
            add("NOTE", "humid", f"humid {name}: {materials.short(data[name]['humid_note'])}; test piece: dry vs wet coupon")
    for part in req["part_materials"] if known is not None else []:
        if part not in known:
            add("FAIL", "part", f"part_materials {part}: not a part of this design")
    if loads == "none":
        add("NOTE", "loads", "no loads declared")
    elif loads:
        creep = "".join(f"; {materials.short(r['creep_note'])}" for r in data.values() if r["creep_note"])
        add("NOTE", "creep", "creep: a steady load on a printed part has no sourced safe stress (research W3); test piece: "
            f"hang the real load 1 week at {hot_c} C and measure the sag{creep}")
        for row in loads:
            if "check" not in row:
                status, text = _load_row(row, known, req)
                add(status, "layers", text)
                continue
            part = row["part"]
            if known is not None and part not in known:
                add("FAIL", "load", f"load {part}: not a part of this design")
                continue
            status, text = loadcalc.judge(row, pm.get(part, req["material"]), factor, env["max_temp_c"],
                                          _exported(folder, part, printed.get(part) if isinstance(printed, dict) else None))
            add(status, "load", text)
            if row.get("layers") == "along":
                add("NOTE", "load", f"load {part}: layers along is your claim: not checked against the export orientation")
    for text in _mate_rows(folder, req):
        add("FAIL", "mate", text)
    for name in sorted(sliced):
        if name != "PLA":
            add("NOTE", "slicer", f"slicer: slicing uses the --printer filament, not {name}; give --printer a project made with "
                f"\"{data[name]['a1_filament']}\" (not automatic yet)")
    for status, text in _choices(hot) if chooser else []:
        add(status, "choose", text)
    return out


def main(folder):
    found = rows(folder, chooser=True)
    if not found or found[0]["kind"] == "file":
        print(found[0]["text"] if found else "requirements.json: missing (see references/materials.md)", file=sys.stderr)
        return 2
    judged = [r for r in found if r["kind"] != "choose"]
    for r in found:
        if r["kind"] == "choose":
            print(f"CHOOSE {r['status']} {r['text']}")
    for r in judged:
        print(f"{r['status']} req {r['text']}")
    return 1 if any(r["status"] == "FAIL" for r in judged) else 0
