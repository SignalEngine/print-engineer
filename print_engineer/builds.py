"""An eng folder as a Claude 3D Builds project: the same parts in place, with the hinges, slides and glue of
assembly.json as joints. `print-engineer builds <folder> [--out DIR]` writes DIR/project/ (default <folder>/3d-builds):
main.asm.txt, one NAME.part.txt and NAME.stl.txt (base64 binary STL) per part, and design.json. It judges nothing and
opens no link: `check` judges the design. DIR/project/.pe-owned.json records what was written: a later run replaces the
folder only while it still matches.
Joints make a tree from the first "fixed" part: a hinge turns on its "on" part, a "motion" part slides on the root,
everything else is fixed. Only "glued" pairs join parts here; a snap or screw that would carry a part along a slide is
printed as a NOTE, and so is a mate that fails `check`, as it joins nothing here."""
import base64
import datetime
import json
import math
import os
import re
import shutil
import sys
import tempfile

from print_engineer import check, hold, jobs, owned, report, requirements, slop, sweep, view

RESERVED = {"part", "assembly", "joint", "frame", "use", "true", "false", "let", "param", "in", "on", "material", "sketch",
            "pi", "check", "area", "mass", "volume", "units", "min_wall"}
COLOURS = ("#d9822b", "#2b7bd9", "#3a9d5d", "#c23b4b", "#8a5cc4", "#d4b51e", "#1fa3a3", "#7a6a5a")


def names(parts):
    """{part id: the name it gets in the project}, unique whatever the case."""
    out, used = {}, set()
    for part in parts:
        stem = part[len("bought:"):] if part.startswith("bought:") else os.path.splitext(part)[0]
        base = re.sub(r"[^A-Za-z0-9_]", "_", stem)
        if not re.match("[A-Za-z]", base) or base.lower() in RESERVED:
            base = "p_" + base
        out[part] = _free(base, used)
    return out


def _free(base, used):
    """`base`, numbered when a name in `used` (lower case) has it; the result is added to `used`."""
    name, n = base, 1
    while name.lower() in used:
        n += 1
        name = f"{base}_{n}"
    used.add(name.lower())
    return name


def _num(v):
    text = f"{float(v):.6f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def _vec(v):
    return f"[{', '.join(map(_num, v))}]"


def _place(origin=(0, 0, 0), z=(0, 0, 1), x=(1, 0, 0)):
    return f"place(origin: {_vec(origin)}, z: {_vec(z)}, x: {_vec(x)})"


def _joint_place(axis, sign, origin):
    """z along the joint's axis, x the next world axis."""
    i = "xyz".index(axis)
    return _place(origin, [sign * (k == i) for k in range(3)], [int(k == (i + 1) % 3) for k in range(3)])


def _bed(mesh, up):
    """The frame of the face that lies on the bed, None without a usable `up`."""
    if not (isinstance(up, list) and len(up) == 3 and all(type(c) in (int, float) and math.isfinite(c) for c in up)
            and any(up)):
        return None
    z = [-c / math.hypot(*up) for c in up]
    far = max(sum(a * b for a, b in zip(v, z)) for v in mesh.vertices.tolist())
    least = min(range(3), key=lambda i: abs(z[i]))
    x = [(i == least) - z[least] * z[i] for i in range(3)]
    return _place([far * c for c in z], z, [c / math.hypot(*x) for c in x])


def _joints(solids, a):
    """[(child, parent, kind)] in step order, kind "turn", "slide" or "fix"; the root has no row."""
    hinges, motion, glued = a["hinges"], a["motion"], a["rigid"]      # sweep.bodies sets "rigid"
    moving = set(hinges) | set(motion)
    if a["fixed"]:
        root = a["fixed"][0]
    else:
        free = [p for p in solids if not hold.glued_with(p, glued) & moving]
        printed = [p for p in free if not p.startswith("bought:")]
        hold._need(free, "name one fixed part in assembly.json")
        root = (printed or free)[0]
    for part, m in motion.items():      # sweep.py checks the sign, and builds does not run the sweep
        hold._need(type(m.get("sign", 1)) is int and m.get("sign", 1) in (1, -1), f"{part}: sign is 1 or -1")
    leader = {}
    for part in solids:
        if part in leader:
            continue
        group = hold.glued_with(part, glued)
        members = [p for p in solids if p in group]
        sliding = [p for p in members if p in motion]
        if sliding:
            hold._need(not group & {root, *a["fixed"]}, f"{sliding[0]}: a moving part is glued or snapped to the fixed body")
            hold._need(all(motion[p] == motion[sliding[0]] for p in sliding),
                       f"two different motions in one body: {'+'.join(sorted(group))}")
        head = next((p for p in members if p in hinges), None) or (sliding or [root if root in group else members[0]])[0]
        leader.update(dict.fromkeys(members, head))
    out = []
    for part in solids:
        if part == root:
            continue
        if part != leader[part]:
            out.append((part, leader[part], "fix"))
        elif part in hinges:
            out.append((part, hinges[part]["on"], "turn"))
        else:
            out.append((part, root, "slide" if part in motion else "fix"))
    return out


