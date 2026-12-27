#!/usr/bin/env python3
"""All checks over one model folder. Usage: print-engineer check <folder>
<folder>/mates.json = [{"a": "x.stl", "b": "y.stl", "kind": "slide", "material": "PLA"}, ...], both meshes exported
in the same assembly frame. A bought part is named "bought:<name>"
and is posed by its assembly.json item. <folder>/assembly.json drives the hold check (hold.py); it may be absent only when every
mate is print-in-place. A design of one printed part has "mates.json": [] and one step; it gets a NOTE. Its "chains" are the stack-up check. A "snap" mate carries strength.py's row keys instead of a
fit: it is judged by loads.snap_mate (strain from F10 against a sourced allowable, else a test piece), not on clearance. A "screw" mate carries its screw (screws.check_mate): both holes are
probed at CAD size against references/screw-rows.json or the user's strip result, then the pull-out load if one is given.
Sweep (sweep.py): every "motion" part, with everything glued, snapped or screwed to it, is slid through its travel at CAD size. Any overlap
FAILs ("jams") unless it lies inside an assembly.json "flex" box; there the bend is judged against the strain limit.
A motion entry may carry "sign": -1 (move the other way), "coupled": [parts] (gear or pinion partners, never part of the
fixed body): those are not swept against, and each prints a NOTE row, and "removable": true (hold checks that it can
actually slide clear of the fixed body, notes the opening direction, and requires the closing direction to stop within 1 mm).
Every "hinges" entry is turned from closed to its limit, with what is glued or screwed to it, and judged the same way (worst_at in
degrees; one hinge at a time, everything else closed; pin friction is not judged).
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
from print_engineer import around, bought, fits, hold, jobs, report, requirements, screws, slop, sweep  # noqa: E402

FINE_TRIANGLES, FINE_MM = 50_000, 0.05     # no FDM printer draws a 0.05 mm difference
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
    sf = requirements.mate_factor(folder)
    checks = []
    for i, m in enumerate(mates):
        try:
            a, b, kind, material = (m[k] for k in ("a", "b", "kind", "material"))
            name = f"{a}~{b}"
            if kind == "snap":
                ma, mb = mesh(a), mesh(b)   # as every other kind: a snap on a part that is not there must not pass
                ok, text = hold.snap(m, sf)
                gap = 0.0 if (ma ^ mb).volume() > hold.TOL else ma.min_gap(mb, slop.SEARCH_MM)
                if gap > SNAP_CONTACT_MM:   # a typed snap line must not hold a part that touches nothing
                    ok, text = False, f"snap parts do not touch: gap {gap:.3f} mm > {SNAP_CONTACT_MM} (model them touching)"
                result = {**dict.fromkeys(KEYS), "kind": kind, "material": material,
                          "status": "PASS" if ok else "FAIL", "source": text}
            elif kind == "screw":
                ok, text, said = screws.check_mate(mesh(a), mesh(b), m)
                result = {**dict.fromkeys(KEYS), "kind": kind, "material": material,
                          "status": "PASS" if ok else "FAIL", "source": text, "notes": said,
                          "at": m.get("at"), "axis": m.get("axis")}
            else:
                result = slop.check_mate(mesh(a), mesh(b), kind, material)
        except Exception as e:  # fail closed: any unreadable entry or mesh is a FAIL line, never a skip
            checks.append(_failed(f"mate {i}", f"{type(e).__name__}: {e}"))
            continue
        checks.append(dict(result, name=name, a=a, b=b))
    return checks


def fine_meshes(folder):
    """NOTE lines for meshes with far more triangles than their shape needs: they make every check slow."""
    out = []
    for name in hold.models(folder):
        path = os.path.join(folder, name)
        if os.path.getsize(path) < hold.STL_TRIANGLE * FINE_TRIANGLES:     # binary; a text STL is bigger still
            continue
        try:
            solid = slop.load(path)
        except Exception:       # its own row says so
            continue
        many, enough = solid.num_tri(), solid.simplify(FINE_MM).num_tri()
        if many > FINE_TRIANGLES and enough * 2 <= many:
            out.append(f"{name} has {many:,} triangles; {enough:,} draw the same shape to {FINE_MM} mm. "
                       "Export it with a coarser mesh: every check runs faster")
    return out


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
NOTE_UNPROVEN = "insert/screw joins with no screw mate: not checked (use parts.screw_boss or nut_trap)"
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
        fits.read_user(fits.user_path())     # a wrong user fit file is an input error, before any check work
    except fits.FitFileError as e:
        return str(e)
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
        problem = jobs.name_problem(folder)
        if problem:
            return problem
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
    rows = [m for m in rows if isinstance(m.get("a"), str) and isinstance(m.get("b"), str)]   # a malformed mate gets its FAIL line from the mate loop
    screwed = {frozenset((m["a"], m["b"])) for m in rows if m.get("kind") == "screw"}
    # a moving fit is no joint, so the default style does not put an insert in it; a join named on the mate still counts
    if any(m.get("join", default) in UNPROVEN and ("join" in m or m.get("kind") not in fits.MOVING_FITS)
           and frozenset((m["a"], m["b"])) not in screwed for m in rows):
        out.append(NOTE_UNPROVEN)
    return out + around.notes(folder)


def unmeasured(checks):
    """One NOTE: the judged mates whose fit row is only published, never measured on a printer. Sorted, deduped."""
    names = set()
    for c in checks:
        if c.get("limit_max") is None:
            continue
        try:
            if fits.row(c["kind"], c["material"]).rank == "published":
                names.add(f"{c['kind']}/{c['material']}")
        except KeyError:
            pass
    return [f"fits: published (unmeasured) rows used: {', '.join(sorted(names))}; "
            "print the calibration plate (print-engineer calibrate plate DIR)"] if names else []


def unplaced(folder):
    """One FAIL line per part that mates.json or print.json names but no assembly.json step adds. No assembly.json
    (print-in-place) = nothing to place. A file it cannot read is left to the rows that already report it."""
    try:
        assembly, mates, printed = (_read_json(folder, n) for n in ("assembly.json", "mates.json", "print.json"))
    except ValueError:
        return []
    steps = assembly.get("steps") if isinstance(assembly, dict) else None
    if not (isinstance(steps, list) and all(isinstance(s, dict) and isinstance(s.get("add"), list) for s in steps)):
        return []                                                           # the shapes hold._read checks
    adds = [p.get("part") if isinstance(p, dict) else p for s in steps for p in s["add"]]    # bought: {"part": ...}
    parts = printed.get("parts") if isinstance(printed, dict) else None
    if not all(isinstance(p, str) for p in adds):
        return []
    named = {"mates.json": {m[k] for m in mates if isinstance(m, dict) for k in ("a", "b") if isinstance(m.get(k), str)} if isinstance(mates, list) else set(),
             "print.json": set(parts) if isinstance(parts, dict) else set()}
    return [f"{p} is in {' and '.join(f for f in named if p in named[f])} but in no assembly.json step"
            for p in sorted(set().union(*named.values()) - set(adds))]


def run(folder):
    checks = _mates(folder)
    missing = unplaced(folder)
    rows = _hold(folder, checks)
    chains = hold.chains(folder)
    swept = sweep.run(folder, checks)
    entry = hold.ways_in(folder, checks)
    req = requirements.rows(folder)
    status = "PASS" if (not missing and all(c["status"] == "PASS" for c in checks + chains)
                        and all(r["status"] != "FAIL" for r in rows + swept + entry + req)) else "FAIL"     # NOTE: coupled, removable
    return {"status": status, "checks": [{k: c[k] for k in KEYS + ("loose_axis", "uneven_play", "at", "axis") if k in c} for c in checks], "hold": rows, "entry": entry,
            "chains": chains, "sweep": swept, "unplaced": missing, "requirements": req, "notes": notes(folder) + fine_meshes(folder) + unmeasured(checks) + ([] if checks else [NOTE_ONE_PART])
            + list(dict.fromkeys(n for c in checks for n in c.get("notes", ())))}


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


def _say(line):
    """One status line: a source text a user typed (a coupon, a fit) cannot add lines or move the cursor."""
    print(requirements._clean(line))


def main(folder, view=False):
    problem = input_error(folder)
    if problem:
        print(problem, file=sys.stderr)
        return 2
    result = run(folder)
    for c in result["checks"]:
        _say(f"{c['status']} {c['name']} {c['kind']}/{c['material']} gap={c['gap']} tight={c['tight']} "
              f"loose={c['loose']} limits=[{c['limit_min']}, {c['limit_max']}] ({c['source']})"
              + (f" loosest along {c['loose_axis']}" if "loose_axis" in c else "") + _uneven_play(c))
    for r in result["hold"]:
        if r["status"] != "PASS":
            _say(f"{r['status']} hold step={r['step']} {r['part']} {r['direction']} travel={r['travel']} "
                  f"held_by={r['held_by']} {r.get('why', '')}".rstrip())
    for r in result["entry"]:
        if r["status"] != "PASS":
            _say(f"{r['status']} entry step={r['step']} {r['part']} {r['why']}")
    for r in result["chains"]:
        _say(f"{r['status']} chain {r['name']} play={r['play_mm']} limit={r['limit_mm']} {r.get('why', '')}".rstrip())
    for r in result["sweep"]:
        worst = f"{r['at_deg']}deg" if r.get("at_deg") is not None else r['at_mm']     # at_deg: hinge rows only
        turned = f" range=0-{r['turned_deg']:g}deg" if r.get("turned_deg") else ""
        _say(f"{r['status']} sweep {r['part']} worst_at={worst}{turned} depth={r['depth_mm']} strain={r['strain_pct']}% "
              f"limit={r['limit_pct']}% {r['why']}".rstrip())
    for line in result["unplaced"]:
        _say(f"FAIL assembly {line}")
    for r in result["requirements"]:
        _say(f"{r['status']} req {r['text']}")
    for note in result["notes"]:
        _say(f"NOTE {note}")
    for path in sorted(glob.glob(os.path.join(folder, "*.py"))):     # lint: warnings only in step 1
        try:
            for line, name, value in fits.lint(path):
                _say(f"WARN lint {os.path.basename(path)}:{line} {name} = {value} (take it from fits.gap)")
        except (SyntaxError, UnicodeDecodeError) as e:
            _say(f"WARN lint {os.path.basename(path)}: not parsed ({type(e).__name__})")
    report.write_text(os.path.join(folder, "check.json"), json.dumps(result, indent=1))
    _say(f"{result['status']}: {sum(c['status'] == 'PASS' for c in result['checks'])}/{len(result['checks'])} checks passed, "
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
