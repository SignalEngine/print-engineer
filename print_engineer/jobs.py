"""Print jobs and cut stock. Parts that print joined are one job; cut stock is declared, never sliced.

A job is the unit that is sliced and exported. It is one printed part, except that parts linked by a "print-in-place"
or a "pivot-hold" mate (mates.json) print as one object, in their assembled position: a-b and b-c make one job. Job name
= its members' names joined with "+", in print.json order. A job of one part keeps the part name.
Members of a job must have the same "up" and the same "infill" (default 15); a "supports" entry on any member counts
for the job.
Stock: assembly.json "stock": {"pin.stl": {"diameter": 1.75}} names a length of filament that is cut, not printed. It is
accepted only when its mesh IS that rod (one body, straight, round, a box d x d x L, 1.75 mm within 0.05, 2 mm or longer)."""
import json
import math
import os
import tempfile

import trimesh

LINKS = ("print-in-place", "pivot-hold")
INFILL = 15
ROD_MM, ROD_TOL_MM, ROD_MIN_LENGTH_MM, ROD_VOLUME_TOL = 1.75, 0.05, 2.0, 0.02


def _json(folder, name):
    try:
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise ValueError(f"{name}: not valid JSON") from e


def _need(ok, message):
    if not ok:
        raise ValueError(message)


def rod(path):
    """(diameter mm, length mm, volume ratio to a cylinder, why not or None) of the mesh at `path`."""
    mesh = trimesh.load(path, force="mesh")
    extents = sorted(float(e) for e in mesh.bounding_box_oriented.primitive.extents)
    diameter, length = (extents[0] + extents[1]) / 2, extents[2]
    ratio = float(mesh.volume) / (math.pi * (diameter / 2) ** 2 * length) if diameter and length else 0.0
    why = None
    if mesh.body_count != 1 or not mesh.is_watertight:
        why = "it is not one closed body"
    elif extents[1] - extents[0] > ROD_TOL_MM or abs(diameter - ROD_MM) > ROD_TOL_MM:
        why = f"it is not a round {ROD_MM:g} mm rod"
    elif length < ROD_MIN_LENGTH_MM:
        why = f"it is shorter than {ROD_MIN_LENGTH_MM:g} mm"
    elif abs(ratio - 1) > ROD_VOLUME_TOL:
        why = "it is not a straight round rod"
    return diameter, length, ratio, why


def stock(folder):
    """{part: cut length in mm} of the stock declared in assembly.json. Raises ValueError (one line) unless every
    declared mesh is the rod, or when a stock part also has a print.json entry."""
    a = _json(folder, "assembly.json")
    declared = a.get("stock", {}) if isinstance(a, dict) else {}
    _need(isinstance(declared, dict), 'stock is {"pin.stl": {"diameter": 1.75}}')
    data = _json(folder, "print.json")
    printed = data.get("parts", {}) if isinstance(data, dict) else {}
    out = {}
    for name, spec in declared.items():
        _need(isinstance(spec, dict) and set(spec) == {"diameter"} and type(spec["diameter"]) in (int, float),
              f'stock {name}: write {{"diameter": 1.75}}')
        _need(abs(spec["diameter"] - ROD_MM) <= ROD_TOL_MM, f"stock {name}: only {ROD_MM:g} mm filament can be stock")
        try:
            diameter, length, ratio, why = rod(os.path.join(folder, name))
        except Exception as e:
            raise ValueError(f"stock {name}: {type(e).__name__}: {e}") from e
        _need(not why, f"stock {name}: {why}: measured diameter {diameter:.2f} mm, volume {ratio:.3f} of a cylinder")
        _need(name not in printed, f"stock {name}: remove it from print.json")
        out[name] = length
    return out


def note(length):
    """The text the guide and printable show for a part that is cut, not printed."""
    return f"cut {length:.1f} mm of {ROD_MM:g} mm filament"


