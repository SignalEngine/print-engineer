"""Compare prepared cover candidates using the existing style, fit, print and look commands."""
import itertools
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile

import numpy as np

from print_engineer import bought, check, guide, hold, jobs, names, owned, requirements, style, sweep
from print_engineer.finish import PACKAGE_ROOT

RESULT = "cover-result"
STAGING_PREFIX = ".cover-result-"
SAME_GAP_MM = 0.01      # mesh noise between two exports of one shape


def _inputs(folder, target, candidates):
    if not 1 <= len(candidates) <= 3:
        raise ValueError("supply one to three candidate folders")
    paths = [Path(path).resolve(strict=True) for path in (folder, target, *candidates)]
    for path in paths:
        if not path.is_dir():
            raise ValueError(f"{path}: not a folder")
    for a, b in itertools.combinations(paths, 2):
        if a == b or a in b.parents or b in a.parents:
            raise ValueError(f"input folders must be distinct and cannot contain one another: {a}, {b}")
    seen = set()
    for path in paths[2:]:
        problem = names.plus_problem(path.name, "candidate folder")
        if problem:
            raise ValueError(problem)
        if "\\" in path.name or ":" in path.name:
            raise ValueError(f"{path.name}: expected a plain candidate folder name")
        if path.name.casefold() in seen:      # one folder on a disk that ignores case
            raise ValueError(f"duplicate candidate name: {path.name}")
        seen.add(path.name.casefold())
    return paths[0], paths[1], paths[2:]


def _generated(name):
    name = name.casefold()
    return name != "style.json" and (
        style._skipped(name) or name == ".git"
    )


def _copy_input(source, destination, skip=_generated):
    destination.mkdir()
    owned.copy_mode(source, destination)

    def fail(error):
        raise error

    for root, dirs, files in os.walk(source, onerror=fail):
        root = Path(root)
        if root == source:
            dirs[:] = [name for name in dirs if not skip(name)]
            files = [name for name in files
                     if not skip(name) or ((root / name).is_symlink() and not (root / name).is_dir())]
        output = destination / root.relative_to(source)
        for name in dirs + files:
            path = root / name
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode):
                raise ValueError(f"{path}: input copies cannot contain symlinks")
            if stat.S_ISDIR(mode):
                (output / name).mkdir()
            elif stat.S_ISREG(mode):
                shutil.copyfile(path, output / name)
            else:
                raise ValueError(f"{path}: expected a plain file or directory")
            owned.copy_mode(path, output / name)


def _child(stage, folder, *options):
    # A CLI exception must not look like a check returning 1.
    script = """
import sys
sys.path.insert(0, sys.argv[1])
try:
    from print_engineer.cli import main
    code = main(sys.argv[2:])
except Exception as error:
    print(f"{type(error).__name__}: {error}", file=sys.stderr)
    code = 2
raise SystemExit(code)
"""
    env = dict(os.environ, ENG_VIEW="0") if stage == "check" else None
    return subprocess.run(
        [sys.executable, "-I", "-B", "-c", script, PACKAGE_ROOT, stage, *options, "--", str(folder)],
        env=env,
    ).returncode


def _measure(folder, publication, relative):
    source = folder / "look-target"
    scores = json.loads((source / "scores.json").read_text(encoding="utf-8"))
    views = scores["views"]
    total = round(scores["total"] * 10_000)
    overlays = {}
    (publication / relative).mkdir(parents=True)
    for view in views:
        overlay = relative / f"{view}.png"
        shutil.copyfile(source / overlay.name, publication / overlay)
        owned.copy_mode(source / overlay.name, publication / overlay)
        overlays[view] = overlay.as_posix()
    return total, {"total": total / 10_000, "views": views, "overlays": overlays}


def _json(folder, name):
    """The file's JSON. Raises ValueError (one line) when it is missing or not valid JSON."""
    value = check._read_json(folder, name)
    if value is None:
        raise ValueError(f"{name}: missing")
    return value


