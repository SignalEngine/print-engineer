#!/usr/bin/env python3
"""All checks over one model folder. Usage: print-engineer check <folder>
<folder>/mates.json = [{"a": "x.stl", "b": "y.stl", "kind": "slide", "material": "PLA"}, ...], both meshes exported
in the same assembly frame. A bought part is named "bought:<name>"
and is posed by its assembly.json item. <folder>/assembly.json drives the hold check (hold.py); it may be absent only when every
mate is print-in-place. A design of one printed part has "mates.json": [] and one step; it gets a NOTE. Its "chains" are the stack-up check. A "snap" mate carries strength.py's row keys instead of a
fit: it is judged on bending, not on clearance.
Sweep (sweep.py): every "motion" part, with everything glued or snapped to it, is slid through its travel at CAD size. Any overlap
FAILs ("jams") unless it lies inside an assembly.json "flex" box; there the bend is judged against the strain limit.
A motion entry may carry "sign": -1 (move the other way), "coupled": [parts] (gear or pinion partners, never part of the
fixed body): those are not swept against, and each prints a NOTE row, and "removable": true (hold checks that it can
actually slide clear of the fixed body, notes the opening direction, and requires the closing direction to stop within 1 mm).
NOTE does not fail the check. Gear drives are not
simulated. The min wall check is in printable.py, not here.
Entry (hold.ways_in): every part needs a straight way in at its step, else FAIL "no straight way in at step N"; rows in
check.json under "entry", counted in the summary line. A part that goes in by a tilt or by two moves fails (known limit).
Prints one line per check, writes <folder>/check.json, exit 0 only if no check FAILs.
Run as a program it then writes <folder>/view.glb (view.py) and prints "VIEW <link>", on PASS and on FAIL. ENG_VIEW=0 turns that off. A failure there prints "VIEW skipped" and never changes the exit code."""
import glob
import json
import os
import urllib.parse
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from print_engineer import around, bought, fits, hold, slop, sweep  # noqa: E402

SNAP_CONTACT_MM = 0.01   # snap parts are modelled touching (0 mm); this only absorbs mesh noise
KEYS = ("name", "a", "b", "kind", "material", "gap", "tight", "loose", "limit_min", "limit_max", "status", "source")


def _failed(name, why, **known):
    return {**dict.fromkeys(KEYS), **known, "name": name, "status": "FAIL", "source": why}


def _no_joints(folder):
    """Raises unless the design is one printed part made of one solid body: only then can no joint be missing."""
    try:
        steps, printed = _read_json(folder, "assembly.json")["steps"], _read_json(folder, "print.json")["parts"]
        (part,), = [step["add"] for step in steps]
        one = isinstance(printed, dict) and list(printed) == [part]
        found = hold.models(folder, (".stl", ".obj", ".3mf"))
    except (OSError, ValueError, KeyError, TypeError):
        one = False
    if not one:
        raise ValueError("no mates declared")
    if len(found) != 1 or not hold._same(os.path.join(folder, found[0]), os.path.join(folder, part)):
        raise ValueError(f"no mates declared: {part} must be the only model file in the folder, found {', '.join(found) or 'none'} "
                         "(keep a printer profile or reference model in another folder)")
    try:
        solids = [b for b in slop.load(os.path.join(folder, part)).decompose() if b.volume() > 0]    # an inner void is negative
    except Exception as e:
        raise ValueError(f"{part}: {type(e).__name__}: {e}") from e
    if len(solids) != 1:
        raise ValueError(f"no mates declared: {part} holds {len(solids)} separate bodies, export one STL per body")


