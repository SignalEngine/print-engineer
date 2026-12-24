"""print-engineer style <folder>: restyle a part's outer skin and prove every fit is still where it was.
<folder>/style.json: {"parts": {"torso.stl": {"skin_before": "style/torso.skin0.stl", "skin": "style/torso.skin.stl",
"bed_z": 0.0, "ops": [["add", "style/wedge.stl"], ["cut", "style/bay.stl"]], "keep": [[x0, x1, y0, y1, z0, z1]]}}}.
Rebuild = skin trimmed flat at bed_z, then the ops in order (add = union, cut = difference). Per part: (1) recipe check
(the UNstyled skin rebuilds the part), (2) fit drift (points on the original part that lie on an op, deep inside the skin,
must stay within TOL of the styled part), (3) keep zones. Writes <folder>/styled/ (the folder tree copied, styled parts
written over them) and styled/style-report.json, plus .pe-owned.json (what the run wrote: a later run replaces styled/ only if it still matches). An op or keep box that no original point reaches is "not measured" and
fails. Keep is two-way. The output is built in a temp folder and swapped in last. Exit 0 all pass, 1 a check failed, 2 input problem."""
import json
import math
import os
import shutil
import sys
import tempfile

import manifold3d
import numpy as np
import trimesh

from print_engineer import check, owned, slop

SKIN_MM, TOL, ON_OP, SAMPLES, SEED = 1.0, 0.05, 0.02, 40_000, 1
RECIPE_SAMPLES, RECIPE_VOL = 20_000, 0.001
CAP_MM, CHUNK, PLAIN_CHUNK, BIG = 2.0, 500, 4000, 50_000
KEYS = {"skin_before", "skin", "bed_z", "ops", "keep", "interfaces"}
INTERFACE_KEYS = {"void", "solid", "margin_mm"}
GENERATED = {"check.json", "printable.json", "sweep.json", "sweep.md", "look.png", "view.glb", "probe.json", "probe.md"}
TOP_SKIP = {"styled", "look-target", "guide", "style.json", "style-report.json", "print-projects", "cover-result", "3d-builds", owned.MANIFEST} | GENERATED
TOP_SKIP_START = (".styled-", ".look-target-", "print-projects-previous-", ".print-projects", ".cover-result-")
REGEN = GENERATED | {"look-target", "guide", "print-projects", "3d-builds"}
REGEN_START = (".look-target-", "print-projects-previous-", ".print-projects")


def _regenerated(name):
    """Top-level names that check/printable/look/sweep/probe/finish/export write into styled/: replaced by a new run."""
    n = name.casefold()
    return n in REGEN or (n.startswith(REGEN_START) and not n.endswith(".stl"))


def _skipped(name):
    """Top-level names a copy leaves out. Never an STL: we write none here, and check counts every one as an obstacle."""
    n = name.casefold()
    return n in TOP_SKIP or (n.startswith(TOP_SKIP_START) and not n.endswith(".stl"))


class StyleError(Exception):
    """One line for stderr."""


# ---- distances -----------------------------------------------------------------------------------------------------

def _dist(points, mesh, big=BIG):
    """Exact unsigned distance from each point to the mesh surface. Above `big` triangles: chunks of CHUNK points (sorted
    x, y, z), each queried against only the triangles within CAP_MM of the chunk, capped at CAP_MM."""
    points = np.asarray(points, float).reshape(-1, 3)
    out = np.zeros(len(points))
    if not len(points):
        return out
    if len(mesh.faces) <= big:
        for i in range(0, len(points), PLAIN_CHUNK):
            out[i:i + PLAIN_CHUNK] = mesh.nearest.on_surface(points[i:i + PLAIN_CHUNK])[1]
        return out
    tri = np.asarray(mesh.triangles)
    lo, hi = tri.min(axis=1), tri.max(axis=1)
    order = np.lexsort((points[:, 2], points[:, 1], points[:, 0]))
    for i in range(0, len(order), CHUNK):
        idx = order[i:i + CHUNK]
        pts = points[idx]
        near = ((hi >= pts.min(axis=0) - CAP_MM) & (lo <= pts.max(axis=0) + CAP_MM)).all(axis=1)
        if not near.any():
            out[idx] = CAP_MM
            continue
        sub = trimesh.Trimesh(vertices=tri[near].reshape(-1, 3), faces=np.arange(near.sum() * 3).reshape(-1, 3), process=False)
        out[idx] = np.minimum(sub.nearest.on_surface(pts)[1], CAP_MM)
    return out