def _shape(print_json, mates, style_json=None):
    """Raises ValueError unless the top-level shapes are right."""
    if not (isinstance(print_json, dict) and isinstance(print_json.get("parts"), dict)):
        raise ValueError('print.json: must be {"parts": {...}}')
    supports = print_json.get("supports", [])
    if not (isinstance(supports, list) and all(
            isinstance(row, dict) and row.get("part") in list(print_json["parts"]) and isinstance(row.get("reason"), str)
            and row["reason"].strip() for row in supports)):
        raise ValueError("print.json: supports must be a list of {part, reason} for parts in print.json")
    if not isinstance(mates, list):
        raise ValueError("mates.json: must be a list")
    if style_json is not None and not (isinstance(style_json, dict) and isinstance(style_json.get("parts"), dict)
                                       and style_json["parts"]):
        raise ValueError('style.json: must be {"parts": {part: {...}}} with at least one part')


def _load(folder, with_style):
    """-> dict(print, mates, styled) or raises ValueError. `styled` is the set of style.json part names."""
    printed, mates = _json(folder, "print.json"), _json(folder, "mates.json")
    spec = _json(folder, "style.json") if with_style else None
    _shape(printed, mates, spec)
    return {"print": printed, "mates": mates, "styled": set(spec["parts"]) if with_style else set()}


def _readable(folder, info):
    """Raises ValueError when a file the stages read cannot be read or parsed, or a mate lacks its names. A field that a
    check rejects stays that check's failure: this reads no geometry and judges no values."""
    requirements.load(str(folder))
    bought.load(str(folder))
    for index, mate in enumerate(info["mates"]):
        if not (isinstance(mate, dict) and all(isinstance(mate.get(k), str) for k in ("a", "b", "kind", "material"))):
            raise ValueError(f"mates.json: mate {index + 1} needs a, b, kind and material")
    for name in ("assembly.json", "print-engineer.json"):
        check._read_json(folder, name)


def _preflight(baseline, target, candidates, copy_errors=None):
    """Everything wrong with the inputs that stops the run before a stage. Raises ValueError (one line).
    -> (baseline interfaces, [candidate info]); a candidate with a bad file carries `error` instead of the rest."""
    base = _load(baseline, False)
    labels = _json(target, "target.json")
    if not (isinstance(labels, dict) and isinstance(labels.get("parts"), dict)):
        raise ValueError('target.json: "parts" must be an object of part -> palette name')
    problem = _outside(baseline, base)
    if problem:
        raise ValueError(f"baseline: {problem}")
    try:
        _readable(baseline, base)
    except ValueError as error:
        raise ValueError(f"baseline: {error}") from error
    try:
        _held(baseline, base)
    except Exception as error:      # its hinges and joints are not checked before this: do not blame the candidates
        raise ValueError(f"baseline: a hinge, screw, snap or glue row is wrong, run `check` on it ({type(error).__name__}: {error})") from error
    infos = []
    for name, folder in candidates:
        try:
            if name in (copy_errors or {}):
                raise ValueError(copy_errors[name])
            info = _load(folder, True)
            problem = _outside(folder, info) or _not_copied(folder)
            if problem:
                raise ValueError(problem)
            _readable(folder, info)
        except Exception as error:      # a malformed file of one candidate must not stop the others
            infos.append({"name": name, "error": str(error) if isinstance(error, ValueError) else f"{type(error).__name__}: {error}"})
            continue
        infos.append(dict(info, name=name))
    for owner, parts in [("baseline", base["print"]["parts"])] + [
            (i["name"], i["print"]["parts"]) for i in infos if "error" not in i]:
        for part in parts:
            if part not in labels["parts"]:
                raise ValueError(f"{owner}: print.json part {part} is not in target.json parts")
    interfaces = check._read_json(baseline, "interfaces.json")
    wanted = {part for i in infos if "error" not in i for part in i["styled"] if part in base["print"]["parts"]}
    if interfaces is None:
        if wanted:
            raise ValueError(f"interfaces.json: missing (needed for {', '.join(sorted(wanted))})")
        interfaces = {}
    if not isinstance(interfaces, dict):
        raise ValueError("interfaces.json: must be an object of part -> interfaces")
    for part, entry in interfaces.items():
        if part not in base["print"]["parts"]:
            raise ValueError(f"interfaces.json: part {part} is not in the baseline print.json parts")
        style.check_interfaces(entry, f"interfaces.json: part {part}", allow_empty=True)
    for part in sorted(wanted - set(interfaces)):
        raise ValueError(f"interfaces.json: part {part} has no entry (use {{}} for none)")
    for part, entry in interfaces.items():
        if entry:
            for name, row in style._interface_states(style._mesh(baseline / part, part), entry).items():
                if not row["pass"]:
                    raise ValueError(f"baseline part {part} fails its own interface {name} in interfaces.json")
    return interfaces, infos