def _print_entries(folder):
    """print.json's parts, {} without the file. Raises ValueError with jobs.py's own message when it is not valid."""
    if not os.path.lexists(os.path.join(folder, "print.json")):
        return {}
    try:
        found = jobs.read(folder)
        entries = jobs._json(folder, "print.json")["parts"]
        problems = [j["problem"] for j in found] + [jobs.settings_problem(n, e) for n, e in entries.items()]
    except (KeyError, TypeError, AttributeError) as e:
        raise ValueError('print.json: needs a "parts" object') from e
    hold._need(not any(problems), next(filter(None, problems), ""))
    return entries


def _material(part, req, mates):
    if req is not None:
        return req["part_materials"].get(part, req["material"])
    said = [m.get("material") for m in mates if isinstance(m, dict) and part in (m.get("a"), m.get("b"))]
    return said[0] if said and isinstance(said[0], str) and said.count(said[0]) == len(said) else None


def _read(folder):
    """hold._read, with the part named when its mesh is what fails."""
    try:
        return hold._read(folder)
    except Exception as problem:
        try:
            named = [p for step in check._read_json(folder, "assembly.json")["steps"] for p in step["add"] if isinstance(p, str)]
        except (KeyError, TypeError, AttributeError):
            raise problem from None
        for part in named:
            try:
                slop.load(os.path.join(folder, part))
            except Exception as e:
                raise ValueError(f"{part}: {type(e).__name__}: {e}") from e
        raise


def _title(folder):
    path = os.path.abspath(folder)
    if os.path.basename(path) == "eng":
        path = os.path.dirname(path)
    return "".join(c for c in os.path.basename(path) if c.isalnum() or c in " -_").strip() or "Design"