# ---- reading the folder --------------------------------------------------------------------------------------------

def _num(v):
    return type(v) in (int, float) and math.isfinite(v)


def _inside(folder, rel, what):
    if not isinstance(rel, str) or not rel:
        raise StyleError(f"style.json: {what} must be a file path")
    if os.path.isabs(rel) or os.path.normpath(rel).split(os.sep)[0] == "..":
        raise StyleError(f"style.json: {what} {rel} must stay inside the folder")
    full = os.path.join(folder, rel)
    if not owned._within(os.path.realpath(full), os.path.realpath(folder)):
        raise StyleError(f"style.json: {what} {rel} must stay inside the folder")
    if not os.path.isfile(full):
        raise StyleError(f"{rel}: missing")
    return full


def _mesh(path, rel):
    try:
        m = trimesh.load(path, force="mesh")
    except Exception as e:
        raise StyleError(f"{rel}: cannot be read ({type(e).__name__})") from None
    if not isinstance(m, trimesh.Trimesh) or not len(m.faces):
        raise StyleError(f"{rel}: has no faces")
    m.merge_vertices(merge_norm=True)       # as slop.manifold: a .gltf keeps a corner per face
    if not slop.clean(m).is_watertight:
        raise StyleError(f"{rel}: is not watertight")
    return m


def check_interfaces(interfaces, where, allow_empty=False):
    """Raises StyleError unless `interfaces` is {name: {void, solid, margin_mm}}. `where` starts every message."""
    if not isinstance(interfaces, dict) or (not interfaces and not allow_empty):
        raise StyleError(f"{where} interfaces must be a nonempty object")
    for name, interface in interfaces.items():
        if not name.strip() or not name.isprintable():
            raise StyleError(f"{where} interface name {name!r} must be nonblank and printable")
        label = f"{where} interface {name!r}"
        if not isinstance(interface, dict):
            raise StyleError(f"{label} must be an object")
        for key in interface:
            if key not in INTERFACE_KEYS:
                raise StyleError(f"{label} has unknown key {key!r}")
        for key in ("void", "solid", "margin_mm"):
            if key not in interface:
                raise StyleError(f"{label} needs {key!r}")
        for group in ("void", "solid"):
            points = interface[group]
            if not (isinstance(points, list) and points and all(
                isinstance(point, list) and len(point) == 3 and all(_num(v) for v in point)
                for point in points
            )):
                raise StyleError(f"{label} {group!r} must be a nonempty list of finite [x, y, z] points")
        margin = interface["margin_mm"]
        if not _num(margin) or margin <= 0:
            raise StyleError(f"{label} 'margin_mm' must be positive and finite")


def plain_part(folder, part):
    """True when `part` is a top-level file name inside `folder`."""
    return bool(part) and os.path.basename(part) == part and ":" not in part and "\\" not in part and owned._within(
        os.path.realpath(os.path.join(folder, part)), os.path.realpath(folder))