def _not_copied(folder):
    """One line when a style recipe reads a file from a generated folder, which cover leaves out of its copy, else None."""
    for part, recipe in _json(folder, "style.json")["parts"].items():
        ops = recipe.get("ops") if isinstance(recipe, dict) else None
        ops = [op[1] for op in ops if isinstance(op, list) and len(op) == 2] if isinstance(ops, list) else []
        for rel in [recipe.get("skin_before"), recipe.get("skin"), *ops] if isinstance(recipe, dict) else []:
            top = os.path.normpath(rel).split(os.sep)[0] if isinstance(rel, str) else ""
            if top and _generated(top):
                return f"style.json: part {part} uses {rel}; {top}/ is a generated folder, move the file out of it"
    return None


def _waivers(folder, printed, part):
    """The "supports" rows that cover `part`: its own and those of every part it prints joined to."""
    job = next((group for group in jobs.joined(folder) if part in group), [part])
    return sorted((row["part"], row["reason"]) for row in printed.get("supports", []) if row["part"] in job)


def _shape_errors(a):
    if not (isinstance(a, dict) and not set(a) - set(hold.KEYS)):
        return [f"must be an object with keys from {hold.KEYS}"]
    if not (isinstance(a.get("steps"), list) and a["steps"]):
        return ["no steps"]
    if not all(isinstance(s, dict) and isinstance(s.get("add"), list) and s["add"] for s in a["steps"]):
        return ['a step is {"add": [...]}']
    for key, kind, word in [(k, list, "a list") for k in ("fixed", "covers", "glued", "chains", "flex")] + [
            (k, dict, "an object") for k in ("motion", "stock", "hinges")]:
        if not isinstance(a.get(key, kind()), kind):
            return [f"{key} is {word}"]
    items = [i.get("part") if isinstance(i, dict) else i for s in a["steps"] for i in s["add"]]
    if not all(isinstance(name, str) for name in items):
        return ["a step item must name a part"]
    if not all(isinstance(row, dict) and isinstance(row.get("part"), str) for row in a.get("flex", [])):
        return ["a flex row must name a part"]
    return hold.step_errors(a["steps"])


def _assembly(folder):
    """-> (what assembly.json says about each item: {name: ...}, the rows about several items: {key: rows})."""
    a = check._read_json(folder, "assembly.json")
    if (folder / "assembly.json").exists():      # hold's own shape rules, no geometry: cover cannot guard what hold refuses
        problem = next(iter(_shape_errors(a)), None)
        if problem:
            raise ValueError(f"assembly.json: {problem}")
    a = {} if a is None else a
    items = {}
    for step in a.get("steps", []):
        for item in step["add"]:
            name = item["part"] if isinstance(item, dict) else item
            items[name] = {"item": item, "stock": a.get("stock", {}).get(name), "motion": a.get("motion", {}).get(name), "hinges": a.get("hinges", {}).get(name),
                           "fixed": name in a.get("fixed", []), "cover": name in a.get("covers", []),
                           "flex": [row for row in a.get("flex", []) if row["part"] == name]}
    return items, {"glued": a.get("glued", []), "chains": a.get("chains", [])}, list(a.get("stock", {}))