def _up(v):
    _need(not isinstance(v, list) or all(type(c) in (int, float) for c in v), f"print.json: up must be three numbers, got {v}")
    return [c / math.hypot(*v) for c in v] if isinstance(v, list) and len(v) == 3 and any(v) else v


def read(folder):
    """The print jobs of print.json, in order: [{"name", "members", "joined", "entry", "listed", "problem"}]. "entry" is the first
    member's print.json entry, "listed" the reason of a "supports" entry on any member (else None), "problem" one line
    or None (members that differ in up or infill). Raises ValueError (one line) for stock that is not the rod."""
    stock(folder)
    data = _json(folder, "print.json")
    entries = data["parts"]
    mates = _json(folder, "mates.json")
    groups = [[name] for name in entries]
    for m in mates if isinstance(mates, list) else []:
        if not isinstance(m, dict) or m.get("kind") not in LINKS:
            continue
        _need(isinstance(m.get("a"), str) and isinstance(m.get("b"), str), f"mates.json: a and b must be part names, got {m.get('a')} and {m.get('b')}")
        if m["a"] in entries and m["b"] in entries:
            ga, gb = (next(g for g in groups if m[k] in g) for k in ("a", "b"))
            if ga is not gb:
                ga.extend(gb)
                groups.remove(gb)
    reasons = {s["part"]: s["reason"] for s in data.get("supports", []) if isinstance(s, dict) and "part" in s}
    out = []
    for g in groups:
        g.sort(key=list(entries).index)
        first = entries[g[0]]
        problem = None
        for name in g[1:]:
            e = entries[name]
            if not (isinstance(e, dict) and isinstance(first, dict)):
                continue
            if _up(e.get("up")) != _up(first.get("up")) or e.get("infill", INFILL) != first.get("infill", INFILL):
                problem = (f"{g[0]} and {name} print as one job, so they need the same up and infill "
                           f"(got up {first.get('up')} infill {first.get('infill', INFILL)} and up {e.get('up')} "
                           f"infill {e.get('infill', INFILL)})")
                break
        out.append({"name": "+".join(g), "members": g, "entry": first, "problem": problem, "joined": len(g) > 1,
                    "listed": next((reasons[n] for n in g if n in reasons), None)})
    return sorted(out, key=lambda j: list(entries).index(j["members"][0]))


def joined(folder):
    """Groups (lists of two or more part names) that print as one object, from mates.json alone."""
    mates = _json(folder, "mates.json")
    groups = []
    for m in mates if isinstance(mates, list) else []:
        if isinstance(m, dict) and m.get("kind") in LINKS and isinstance(m.get("a"), str) and isinstance(m.get("b"), str):
            found = [g for g in groups if m["a"] in g or m["b"] in g]
            merged = list(dict.fromkeys([x for g in found for x in g] + [m["a"], m["b"]]))
            groups = [g for g in groups if g not in found] + [merged]
    return groups


def stl(folder, job, work):
    """Path of the job's mesh: the part itself for one member, else the members joined in their assembled position,
    written into a new folder in `work` (two jobs can have the same file names)."""
    if len(job["members"]) == 1:
        return os.path.join(folder, job["members"][0])
    meshes = [trimesh.load(os.path.join(folder, m), force="mesh") for m in job["members"]]
    for name, mesh in zip(job["members"], meshes):
        _need(len(mesh.faces), f"{name}: no triangles in it, the file is damaged or empty")
    path = os.path.join(tempfile.mkdtemp(dir=work), "+".join(os.path.splitext(os.path.basename(m))[0] for m in job["members"]) + ".stl")
    trimesh.util.concatenate(meshes).export(path)
    return path


def size_text(path):
    """' job size X x Y x Z mm' of the mesh at `path`, in model axes."""
    x, y, z = trimesh.load(path, force="mesh").extents
    return f" job size {x:.1f} x {y:.1f} x {z:.1f} mm"