def _read(folder):
    """Validates everything and loads every mesh before any boolean or write. -> list of part plans."""
    try:
        printed = check._read_json(folder, "print.json")
    except ValueError:
        raise StyleError("print.json: not valid JSON") from None
    if printed is None:
        raise StyleError("print.json: missing")
    if not isinstance(printed, dict) or not isinstance(printed.get("parts"), dict):
        raise StyleError('print.json: must be {"parts": {...}}')
    try:
        spec = check._read_json(folder, "style.json")
    except ValueError:
        raise StyleError("style.json: not valid JSON") from None
    if spec is None:
        raise StyleError("style.json: missing")
    if not (isinstance(spec, dict) and isinstance(spec.get("parts"), dict) and spec["parts"]):
        raise StyleError('style.json: must be {"parts": {part: {...}}} with at least one part')
    plans = []
    for part, ent in spec["parts"].items():
        if not plain_part(folder, part):
            raise StyleError(f"style.json: part {part} must be a top-level file name")
        if part not in printed["parts"]:
            raise StyleError(f"style.json: part {part} is not in print.json parts")
        if not os.path.isfile(os.path.join(folder, part)):
            raise StyleError(f"{part}: missing")
        if not isinstance(ent, dict):
            raise StyleError(f"style.json: part {part} must be an object")
        for k in ent:
            if k not in KEYS:
                raise StyleError(f'style.json: part {part} has unknown key "{k}"')
        for k in ("skin_before", "skin", "ops"):
            if k not in ent:
                raise StyleError(f'style.json: part {part} needs "{k}"')
        bed = ent.get("bed_z")
        if bed is not None and not _num(bed):
            raise StyleError(f'style.json: part {part} "bed_z" must be a number or null')
        if not isinstance(ent["ops"], list):
            raise StyleError(f'style.json: part {part} "ops" must be a list')
        ops = []
        for i, op in enumerate(ent["ops"]):
            if not (isinstance(op, list) and len(op) == 2 and op[0] in ("add", "cut")):
                raise StyleError(f'style.json: part {part} op {i} must be ["add" or "cut", path]')
            ops.append((op[0], op[1], _mesh(_inside(folder, op[1], f"part {part} op {i}"), op[1])))
        keep = ent.get("keep", [])
        if not isinstance(keep, list):
            raise StyleError(f'style.json: part {part} "keep" must be a list of boxes')
        for b in keep:
            if not (isinstance(b, list) and len(b) == 6 and all(_num(v) for v in b)
                    and b[0] < b[1] and b[2] < b[3] and b[4] < b[5]):
                raise StyleError(f"style.json: part {part} keep box must be [x0, x1, y0, y1, z0, z1] with x0<x1, y0<y1, z0<z1")
        interfaces = {}
        if "interfaces" in ent:
            interfaces = ent["interfaces"]
            check_interfaces(interfaces, f"style.json: part {part}")
        plans.append({"part": part, "bed_z": bed, "ops": ops, "keep": keep, "interfaces": interfaces,
                      "orig": _mesh(os.path.join(folder, part), part),
                      "skin_before": _mesh(_inside(folder, ent["skin_before"], f"part {part} skin_before"), ent["skin_before"]),
                      "skin": _mesh(_inside(folder, ent["skin"], f"part {part} skin"), ent["skin"])})
    return plans


# ---- booleans ------------------------------------------------------------------------------------------------------

def _man(m):
    return manifold3d.Manifold(manifold3d.Mesh(vert_properties=np.asarray(m.vertices, np.float32),
                                               tri_verts=np.asarray(m.faces, np.uint32)))


def _tri(man):
    me = man.to_mesh()
    return trimesh.Trimesh(np.asarray(me.vert_properties, float)[:, :3], np.asarray(me.tri_verts), process=False)


def _rebuild(part, skin, bed_z, ops):
    m = _man(skin)
    if bed_z is not None:
        m = m.trim_by_plane([0, 0, 1], float(bed_z))
    if m.is_empty():
        raise StyleError(f"{part}: the skin is empty after the bed trim")
    skin_trim = _tri(m)
    for kind, _, mesh in ops:
        o = _man(mesh)
        m = m + o if kind == "add" else m - o
        if m.status() != manifold3d.Error.NoError or m.is_empty():
            raise StyleError(f"{part}: a boolean failed or left nothing")
    return _tri(m), skin_trim


# ---- the three checks ----------------------------------------------------------------------------------------------