def _outside(folder, info):
    """One line when a name that a stage opens as a file is not a top-level file name of this folder, else None."""
    items, _, stock = _assembly(folder)
    placed = [*items, *(m[k] for m in info["mates"] if isinstance(m, dict) for k in ("a", "b") if k in m)]
    files = [*info["print"]["parts"], *stock, *(n for n in placed if not (isinstance(n, str) and n.startswith("bought:")))]
    for name in files:
        if not isinstance(name, str) or not style.plain_part(folder, name):
            return f"part {name} must be a top-level file name"
    return None


def _groups(links):
    """The names in `links` (rows of names) as joined sets."""
    groups = []
    for link in links:
        touching = [g for g in groups if g & set(link)]
        groups = [g for g in groups if g not in touching] + [set(link).union(*touching)]
    return groups


def _bodies(folder, info, kinds):
    """The sets of parts held as one body: `glued` rows and mates of `kinds`."""
    return _groups(_assembly(folder)[1]["glued"] + [
        (m["a"], m["b"]) for m in info["mates"] if isinstance(m, dict) and m.get("kind") in kinds])


def _held(baseline, base):
    """The sets of baseline parts that are one body. sweep.bodies leaves out the joints that let a hinged part turn."""
    raw = check._read_json(baseline, "assembly.json") or {}
    a = {"glued": _assembly(baseline)[1]["glued"], "hinges": raw.get("hinges", {}), "covers": raw.get("covers", []),
         "fixed": raw.get("fixed", []), "motion": raw.get("motion", {})}
    sweep.bodies([], a, [dict(m, status="PASS") for m in base["mates"] if isinstance(m, dict) and {"a", "b", "kind"} <= set(m)])
    return _groups(a["rigid"] + a["snaps"])


def _joint_problem(baseline, folder, base, info, ours, theirs):
    """One line when new parts join, move or fix baseline parts in a way the baseline does not, else None."""
    names = set(base["print"]["parts"]) | set(ours) | set(hold.models(str(baseline)))
    links = _assembly(folder)[1]["glued"] + [(m["a"], m["b"]) for m in info["mates"] if isinstance(m, dict) and {"a", "b"} <= set(m)]
    bodies = _held(baseline, base)
    # Any joint counts: one glued side and one hinged side lock an arm as well as two glued sides do.
    for new in _groups([set(link) - names for link in links if set(link) - names]):
        touched = {name for link in links if new & set(link) for name in link} & names
        if len(touched) > 1 and not any(touched <= body for body in bodies):
            return (f"new parts {', '.join(sorted(new))} connect baseline parts that are not one body in the baseline: "
                    f"{', '.join(sorted(touched))} (glued rows, snaps and screws make one body)")
    # the hold check reads glue from `glued` rows; a glue mate on its own still says the two get glued
    for kinds in (("snap", "screw"), ("snap", "screw", "glue", "press")):
        for group in _bodies(folder, info, kinds):
            for new in group - names if group & names else ():
                value = theirs.get(new, {}).get("fixed", False)
                if value and not any(ours.get(old, {}).get("fixed", False) for old in group & names):
                    return f"assembly.json: fixed of {new} changes how {', '.join(sorted(group & names))} is held"
    return None


def _same_part(ours, theirs):
    """The same bytes, and for a .gltf the same shape: its geometry can be in other files."""
    if ours.read_bytes() != theirs.read_bytes():
        return False
    if ours.suffix.lower() != ".gltf":
        return True
    shape = style._mesh(ours, ours.name).triangles
    try:
        return np.array_equal(shape, style._mesh(theirs, theirs.name).triangles)
    except style.StyleError:
        return False


