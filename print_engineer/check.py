#!/usr/bin/env python3
"""All checks over one model folder. Usage: print-engineer check <folder>
<folder>/mates.json = [{"a": "x.stl", "b": "y.stl", "kind": "slide", "material": "PLA"}, ...], both meshes exported
in the same assembly frame. A bought part is named "bought:<name>"
and is posed by its assembly.json item. <folder>/assembly.json drives the hold check (hold.py); it may be absent only when every
mate is print-in-place. Its "chains" are the stack-up check. A "snap" mate carries strength.py's row keys instead of a
fit: it is judged on bending, not on clearance.
Sweep (sweep.py): every "motion" part, with everything glued or snapped to it, is slid through its travel at CAD size. Any overlap
FAILs ("jams") unless it lies inside an assembly.json "flex" box; there the bend is judged against the strain limit.
A motion entry may carry "sign": -1 (move the other way) and "coupled": [parts] (gear or pinion partners, never part of the
fixed body): those are not swept against, and each prints a NOTE row. NOTE does not fail the check. Gear drives are not
simulated. The min wall check is in printable.py, not here.
Prints one line per check, writes <folder>/check.json, exit 0 only if no check FAILs.
Run as a program it then writes <folder>/view.glb (view.py) and prints "VIEW <link>", on PASS and on FAIL. ENG_VIEW=0 turns that off. A failure there prints "VIEW skipped" and never changes the exit code."""
import glob
import json
import os
import urllib.parse
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from print_engineer import bought, fits, hold, slop, sweep  # noqa: E402

SNAP_CONTACT_MM = 0.01   # snap parts are modelled touching (0 mm); this only absorbs mesh noise
KEYS = ("name", "a", "b", "kind", "material", "gap", "tight", "loose", "limit_min", "limit_max", "status", "source")


def _failed(name, why, **known):
    return {**dict.fromkeys(KEYS), **known, "name": name, "status": "FAIL", "source": why}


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
        problems = bought.errors(bought.load())     # the whole registry, on every run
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
    if any(m.get("join", default) in UNPROVEN for m in rows):
        out.append(NOTE_UNPROVEN)
    return out


def run(folder):
    checks = _mates(folder)
    rows = _hold(folder, checks)
    chains = hold.chains(folder)
    swept = sweep.run(folder, checks)
    status = "PASS" if (all(c["status"] == "PASS" for c in checks + rows + chains)
                        and all(r["status"] != "FAIL" for r in swept)) else "FAIL"     # NOTE: not swept (coupled)
    return {"status": status, "checks": [{k: c[k] for k in KEYS} for c in checks], "hold": rows, "chains": chains,
            "sweep": swept, "notes": notes(folder)}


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


def main(folder, view=False):
    problem = input_error(folder)
    if problem:
        print(problem, file=sys.stderr)
        return 2
    result = run(folder)
    for c in result["checks"]:
        print(f"{c['status']} {c['name']} {c['kind']}/{c['material']} gap={c['gap']} tight={c['tight']} "
              f"loose={c['loose']} limits=[{c['limit_min']}, {c['limit_max']}] ({c['source']})")
    for r in result["hold"]:
        if r["status"] != "PASS":
            print(f"FAIL hold step={r['step']} {r['part']} {r['direction']} travel={r['travel']} "
                  f"held_by={r['held_by']} {r.get('why', '')}".rstrip())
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
          f"{sum(r['status'] != 'PASS' for r in result['hold'])}/{len(result['hold'])} hold rows failed, "
          f"{sum(r['status'] != 'PASS' for r in result['chains'])}/{len(result['chains'])} chains failed, "
          f"{sum(r['status'] == 'FAIL' for r in result['sweep'])}/{len(result['sweep'])} sweep rows failed")
    if view:
        _view(folder, result["checks"])
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    from print_engineer import cli
    sys.exit(cli.main(["check", *sys.argv[1:]]))