def _recipe(plan):
    rebuilt, _ = _rebuild(plan["part"], plan["skin_before"], plan["bed_z"], plan["ops"])
    orig = plan["orig"]
    a = trimesh.sample.sample_surface_even(orig, RECIPE_SAMPLES, seed=SEED)[0]
    b = trimesh.sample.sample_surface_even(rebuilt, RECIPE_SAMPLES, seed=SEED)[0]
    r = {"vol_ratio": float(rebuilt.volume / orig.volume), "max_part_to_rebuilt": float(_dist(a, rebuilt).max()),
         "max_rebuilt_to_part": float(_dist(b, orig).max())}
    r["pass"] = bool(abs(r["vol_ratio"] - 1) <= RECIPE_VOL and max(r["max_part_to_rebuilt"], r["max_rebuilt_to_part"]) <= TOL)
    return r


def _union(mesh):
    """The mesh with the faces buried inside overlapping shells removed; the mesh itself when it has one solid shell, or
    when manifold3d cannot read it."""
    shells = mesh.split(only_watertight=False)
    solid = [s for s in shells if s.volume > 0]
    if len(solid) < 2:
        return mesh
    try:
        bodies = [(s.volume, slop.manifold(s)) for s in solid]
        for hole in (s for s in shells if s.volume < 0):      # a cavity belongs to the smallest solid around it
            hole = slop.manifold(trimesh.Trimesh(hole.vertices, hole.faces[:, ::-1]))
            owner = min((i for i, (_, b) in enumerate(bodies) if (hole - b).volume() <= slop.OVERLAP_MM3),
                        key=lambda i: bodies[i][0])
            bodies[owner] = (bodies[owner][0], bodies[owner][1] - hole)
        whole = manifold3d.Manifold.batch_boolean([b for _, b in bodies], manifold3d.OpType.Add).to_mesh()
        return trimesh.Trimesh(whole.vert_properties[:, :3], whole.tri_verts)
    except ValueError:
        return mesh


def depth(mesh, points):
    """mm from each point to the surface: positive in material, negative outside. An STL of overlapping closed shells counts
    as their union. The side comes from the winding number (trimesh's signed_distance asks only the nearest triangle)."""
    mesh = _union(mesh)
    points = np.asarray(points, dtype=float)
    out = np.empty(len(points))
    for i, point in enumerate(points):
        a, b, c = np.moveaxis(mesh.triangles - point, 1, 0)
        la, lb, lc = (np.linalg.norm(v, axis=1) for v in (a, b, c))
        over = np.einsum("ij,ij->i", a, np.cross(b, c))
        under = (la * lb * lc + np.einsum("ij,ij->i", a, b) * lc + np.einsum("ij,ij->i", b, c) * la
                 + np.einsum("ij,ij->i", c, a) * lb)
        out[i] = 1 if np.arctan2(over, under).sum() / (2 * np.pi) > 0.5 else -1
    return out * trimesh.proximity.closest_point(mesh, points)[1]


def _interface_states(mesh, interfaces):
    points = [point for interface in interfaces.values() for group in ("void", "solid") for point in interface[group]]
    try:
        distances = depth(mesh, points)
    except Exception:
        distances = np.full(len(points), np.nan)

    states = {}
    offset = 0
    for name, interface in interfaces.items():
        row = {}
        for group, sign in (("void", -1), ("solid", 1)):
            end = offset + len(interface[group])
            clearances = sign * distances[offset:end]
            row[f"min_{group}_clearance_mm"] = float(clearances.min()) if np.isfinite(clearances).all() else None
            offset = end
        row["pass"] = all(clearance is not None and clearance >= interface["margin_mm"] for clearance in row.values())
        states[name] = row
    return states