def _source_problem(baseline, folder, base, info):
    """One line when the candidate changed anything of the baseline, else None. Raises on a file it cannot read."""
    ours, our_rows, _ = _assembly(baseline)
    theirs, their_rows, _ = _assembly(folder)
    for name in ("requirements.json", "print-engineer.json"):      # they set the safety factor and the fits
        if check._read_json(folder, name) != check._read_json(baseline, name):
            return f"{name}: differs from the baseline; copy it from the baseline"
    raw = [check._read_json(f, "assembly.json") or {} for f in (baseline, folder)]
    for key, none in (("motion", {}), ("flex", []), ("hinges", {})):
        # a new mover is exempt from its coupled parts and a flex row waives a jam, loose STLs too: no new rows at all
        old, new = raw[0].get(key, none), raw[1].get(key, none)
        if old != new:
            of = lambda value, name: (value.get(name) if isinstance(value, dict) else
                                      [r for r in value if isinstance(r, dict) and r.get("part") == name])
            every = [*(old if isinstance(old, dict) else [r.get("part") for r in old if isinstance(r, dict)]),
                     *(new if isinstance(new, dict) else [r.get("part") for r in new if isinstance(r, dict)])]
            names = sorted({str(n) for n in every if of(old, n) != of(new, n)}) or ["a part"]
            return (f"assembly.json: {key} of {', '.join(names)} differs from the baseline; "
                    "new parts cannot move or flex, glue them to a part")
    for name, entry in ours.items():
        if theirs.get(name) != entry:
            return f"assembly.json: {name} is missing or changed (pose, stock, motion, fixed, cover or flex)"
    order = [[([n for n in (i["part"] if isinstance(i, dict) else i for i in step.get("add", [])) if n in ours],
               step.get("down")) for step in a.get("steps", []) if isinstance(step, dict)] for a in raw]
    order = [[row for row in rows if row[0]] for rows in order]
    if order[0] and len(order[1]) == len(order[0]):
        # hold needs a "down" on every step but the last, so a candidate that adds steps must give the baseline's
        # last step one; that step was judged whole (no down) in the baseline and is again in the final state
        order[0][-1], order[1][-1] = (order[0][-1][0], None), (order[1][-1][0], None)
    if order[1] != order[0]:
        return "assembly.json: the steps that add baseline parts differ in order, grouping or down from the baseline"
    for key, rows in our_rows.items():
        if any(row not in their_rows[key] for row in rows):
            return f"assembly.json: a baseline {key} row is missing or changed"
    if any(row not in our_rows["glued"] and all(name in ours for name in row) for row in their_rows["glued"]):
        return "assembly.json: a new glued row joins two baseline parts"
    parts = base["print"]["parts"]
    loose = hold.models(str(baseline))      # with STLs that no step adds: obstacles for the motion check
    for name in dict.fromkeys([*parts, *(n for n in ours if not n.startswith("bought:")), *loose]):
        if not (folder / name).is_file():
            return f"{name}: missing in the candidate; copy it from the baseline"
        if not _same_part(baseline / name, folder / name):
            return f"{name}: differs from the baseline; copy it from the baseline"
    names = [name[len("bought:"):] for name in ours if name.startswith("bought:")]
    if names:
        registries = bought.load(baseline), bought.load(folder)
        for name in names:
            if bought._record(registries[0], name) != bought._record(registries[1], name):
                return f"bought-parts.json: bought:{name} differs from the baseline"
    joined = [[{p for p in group if p in parts or p in ours} for group in jobs.joined(f)] for f in (baseline, folder)]
    for part, entry in parts.items():
        if info["print"]["parts"].get(part) != entry:
            return f"print.json: part {part} is missing or differs from the baseline"
        if _waivers(folder, info["print"], part) != _waivers(baseline, base["print"], part):
            return f"print.json: supports for part {part} differ from the baseline"
    for mate in base["mates"]:
        if mate not in info["mates"]:
            pair = f"{mate.get('a')} / {mate.get('b')}" if isinstance(mate, dict) else repr(mate)
            return f"mates.json: baseline mate {pair} is missing or changed"
    for mate in info["mates"]:
        if mate not in base["mates"] and isinstance(mate, dict) and all(
                mate.get(k) in parts or mate.get(k) in ours or mate.get(k) in loose for k in ("a", "b")):
            return f"mates.json: a new mate joins two baseline parts, {mate['a']} / {mate['b']}"
    if any(len(group) > 1 and group not in joined[0] for group in joined[1]):
        return "mates.json: baseline parts print joined through new parts"
    return _joint_problem(baseline, folder, base, info, ours, theirs)