def _mates(folder):
    meshes = {}

    def mesh(name):
        if name not in meshes:
            if name.startswith("bought:"):      # no mesh file: its pose is the assembly.json item (hold._read)
                try:
                    solids = hold._read(folder)[0]
                    if name not in solids:
                        raise ValueError("no assembly.json item gives its pose")
                except Exception as e:      # the row must name the part, whatever _read tripped on
                    raise ValueError(f"{name}: {type(e).__name__}: {e}") from e
                meshes[name] = solids[name]
            else:
                meshes[name] = slop.load(os.path.join(folder, name))
        return meshes[name]

    try:
        with open(os.path.join(folder, "mates.json"), encoding="utf-8") as f:
            mates = json.load(f)
        if mates == []:
            _no_joints(folder)
            return []
        if not isinstance(mates, list) or not mates:
            raise ValueError("no mates declared")
    except (OSError, ValueError) as e:
        return [_failed("mates.json", str(e))]
    checks = []
    for i, m in enumerate(mates):
        try:
            a, b, kind, material = (m[k] for k in ("a", "b", "kind", "material"))
            name = f"{a}~{b}"
            if kind == "snap":
                ma, mb = mesh(a), mesh(b)   # as every other kind: a snap on a part that is not there must not pass
                ok, text = hold.snap(m)
                gap = 0.0 if (ma ^ mb).volume() > hold.TOL else ma.min_gap(mb, slop.SEARCH_MM)
                if gap > SNAP_CONTACT_MM:   # a typed snap line must not hold a part that touches nothing
                    ok, text = False, f"snap parts do not touch: gap {gap:.3f} mm > {SNAP_CONTACT_MM} (model them touching)"
                result = {**dict.fromkeys(KEYS), "kind": kind, "material": material,
                          "status": "PASS" if ok else "FAIL", "source": text}
            else:
                result = slop.check_mate(mesh(a), mesh(b), kind, material)
        except Exception as e:  # fail closed: any unreadable entry or mesh is a FAIL line, never a skip
            checks.append(_failed(f"mate {i}", f"{type(e).__name__}: {e}"))
            continue
        checks.append(dict(result, name=name, a=a, b=b))
    return checks


def _hold(folder, checks):
    try:
        problems = bought.errors(bought.load(folder))     # the whole registry, on every run
    except (OSError, ValueError, OverflowError) as e:   # OverflowError: a huge JSON int in isfinite
        problems = [f"{type(e).__name__}: {e}"]
    rows = [hold.row(None, "bought-parts.json", None, why=p) for p in problems]
    print_in_place = bool(checks) and all(c["kind"] == "print-in-place" for c in checks)    # nothing to assemble
    if not print_in_place or os.path.exists(os.path.join(folder, "assembly.json")):
        rows += hold.run(folder, checks)
    return rows


JOINS = ("clip", "insert", "glue", "screw")
UNPROVEN = ("insert", "screw")
NOTE_UNPROVEN = "insert/screw joints: no proven size yet, not checked"
NOTE_NO_STYLE = "no join style saved: the skill asks once"
NOTE_ONE_PART = "one part, no joints: there is no fit to check"


def _read_json(folder, name):
    """The file's JSON, None when it is not there. Raises ValueError with one line when it cannot be read."""
    try:
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise ValueError(f"{name}: not valid JSON") from e


def input_error(folder):
    """One line when an input file is missing or unreadable (exit 2), else None."""
    if not os.path.isdir(folder):
        return f"{folder}: not a folder"
    try:
        mates = _read_json(folder, "mates.json")
        if mates is None:
            return "mates.json: missing"
        style = _read_json(folder, "print-engineer.json")
        if style is not None and (not isinstance(style, dict) or style.get("join") not in JOINS):
            return f'print-engineer.json: "join" must be one of {", ".join(JOINS)}'
        in_place = (isinstance(mates, list) and mates
                    and all(isinstance(m, dict) and m.get("kind") == "print-in-place" for m in mates))
        if _read_json(folder, "assembly.json") is None and not in_place:
            return "assembly.json: missing"
        for m in mates if isinstance(mates, list) else []:
            if isinstance(m, dict) and "join" in m and m["join"] not in JOINS:
                return f'mates.json: "join" must be one of {", ".join(JOINS)}'
        try:
            bought.load(folder)  # malformed user or folder registry is an input error, before any check work
        except bought.RegistryError as e:
            own = (bought._user_path(), os.path.join(os.path.realpath(folder), bought.FOLDER_FILE))
            if str(e).startswith(tuple(f"{p}:" for p in own)):
                return str(e)
            # Keep the existing check verdict for errors in the shipped registry.
    except ValueError as e:
        return str(e)
    return None


def notes(folder):
    """NOTE lines about the join style. They never change the status."""
    try:
        style = _read_json(folder, "print-engineer.json")
        mates = _read_json(folder, "mates.json")
    except ValueError:
        return []
    out = [] if style is not None else [NOTE_NO_STYLE]
    default = style.get("join") if isinstance(style, dict) else None
    rows = [m for m in mates if isinstance(m, dict)] if isinstance(mates, list) else []
    # a moving fit is no joint, so the default style does not put an insert in it; a join named on the mate still counts
    if any(m.get("join", default) in UNPROVEN and ("join" in m or m.get("kind") not in fits.MOVING_FITS) for m in rows):
        out.append(NOTE_UNPROVEN)
    return out + around.notes(folder)