def _judge(plan):
    """-> (styled mesh, report entry). The recipe check runs first; on a fail fits and keep are None."""
    rec = _recipe(plan)
    entry = {"recipe": rec, "fits": None, "keep": None, "pass": False}
    interfaces = plan["interfaces"]
    if interfaces:
        originals = _interface_states(plan["orig"], interfaces)
        entry["interfaces"] = {name: {"original": row, "styled": None} for name, row in originals.items()}
    _, skin0 = _rebuild(plan["part"], plan["skin_before"], plan["bed_z"], [])
    styled, _ = _rebuild(plan["part"], plan["skin"], plan["bed_z"], plan["ops"])
    if not rec["pass"]:
        entry["styled"] = False
        return styled, entry
    pts = trimesh.sample.sample_surface_even(plan["orig"], SAMPLES, seed=SEED)[0]
    deep = _dist(pts, skin0) > SKIN_MM
    boxes_o = [_in_box(pts, b) for b in plan["keep"]]
    inbox = np.any(boxes_o, axis=0) if boxes_o else np.zeros(len(pts), bool)
    on_op = [np.zeros(len(pts), bool) for _ in plan["ops"]]
    for on, (_, _, mesh) in zip(on_op, plan["ops"], strict=True):
        on[deep] = _dist(pts[deep], mesh) <= ON_OP
    need = inbox | np.any(on_op, axis=0) if on_op else inbox
    d_styled = np.zeros(len(pts))
    d_styled[need] = _dist(pts[need], styled)             # only the points a check looks at
    fits = {}
    for i, ((_, rel, _), on) in enumerate(zip(plan["ops"], on_op, strict=True)):
        d = d_styled[on]
        fits[f"{i}:{rel}"] = {"n": int(on.sum()), "max": float(d.max()) if len(d) else 0.0,
                              "p95": float(np.percentile(d, 95)) if len(d) else 0.0}
    sty = trimesh.sample.sample_surface_even(styled, SAMPLES, seed=SEED)[0] if plan["keep"] else np.zeros((0, 3))
    boxes_s = [_in_box(sty, b) for b in plan["keep"]]
    d_orig = np.zeros(len(sty))                            # two-way: the styled part's own points, against the original
    if boxes_s:
        ins = np.any(boxes_s, axis=0)
        d_orig[ins] = _dist(sty[ins], plan["orig"])
    keep = []
    for mo, ms in zip(boxes_o, boxes_s, strict=True):
        both = np.concatenate([d_styled[mo], d_orig[ms]])
        keep.append({"n_orig": int(mo.sum()), "n_styled": int(ms.sum()), "max": float(both.max()) if len(both) else 0.0})
    entry["fits"], entry["keep"] = fits, keep
    entry["pass"] = bool(all(f["n"] > 0 and f["max"] <= TOL for f in fits.values())
                         and all(k["n_orig"] > 0 and k["max"] <= TOL for k in keep))
    entry["styled"] = True
    if interfaces:
        candidates = _interface_states(styled, interfaces)
        for name, row in candidates.items():
            entry["interfaces"][name]["styled"] = row
        entry["styled"] = all(row["pass"] for pair in entry["interfaces"].values() for row in pair.values())
        entry["pass"] = entry["pass"] and entry["styled"]
    return styled, entry


def _in_box(pts, b):
    x0, x1, y0, y1, z0, z1 = b
    return ((pts[:, 0] >= x0) & (pts[:, 0] <= x1) & (pts[:, 1] >= y0) & (pts[:, 1] <= y1)
            & (pts[:, 2] >= z0) & (pts[:, 2] <= z1))


def _line(part, e):
    r = e["recipe"]
    failed_interfaces = [
        f"{name} ({state})"
        for name, pair in e.get("interfaces", {}).items()
        for state, row in pair.items()
        if row is not None and not row["pass"]
    ]
    interface_status = f" | interfaces FAIL {', '.join(failed_interfaces)}" if failed_interfaces else ""
    if not r["pass"]:
        return (f"STYLE {part}: recipe FAIL (vol ratio {r['vol_ratio']:.3f}, max "
                f"{max(r['max_part_to_rebuilt'], r['max_rebuilt_to_part']):.3f} mm){interface_status} | FAIL")
    fits = e["fits"]
    worst = max((f["max"] for f in fits.values()), default=0.0)
    names = ", ".join(f"{k} {f['max']:.3f}" for k, f in fits.items())
    bad = [f"{k} not measured" if f["n"] == 0 else k for k, f in fits.items() if f["n"] == 0 or f["max"] > TOL]
    fit = f"fits FAIL max {worst:.3f} mm ({', '.join(bad)})" if bad else f"fits max {worst:.3f} mm ({names})"
    boxes = e["keep"]
    k = max((b["max"] for b in boxes), default=0.0)
    first = next(((i, b) for i, b in enumerate(boxes) if b["n_orig"] == 0 or b["max"] > TOL), None)
    if first is None:
        keep = f"keep max {k:.3f} mm"
    elif first[1]["n_orig"] == 0:
        keep = f"keep FAIL box {first[0]} not measured"
    else:
        keep = f"keep FAIL box {first[0]} max {first[1]['max']:.3f} mm"
    return f"STYLE {part}: recipe ok | {fit} | {keep}{interface_status} | {'PASS' if e['pass'] else 'FAIL'}"