def _solids(folder):
    """{name: Manifold} of everything in assembly.json, stock and bought parts too; {} without the file."""
    return hold._read(str(folder))[0] if (folder / "assembly.json").is_file() else {}


def _blocked_opening(baseline, styled, base_parts, info, interfaces):
    """One line when an added, restyled or moved solid reaches into another part's required opening, else None."""
    if not any(interfaces.values()):
        return None
    clear = lambda mesh, points: -style.depth(mesh, points)
    ours, theirs = _solids(baseline), _solids(styled)

    def load(folder, name, solids):
        return guide._mesh(str(folder), name, solids[name]) if name.startswith("bought:") else style._mesh(folder / name, name)

    for name in dict.fromkeys([*info["print"]["parts"], *theirs]):
        openings = [(part, label, i) for part, entry in interfaces.items() if part != name for label, i in entry.items()]
        if not openings or (name in base_parts and name not in info["styled"]):
            continue
        try:
            mesh = load(styled, name, theirs)
            before = load(baseline, name, ours) if name in base_parts or name in ours else None
        except style.StyleError as error:
            return str(error)
        for part, label, interface in openings:
            points = np.asarray(interface["void"], dtype=float)
            gap = clear(mesh, points)
            blocked = ~(gap >= interface["margin_mm"])
            if before is not None:      # a drawer may fill its own bay in the baseline too; a near part may not come closer
                was = clear(before, points)
                blocked &= ~((was <= -SAME_GAP_MM) | ((gap >= was - SAME_GAP_MM) & ((gap > 0) | (was <= 0))))
            if blocked.any():
                return f"{name}: blocks the opening {label} of {part}"
    return None


def _merge_interfaces(folder, base_parts, interfaces):
    """Writes the baseline interfaces into the scratch interfaces.json (so a winner keeps them) and style.json; the
    baseline wins on a name both give."""
    (folder / "interfaces.json").write_text(json.dumps(interfaces, indent=1), encoding="utf-8")
    path = folder / "style.json"
    spec = json.loads(path.read_text(encoding="utf-8"))
    for part, entry in spec["parts"].items():
        theirs = entry.get("interfaces", {}) if isinstance(entry, dict) else None
        if part in base_parts and interfaces.get(part) and isinstance(theirs, dict):
            entry["interfaces"] = {**theirs, **interfaces[part]}
    path.write_text(json.dumps(spec), encoding="utf-8")


def _judge(project, folder, base, info, interfaces, row, publication, look_options, print_options):
    """Runs the guard and the four stages on one candidate and fills `row`. -> its score, or None when it did not pass."""
    styled, base_parts = folder / "styled", base["print"]["parts"]
    problem = _source_problem(project, folder, base, info)
    if problem:
        row.update(status="failed", exit_code=1, reason=problem)
        return None
    _merge_interfaces(folder, base_parts, interfaces)
    for stage, source, options in (("style", folder, ()), ("check", styled, ()),
                                   ("printable", styled, print_options), ("look", styled, look_options)):
        row["stage"] = stage
        print(f"cover: {row['name']}: {stage}", flush=True)
        code = _child(stage, source, *options)
        if code:
            row.update(status="failed" if code == 1 else "error", exit_code=code,
                       reason="out of time, no fault found: raise --time-limit" if code == 3 else None)
            return None
        problem = _blocked_opening(project, styled, base_parts, info, interfaces) if stage == "check" else None
        if problem:
            row.update(status="failed", exit_code=1, reason=problem)
            return None
    score, measured = _measure(styled, publication, Path("candidates") / row["name"] / "look-target")
    row.update(measured, status="scored", exit_code=0)
    return score