def run(folder):
    checks = _mates(folder)
    rows = _hold(folder, checks)
    chains = hold.chains(folder)
    swept = sweep.run(folder, checks)
    entry = hold.ways_in(folder, checks)
    status = "PASS" if (all(c["status"] == "PASS" for c in checks + chains)
                        and all(r["status"] != "FAIL" for r in rows + swept + entry)) else "FAIL"     # NOTE: coupled, removable
    return {"status": status, "checks": [{k: c[k] for k in KEYS + ("loose_axis", "uneven_play") if k in c} for c in checks], "hold": rows, "entry": entry,
            "chains": chains, "sweep": swept, "notes": notes(folder) + ([] if checks else [NOTE_ONE_PART])}


def _view(folder, checks):
    try:
        from print_engineer import view      # here, not at the top: view imports this module
        path = os.path.join(folder, "view.glb")
        view.glb(folder, path, checks)
        url = view.link(path)
        print(f"VIEW {url}")
        if urllib.parse.urlsplit(url).hostname in ("127.0.0.1", "localhost"):
            print("VIEW is a local link: it does not open on a phone; set VIEWER_PUBLIC_URL")
    except Exception as e:      # a convenience: it never changes the check's verdict
        print(f"VIEW skipped: {type(e).__name__}: {e}")


def _uneven_play(c):
    o = c.get("uneven_play")
    if not o:
        return ""
    text = f" - it moves more along {o['axis']} ({o['play']}) than along {o['other_axis']} ({o['other']})"
    return text + (": if a pin turns in this hole, a teardrop or flat roof adds play there; keep the hole round" if c["kind"] == "rotate" else "")


def main(folder, view=False):
    problem = input_error(folder)
    if problem:
        print(problem, file=sys.stderr)
        return 2
    result = run(folder)
    for c in result["checks"]:
        print(f"{c['status']} {c['name']} {c['kind']}/{c['material']} gap={c['gap']} tight={c['tight']} "
              f"loose={c['loose']} limits=[{c['limit_min']}, {c['limit_max']}] ({c['source']})"
              + (f" loosest along {c['loose_axis']}" if "loose_axis" in c else "") + _uneven_play(c))
    for r in result["hold"]:
        if r["status"] != "PASS":
            print(f"{r['status']} hold step={r['step']} {r['part']} {r['direction']} travel={r['travel']} "
                  f"held_by={r['held_by']} {r.get('why', '')}".rstrip())
    for r in result["entry"]:
        if r["status"] != "PASS":
            print(f"{r['status']} entry step={r['step']} {r['part']} {r['why']}")
    for r in result["chains"]:
        print(f"{r['status']} chain {r['name']} play={r['play_mm']} limit={r['limit_mm']} {r.get('why', '')}".rstrip())
    for r in result["sweep"]:
        print(f"{r['status']} sweep {r['part']} worst_at={r['at_mm']} depth={r['depth_mm']} strain={r['strain_pct']}% "
              f"limit={r['limit_pct']}% {r['why']}".rstrip())
    for note in result["notes"]:
        print(f"NOTE {note}")
    for path in sorted(glob.glob(os.path.join(folder, "*.py"))):     # lint: warnings only in step 1
        try:
            for line, name, value in fits.lint(path):
                print(f"WARN lint {os.path.basename(path)}:{line} {name} = {value} (take it from fits.gap)")
        except (SyntaxError, UnicodeDecodeError) as e:
            print(f"WARN lint {os.path.basename(path)}: not parsed ({type(e).__name__})")
    with open(os.path.join(folder, "check.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)
    print(f"{result['status']}: {sum(c['status'] == 'PASS' for c in result['checks'])}/{len(result['checks'])} checks passed, "
          f"{sum(r['status'] == 'FAIL' for r in result['hold'])}/{len(result['hold'])} hold rows failed, "
          f"{sum(r['status'] == 'FAIL' for r in result['entry'])}/{len(result['entry'])} entry rows failed, "
          f"{sum(r['status'] != 'PASS' for r in result['chains'])}/{len(result['chains'])} chains failed, "
          f"{sum(r['status'] == 'FAIL' for r in result['sweep'])}/{len(result['sweep'])} sweep rows failed")
    if view:
        _view(folder, result["checks"])
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    from print_engineer import cli
    sys.exit(cli.main(["check", *sys.argv[1:]]))