def project(folder):
    """-> ({file name: text}, notes, hinge count, slide count)."""
    solids, _, a, _ = _read(folder)
    req = requirements.load(folder)
    entries = _print_entries(folder)
    mates = check._read_json(folder, "mates.json")
    others = hold.models(folder, besides=list(solids))
    checks = check._mates(folder)
    joined = sweep.bodies(list(solids) + others, a, checks)
    sweep.free_slides(a, checks)
    joints = _joints(solids, a)
    meshes = view.meshes(folder, solids)
    name, title, notes = names(solids), _title(folder), []
    used = {n.lower() for n in name.values()}

    frames = {part: {"origin": _place()} for part in solids}
    lines = []
    for child, parent, kind in joints:
        frame, joint = "origin", _free(f"{kind}_{name[child]}", used)
        if kind == "turn":
            h = a["hinges"][child]
            frame, place = joint, _joint_place(h["axis"], h.get("sign", 1), h["point"])
            how = f"revolute({{}}, {{}}, limit: 0..{_num(h['limit'])} deg, at: 0 deg, same_way: true)"
        elif kind == "slide":
            m = a["motion"][child]
            frame, place = joint, _joint_place(m["axis"], m.get("sign", 1), (0, 0, 0))
            how = f"prismatic({{}}, {{}}, limit: 0..{_num(m['travel'])}, at: 0, same_way: true)"
        else:
            how = "fixed({}, {}, same_way: true)"
        if frame != "origin":
            frames[parent][frame] = frames[child][frame] = place
        lines.append(f"  joint {joint} = " + how.format(f"{name[parent]}.{frame}", f"{name[child]}.{frame}"))

    files = {}
    for number, (part, mesh) in enumerate(meshes.items()):
        n = name[part]
        bought = part.startswith("bought:")
        entry = entries.get(part, {})
        body = [f'  color "{COLOURS[number % len(COLOURS)]}"']
        material = None if bought else _material(part, req, mates)
        if material:
            body.insert(0, f"  material {json.dumps(material)}")
        if bought or part in a["stock"]:
            body.append("  made by bought")
        else:
            settings = ", ".join(f"{k}: {entry[k]}" for k in ("walls", "infill") if k in entry)
            body.append("  made by print" + (f"({settings})" if settings else ""))
            bed = _bed(mesh, entry.get("up"))
            if bed:
                frames[part]["print_bed"] = bed
            else:
                notes.append(f"{part}: no usable up in print.json, so no print bed")
        body.append(f'  shape = import("{n}.stl")')
        body += [f"  frame {frame} = {place}" for frame, place in frames[part].items()]
        files[f"{n}.part.txt"] = "\n".join(["partdown 2", f'part "{n}" {{', *body, "}", ""])
        files[f"{n}.stl.txt"] = base64.b64encode(mesh.export(file_type="stl")).decode("ascii")

    uses = [f'  use {name[p]} = part("{name[p]}.part")' for p in solids]
    files["main.asm.txt"] = "\n".join(["partdown 2", f'assembly "{title}" {{', *uses, *lines, "}", ""])
    at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    files["design.json"] = json.dumps({"v": 1, "createdOnFiles": {"v": 1, "at": at}, "title": title, "units": "metric",
                                       "couldInjure": bool(req) and (req["consequence"] == "high" or bool(req["risks"])), "suggest": []}) + "\n"

    glued = [set(pair) for pair in a["glued"]]
    notes += [f"{c['name']}: this mate fails check, " + ("but assembly.json glues the pair, so it is shown joined"
              if {c["a"], c["b"]} in glued else "so it joins nothing here") for c in checks if c["status"] == "FAIL"]
    # what a snap would carry along a slide, but the joints leave behind
    notes += [f"{part}: {text}" for part, text in a["hinge_notes"]]
    moving = set().union(*(joined[p] for p in a["motion"]))
    shown = set().union(*(hold.glued_with(p, a["rigid"]) for p in a["motion"]))
    for x, y in a["snaps"]:
        if x in moving and not {x, y} <= shown and [x, y] not in a["rigid"]:
            loose, carrier = (y, x) if x in shown else (x, y)
            notes.append(f"{loose} is clipped to {carrier}: glue them in assembly.json to show them moving together")
    return files, notes, sum(k == "turn" for *_, k in joints), sum(k == "slide" for *_, k in joints)


def write(out, files):
    """Replace OUT/project with `files`. A project folder with anything this command did not write is left alone."""
    out = out.rstrip(os.sep) or os.sep
    target = os.path.join(out, "project")
    for path in (out, target):
        hold._need(not os.path.islink(path), f"{path} is a symlink: remove it, the output folder must be a real folder")
    if os.path.isdir(target) and not os.listdir(target):
        os.rmdir(target)
    try:
        owned.check(target, "builds", "project")
    except owned.NotOwned as e:
        raise ValueError(f"{target} has files or edits print-engineer did not write: move it or give another --out") from e
    report.folder(out)
    new = tempfile.mkdtemp(prefix=".project-", dir=out)
    try:
        for file, text in files.items():
            report.write_text(os.path.join(new, file), text)
        owned.write(new, "builds")
        owned.replace(target, "builds", "project", new)
    finally:
        shutil.rmtree(new, ignore_errors=True)
    return target


def main(folder, out=None):
    """`print-engineer builds`: 0 written, 2 input problem (one line on stderr)."""
    try:
        if os.path.isdir(folder) and not os.path.exists(os.path.join(folder, "assembly.json")):
            raise ValueError("assembly.json is required")
        problem = check.input_error(folder)
        if problem:
            raise ValueError(problem)
        files, notes, hinges, slides = project(folder)
        target = write(out or os.path.join(folder, "3d-builds"), files)
    except Exception as e:      # whatever the folder holds, one line
        print(requirements._clean(f"builds: {type(e).__name__}: {e}"), file=sys.stderr)
        return 2
    parts = sum(f.endswith(".part.txt") for f in files)
    print(f"3D Builds project: {target} ({parts} parts, {hinges} hinges, {slides} slides)")
    for note in notes:
        print(requirements._clean(f"NOTE {note}"))
    return 0