def _evaluate(project, target, candidates, publication, printer, orca, interfaces, infos, base, time_limit=None):
    look_options = (f"--target={target}",)
    print("cover: baseline look", flush=True)
    code = _child("look", project, *look_options)
    if code:
        raise ValueError(f"baseline look failed (exit {code})")
    best, baseline = _measure(project, publication, Path("baseline/look-target"))
    report = {"baseline": baseline, "candidates": [], "selected": None}
    winner, errors, top = None, [], best
    print_options = [f"--{key}={value}" for key, value in (("printer", printer), ("orca", orca), ("time-limit", time_limit)) if value is not None]
    for (name, folder), info in zip(candidates, infos):
        row = dict(name=name, stage=None, status=None, exit_code=None, reason=None,
                   total=None, views=None, overlays=None, improvement=None)
        report["candidates"].append(row)
        if "error" in info:
            row.update(stage="source", status="error", exit_code=2, reason=info["error"])
            errors.append(f"cover: {name}: source error")
            continue
        row["stage"] = "source"
        try:
            score = _judge(project, folder, base, info, interfaces, row, publication, look_options, print_options)
        except Exception as error:      # one bad candidate must not lose the others
            row.update(status="error", exit_code=2, reason=f"{type(error).__name__}: {error}".splitlines()[0])
            shutil.rmtree(publication / "candidates" / name, ignore_errors=True)      # no half-copied overlays
            if (publication / "candidates").is_dir() and not any((publication / "candidates").iterdir()):
                (publication / "candidates").rmdir()
        if row["status"] == "error":
            errors.append(f"cover: {name}: {row['stage']} error")
        elif row["status"] == "scored":
            row["improvement"] = (score - best) / 10_000
            if score - best >= 1 and score > top:
                top, winner = score, folder / "styled"
                report["selected"] = name
    if winner is not None:
        try:
            shutil.copytree(winner, publication / "winner")
        except OSError as error:      # the report must still say what was judged
            shutil.rmtree(publication / "winner", ignore_errors=True)      # never a half-copied winner
            errors.append(f"cover: winner copy failed: {error}".splitlines()[0])
            report["selected"] = None
    (publication / "report.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    return report["selected"], errors


def _run(folder, target, candidates, printer, orca, time_limit=None):
    folder, target, candidates = _inputs(folder, target, candidates)
    output = folder / RESULT
    owned.check(output, "cover", RESULT)
    temp_root = Path(tempfile.gettempdir()).resolve()
    for path in (folder, target, *candidates):
        if temp_root == path or path in temp_root.parents:
            raise ValueError(f"temporary directory must be outside input folders: {temp_root}")
    with tempfile.TemporaryDirectory(dir=temp_root, prefix="pe-cover-") as scratch:
        work = Path(scratch)
        _copy_input(folder, work / "baseline")
        _copy_input(target, work / "target", lambda name: name == ".git")      # its files may have names we generate
        projects, copy_errors = [], {}
        for index, path in enumerate(candidates):
            destination = work / f"candidate-{index}"
            try:
                _copy_input(path, destination)
            except (OSError, ValueError) as error:      # one unreadable candidate must not stop the others
                copy_errors[path.name] = f"{type(error).__name__}: {error}".splitlines()[0]
            projects.append((path.name, destination))
        interfaces, infos = _preflight(work / "baseline", work / "target", projects, copy_errors)
        base = _load(work / "baseline", False)
        with tempfile.TemporaryDirectory(dir=folder, prefix=STAGING_PREFIX) as staging:
            publication = Path(staging) / RESULT
            publication.mkdir()
            selected, errors = _evaluate(work / "baseline", work / "target", projects, publication, printer, orca,
                                         interfaces, infos, base, time_limit)
            owned.write(publication, "cover")
            owned.replace(output, "cover", RESULT, publication, mode=0o700)      # it shows files from every input
    print(f"cover: selected {selected}" if selected is not None else "cover: baseline remains best")
    for line in errors:
        print(line, file=sys.stderr)
    return 2 if errors else 0


def main(folder, target, candidates, printer=None, orca=None, time_limit=None):
    try:
        return _run(folder, target, candidates, printer, orca, time_limit)
    except Exception as error:
        print(f"cover: {error}".splitlines()[0], file=sys.stderr)
        return 2