def _round(o):
    if isinstance(o, float):
        return round(o, 4)
    if isinstance(o, dict):
        return {k: _round(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_round(v) for v in o]
    return o


# ---- the command ---------------------------------------------------------------------------------------------------

def _check_output(folder):
    out = os.path.join(folder, "styled")
    if os.path.islink(out) or (os.path.exists(out) and not os.path.isdir(out)):
        raise StyleError("styled: is a link or a file, not a folder; remove it first")
    try:
        owned.check(out, "style", "styled", _regenerated)
    except owned.NotOwned as e:
        raise StyleError(str(e)) from None
    return out


def _tree(folder):
    """Relative paths of the plain files to copy: the whole tree minus the top-level exclusions. A link or junction anywhere
    (every top-level entry included, skipped or not) is refused."""
    files, root = [], os.path.realpath(folder)
    for n in os.listdir(folder):
        if os.path.islink(os.path.join(folder, n)):
            raise StyleError(f"{n}: is a link; style copies plain files only")
    for r, dirs, names in os.walk(folder):
        if r == folder:
            dirs[:] = [d for d in dirs if not _skipped(d)]
            names = [n for n in names if not _skipped(n)]
        if not owned._within(os.path.realpath(r), root):
            raise StyleError(f"{os.path.relpath(r, folder)}: leads out of the folder; style copies plain files only")
        for n in dirs + names:
            p = os.path.join(r, n)
            if os.path.islink(p):
                raise StyleError(f"{os.path.relpath(p, folder)}: is a link; style copies plain files only")
        files += [os.path.relpath(os.path.join(r, n), folder) for n in names if os.path.isfile(os.path.join(r, n))]
    return files


def _run(folder):
    if not os.path.isdir(folder):
        raise StyleError(f"{folder}: not a folder")
    out = _check_output(folder)
    plans = _read(folder)
    files = _tree(folder)                                # still before any boolean or write
    results = {p["part"]: _judge(p) for p in plans}      # every boolean before any write
    tmp = tempfile.mkdtemp(dir=folder, prefix=".styled-")
    try:
        for rel in files:
            for d in reversed([*owned._parents(rel)]):         # each folder keeps its own access bits
                if not os.path.isdir(os.path.join(tmp, d)):
                    os.mkdir(os.path.join(tmp, d))
                    owned.copy_mode(os.path.join(folder, d), os.path.join(tmp, d))
            shutil.copyfile(os.path.join(folder, rel), os.path.join(tmp, rel))
            owned.copy_mode(os.path.join(folder, rel), os.path.join(tmp, rel))
        lines, report = [], {}
        for part, (styled, entry) in results.items():
            if entry.pop("styled"):
                styled.export(os.path.join(tmp, part))
            lines.append(_line(part, entry))
            report[part] = _round(entry)
        failed = sum(1 for _, e in results.values() if not e["pass"])
        with open(os.path.join(tmp, "style-report.json"), "w", encoding="utf-8") as f:
            json.dump({"parts": report}, f, indent=1)
        owned.write(tmp, "style")
        try:
            owned.replace(out, "style", "styled", tmp, _regenerated)
        except owned.NotOwned as e:
            raise StyleError(str(e)) from None
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    lines.append("STYLE: PASS" if not failed else f"STYLE: FAIL ({failed} parts)")
    print("\n".join(lines))
    return 1 if failed else 0


def main(folder):
    try:
        return _run(folder)
    except Exception as e:
        msg = str(e) if isinstance(e, StyleError) else f"{type(e).__name__}: {e}"
        print(f"style: {msg}".splitlines()[0], file=sys.stderr)
        return 2
