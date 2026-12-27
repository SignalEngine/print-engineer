"""Nothing may float: each non-fixed body is pushed 1 mm. At an intermediate assembly step only that step's "down" push
is judged; the final step and the covers-off pass are judged along +-x, +-y, +-z. Printed parts are pushed at their
printed size (shrunk by the printer error). On a declared motion axis only the fixed body (and parts glued to it) stops
the run. There is exactly one fixed body, at every step. A glued pair counts only with a passing "glue" mate, and only once both its parts are in. A pair with a passing "snap" or "screw"
mate counts as glued without being listed (such a cover still comes off in covers_off). A bought part's keep-out
boxes may not be entered by any printed part; they hold nothing. chains() measures the stacked play of a part chain. free_travel steps to the first contact (slop.first_contact).
A motion entry with "removable": true may leave by design: its opening push is a NOTE only when free travel exceeds the
declared travel and the part then slides clear past every fixed body (other moving parts are not checked); otherwise it FAILs because the part cannot come out. The closing push must stop within PUSH_MM.

<folder>/assembly.json = {"steps": [{"add": ["a.stl"], "down": "-z"},
  {"add": [{"part": "bought:sg90", "pos": [x, y, z], "rot": [rx, ry, rz]}]}],       (the last step has no "down")
  "fixed": [ids], "covers": [ids], "glued": [[a, b]], "motion": {id: {"axis": "x|y|z", "travel": mm, "removable": bool}},
  "chains": [{"name": "...", "parts": [ordered ids], "axis": "x|y|z", "limit_mm": mm}],
  "hinges": {id: {"on": id, "point": [x, y, z], "axis": "x|y|z", "sign": 1|-1, "limit": degrees}}}
"hinges" (judged by sweep.py): the part turns about the line through "point" along "axis", from the drawn (closed)
position up to "limit" degrees (over 0, at most 360); "sign" 1 (default) is the right-hand rule about the + axis. The
holding rows, ways in and drop checks ignore it.
"stock": {"pin.stl": {"diameter": 1.75}} names a cut length of filament: the mesh must be that rod (jobs.stock), it is held and
swept like any part but never printed.
A step may also carry "tools", "consumables" (lists of text) and "note" (text): only guide.py reads them.
STLs are relative to the folder and already in the assembled pose."""
import hashlib
import json
import math
import os

import manifold3d as mf
import numpy as np

from print_engineer import loads as loads_mod, materials, strength
from print_engineer import bought, fits, jobs, reasons, slop

DIRS = {"+x": (1, 0, 0), "-x": (-1, 0, 0), "+y": (0, 1, 0), "-y": (0, -1, 0), "+z": (0, 0, 1), "-z": (0, 0, -1)}
ORDER = ("+z", "-z", "+x", "-x", "+y", "-y")      # the order a way in is looked for (the guide takes the first)
TOL = slop.OVERLAP_MM3
PUSH_MM = 1.0
REMOVAL_INTERVAL_BUDGET = 256  # cap ambiguous sweeps, fail closed
REMOVAL_INCONCLUSIVE = "removal path could not be verified within the sweep budget"
MAX_TRAVEL_MM = 300     # bed-size class; the search steps along the whole travel
CHAIN_SEARCH_MM = 20    # a pair still free this far is not captured
KEYS = ("steps", "fixed", "covers", "glued", "motion", "chains", "flex", "stock", "hinges")    # flex, hinges: judged by sweep.py
HINGE_KEYS = ("on", "point", "axis", "limit")    # plus optional "sign"
MOTION_KEYS = ("axis", "travel", "sign", "coupled", "removable")    # sign, coupled, removable: validated by sweep.py
GUIDE_KEYS = ("tools", "consumables", "note")    # read by guide.py
SNAP_KEYS = ("feature", "length_mm", "thickness_mm", "width_mm", "material", "layers", "repeated", "deflection_mm",
             "force_n")    # strength.py's row, from its docstring


def row(step, part, direction, travel=None, held_by=(), status="FAIL", **why):
    return dict(step=step, part=part, direction=direction, travel=travel, held_by=list(held_by), status=status, **why)


_shrunk = {}     # {(mesh, error): solid}: one check asks for the same parts up to three times


def printed_size(solids, error):
    """{id: solid at its printed size}; bought parts keep theirs. A part alone meets nothing, so it stays as drawn: on a
    fine mesh the shrink takes minutes."""
    if len(solids) == 1:
        return dict(solids)
    out = {}
    for name, solid in solids.items():
        if not name.startswith("bought:"):
            mesh = solid.to_mesh64()
            key = (hashlib.sha256(np.asarray(mesh.vert_properties).tobytes() + np.asarray(mesh.tri_verts).tobytes()).digest(), error)
            if key not in _shrunk:
                _shrunk[key] = slop.shrink(solid, error)
            solid = _shrunk[key]
        out[name] = solid
    return out


def _hits(solid, others):
    return [name for name, other in others.items() if (solid ^ other).volume() > TOL]


def free_travel(solid, others, v, dmax, iters=9):
    """Largest slide (mm, capped at dmax) along v before the first overlap."""
    t = slop.first_contact(lambda d: bool(_hits(solid.translate([c * d for c in v]), others)), dmax, iters)
    return dmax if t is None else round(t, 3)


def clear(solid, others, v):
    """Slide (mm) along v after which the boxes no longer overlap, so nothing further on can be hit."""
    if not others:
        return 0.0
    axis = next(i for i in range(3) if v[i])
    box = solid.bounding_box()
    if v[axis] > 0:
        return max(0.0, max(o.bounding_box()[axis + 3] for o in others.values()) - box[axis])
    return max(0.0, box[axis + 3] - min(o.bounding_box()[axis] for o in others.values()))


def exits(solid, others):
    """{direction: slide to clear the boxes} for each of the six straight directions in which `solid` leaves `others`
    without touching them, in ORDER. A slide within 0.001 mm of the full distance counts as the full distance."""
    out = {}
    for name in ORDER:
        far = clear(solid, others, DIRS[name])
        if not far or free_travel(solid, others, DIRS[name], far) >= far - 0.001:
            out[name] = far
    return out


def _comes_out(solid, stops, v):
    """True for a verified exit, False for a collision, None if the search is inconclusive."""
    i, sign = next((i, c) for i, c in enumerate(v) if c)
    lo, hi = solid.bounding_box()[i], solid.bounding_box()[i + 3]
    if not stops:
        return True
    bounds = [s.bounding_box() for s in stops.values()]
    clear = max(b[i + 3] for b in bounds) - lo if sign > 0 else hi - min(b[i] for b in bounds)
    if clear <= 0:
        return True

    # The swept solid is the starting solid plus the prisms from its forward-facing
    # triangles. Its cost depends on the mesh, rather than the distance traveled.
    mesh = solid.to_mesh64()
    vertices = np.asarray(mesh.vert_properties)[:, :3]
    triangles = vertices[mesh.tri_verts]
    normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    forward = triangles[normals[:, i] * sign > 0]
    direction = np.asarray(v)

    # A swept overlap bounds every pose in the interval. Split uncertain
    # intervals so small contacts at different poses do not add up to a jam.
    pending = [(0.0, clear)]
    for _ in range(REMOVAL_INTERVAL_BUDGET):
        if not pending:
            return True
        start, end = pending.pop()
        offset = direction * start
        shift = direction * (end - start)
        prisms = [mf.Manifold.hull_points(np.concatenate((face, face + shift)))
                  for face in forward]
        swept = mf.Manifold.batch_boolean([solid, *prisms], mf.OpType.Add)
        _need(swept.status() == mf.Error.NoError, f"removal sweep failed: {swept.status()}")
        if not _hits(swept.translate(offset), stops):
            continue
        mid = (start + end) / 2
        if _hits(solid.translate(direction * mid), stops):
            return False
        if mid in (start, end):
            return None
        pending.extend(((mid, end), (start, mid)))
    return None if pending else True


def _need(ok, message):
    if not ok:
        raise ValueError(message)


def snap(mate, sf=None):
    """(ok, text) of loads.snap_mate on a snap mate (sf: requirements.json's safety factor, None without the file).
    Validated here: loads trusts its row."""
    missing = [k for k in SNAP_KEYS if k not in mate]
    _need(not missing, f"snap mate is missing {', '.join(missing)}")
    known = strength.STRAIN_LIMIT if mate["feature"] == "flex" else materials.names()   # sweep.py indexes STRAIN_LIMIT for flex entries
    _need(isinstance(mate["material"], str) and mate["material"] in known, f"no strength numbers for material {mate['material']!r}")
    _need(mate["layers"] in ("along", "across"), 'layers is "along" or "across"')
    _need(type(mate["repeated"]) is bool, "repeated is true or false")
    loads = [mate[k] for k in ("deflection_mm", "force_n") if mate[k] is not None]
    _need(len(loads) == 1, "a snap needs exactly one of deflection_mm or force_n")
    _need(all(type(v) in (int, float) and 0 < v < math.inf
              for v in (mate["length_mm"], mate["thickness_mm"], mate["width_mm"], *loads)),
          "lengths and loads must be numbers over 0")
    shape = mate.get("shape", "constant")
    _need(isinstance(shape, str) and shape in loads_mod.DEFLECTION_K, "shape must be one of constant, tapered")
    said = mate.get("allowable_source")
    _need(("allowable_pct" in mate) == ("allowable_source" in mate) and ("allowable_source" not in mate or isinstance(said, str) and said.strip()),
          "snap: coupon needs both allowable_pct and allowable_source")
    if "allowable_pct" in mate:
        _need(type(mate["allowable_pct"]) in (int, float) and 0 < mate["allowable_pct"] < math.inf, "allowable_pct must be a number over 0")
        _need(mate["force_n"] is None, "snap: allowable_pct cannot be used here: snap force-only has no formula here, so a coupon cannot be judged")
    return loads_mod.snap_mate(mate, sf)


STL_HEADER, STL_TRIANGLE = 84, 50      # a binary STL is an 80-byte header, a 4-byte count, then 50 bytes a triangle
MAC_MARK = b"\x00\x05\x16\x07"           # first bytes of a macOS "._" metadata file


def _binary_stl(path, head):
    size = os.path.getsize(path)
    return size >= STL_HEADER and size == STL_HEADER + STL_TRIANGLE * int.from_bytes(head[80:84], "little")


def _metadata_file(path):
    """True for a macOS "._" metadata file: the mark first, and not a mesh. A file that cannot be read is not one."""
    try:
        with open(path, "rb") as f:
            head = f.read(STL_HEADER)
        return head[:4] == MAC_MARK and not _binary_stl(path, head)
    except OSError:
        return False


def _same(path, other):
    try:
        return os.path.samefile(path, other)
    except OSError:
        return False


def models(folder, kinds=(".stl",), besides=()):
    """Names of the model files directly in `folder`, sorted, any case, hidden ones too, less the parts in `besides`
    (compared as files, so a link or another spelling of a part is the part). A macOS "._" metadata file is told by its
    first bytes, so a real mesh with such a name still counts; a file that cannot be read counts as a model file."""
    names = []
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if not name.lower().endswith(tuple(kinds)) or not os.path.isfile(path):
            continue
        if any(_same(path, os.path.join(folder, p)) for p in besides):
            continue
        if name.startswith("._") and _metadata_file(path):
            continue
        names.append(name)
    return names


def step_errors(steps):
    """Every step-direction problem in assembly.json "steps", as text: an intermediate step needs "down" (one of DIRS),
    the last step may not have one. Steps count from 1. Anything else wrong with a step is _read's to report."""
    out = []
    if not isinstance(steps, list):
        return out
    for number, step in enumerate(steps, 1):
        if not isinstance(step, dict):
            continue
        if number < len(steps) and not (isinstance(step.get("down"), str) and step["down"] in DIRS):
            out.append(f'step {number} needs "down": one of {", ".join(DIRS)} (which way gravity pulls during that step)')
        elif number == len(steps) and "down" in step:
            out.append(f'step {number} is the last step: remove "down" (it is judged in all directions)')
    return out


def _read(folder):
    """-> (solids {id: Manifold}, steps [[id]], assembly dict, keep-outs [(name, Manifold)]).
    Raises on anything it cannot trust."""
    with open(os.path.join(folder, "assembly.json"), encoding="utf-8") as f:
        a = json.load(f)
    _need(isinstance(a, dict) and not set(a) - set(KEYS), f"assembly.json must be an object with keys from {KEYS}")
    _need(isinstance(a.get("steps"), list) and a["steps"], "no steps")
    problem = jobs.name_problem(folder)          # glued bodies are keyed "+".join(members) in _bodies
    _need(problem is None, problem)
    _need(not step_errors(a["steps"]), "; ".join(step_errors(a["steps"])))
    registry = bought.load(folder)
    solids, steps, keepouts = {}, [], []
    for number, step in enumerate(a["steps"], 1):
        _need(isinstance(step, dict) and isinstance(step.get("add"), list) and step["add"], 'a step is {"add": [...]}')
        for key in ("tools", "consumables"):
            _need(isinstance(step.get(key, []), list) and all(isinstance(v, str) for v in step.get(key, [])),
                  f"step {number}: {key} is a list of text")
        _need(isinstance(step.get("note", ""), str), f"step {number}: note is text")
        judged = set(step) - set(GUIDE_KEYS)
        if number < len(a["steps"]):
            _need(judged == {"add", "down"} and isinstance(step["down"], str) and step["down"] in DIRS,
                  f'step {number} is intermediate: it needs "down" as one of {", ".join(DIRS)}')
        else:
            _need(judged == {"add"}, 'the last step is {"add": [...]}: it is judged in all directions, no "down"')
        ids = []
        for item in step["add"]:
            if isinstance(item, dict):
                part = item.get("part")
                _need(isinstance(part, str) and part.startswith("bought:"), f"bad bought part {item}")
                for key in ("pos", "rot"):
                    v = item.get(key)
                    _need(isinstance(v, list) and len(v) == 3 and all(type(c) in (int, float) and math.isfinite(c) for c in v),
                          f"{part}: {key} must be 3 numbers")
                _need(part not in solids, f"{part} added twice")
                solids[part] = bought.box(part[len("bought:"):], item["pos"], item["rot"], registry)
                keepouts += bought.keepouts(part[len("bought:"):], item["pos"], item["rot"], registry)
            else:
                part = item
                _need(isinstance(part, str) and not part.startswith("bought:"), f"bad part {item!r} (bought parts need a pose)")
                _need(part not in solids, f"{part} added twice")
                _need(not os.path.isabs(part) and ".." not in part.replace("\\", "/").split("/"), f"bad part {part!r}: it must be in this folder")
                solids[part] = slop.load(os.path.join(folder, part))
            ids.append(part)
        steps.append((ids, step.get("down")))
    a["stock"] = jobs.stock(folder)      # cut stock: the mesh must be the rod, else this raises
    _need(all(p in solids for p in a["stock"]), "stock is never added in steps")
    a.setdefault("fixed", [])
    a.setdefault("covers", [])
    a.setdefault("glued", [])
    a.setdefault("motion", {})
    _need(all(isinstance(a[k], list) for k in ("fixed", "covers", "glued")) and isinstance(a["motion"], dict),
          "fixed, covers, glued are lists; motion is an object")
    _need(all(isinstance(g, list) and len(g) == 2 for g in a["glued"]), "glued is a list of [a, b] pairs")
    for part in [*a["fixed"], *a["covers"], *a["motion"], *(p for g in a["glued"] for p in g)]:
        _need(isinstance(part, str) and part in solids, f"{part!r} is never added in steps")
    for part, m in a["motion"].items():
        unknown = sorted(set(m) - set(MOTION_KEYS)) if isinstance(m, dict) else []
        _need(not unknown, f"{part}: unknown motion key {', '.join(unknown)} (keys are {', '.join(MOTION_KEYS)})")
        _need(isinstance(m, dict) and m.get("axis") in ("x", "y", "z") and type(m.get("travel")) in (int, float)
              and 0 <= m["travel"] <= MAX_TRAVEL_MM,
              f'{part}: motion is {{"axis": "x|y|z", "travel": mm}}, travel from 0 to at most {MAX_TRAVEL_MM}')
    roles = [*set(a["fixed"]), *set(a["covers"]), *a["motion"]]
    twice = sorted({p for p in roles if roles.count(p) > 1})
    _need(not twice, f"more than one role (fixed, cover, motion): {', '.join(twice)}")
    a.setdefault("hinges", {})
    _hinges(a, solids)
    return solids, steps, a, keepouts


def glued_with(part, glued):
    """`part` and everything joined to it by glued pairs, directly or through other parts."""
    group = {part}
    while True:
        more = {p for pair in glued if group & set(pair) for p in pair} - group
        if not more:
            return group
        group |= more


def _number(v):
    return type(v) in (int, float) and math.isfinite(v)


def _hinges(a, solids):
    hinges = a["hinges"]
    _need(isinstance(hinges, dict), 'hinges is an object: {"lid.stl": {"on": "body.stl", ...}}')
    for part, h in hinges.items():
        _need(isinstance(h, dict) and set(h) - {"sign"} == set(HINGE_KEYS),
              f"{part}: a hinge has exactly the keys {', '.join(HINGE_KEYS)}, plus optionally sign")
        _need(isinstance(h["point"], list) and len(h["point"]) == 3 and all(map(_number, h["point"])),
              f"{part}: hinge point is 3 numbers")
        _need(h["axis"] in ("x", "y", "z"), f'{part}: hinge axis is "x", "y" or "z"')
        _need(type(h.get("sign", 1)) is int and h.get("sign", 1) in (1, -1), f"{part}: hinge sign is 1 or -1")
        _need(_number(h["limit"]) and 0 < h["limit"] <= 360, f"{part}: hinge limit is degrees, over 0 and at most 360")
        on = h["on"]
        _need(part in solids, f"hinged part {part!r} is never added in steps")
        _need(isinstance(on, str) and on in solids, f"{part}: hinge on {on!r} is never added in steps")
        _need(on != part, f"{part} is hinged on itself")
        box, line = solids[part].bounding_box(), "xyz".index(h["axis"])
        _need(all(box[i] - MAX_TRAVEL_MM <= h["point"][i] <= box[i + 3] + MAX_TRAVEL_MM for i in range(3) if i != line),
              f"{part}: hinge point is more than {MAX_TRAVEL_MM} mm from the part")
        _need(part not in a["fixed"] and part not in a["motion"], f"{part}: a hinged part cannot also be fixed or in motion")
        _need(not part.startswith("bought:"), f"{part}: a bought part cannot be hinged")
        _need(part not in a["stock"], f"{part}: stock cannot be hinged")
        _need(on not in hinges and on not in a["motion"],
              f"{part}: hinge on {on} is itself hinged or in motion (a chain is not followed)")
    hinge_bodies(a, a["glued"], a["glued"], "glued")


def hinge_bodies(a, rigid, joins, word):
    """Raise when a hinged part cannot turn, or is hinged on a part that moves. `rigid`: the pairs that turn as one
    piece; `joins`: the pairs that hold the part it is hinged on; `word` says how they are joined."""
    hinges = a["hinges"]
    for part, h in hinges.items():
        other = sorted(glued_with(part, rigid) & ({h["on"], *a["fixed"], *a["motion"], *hinges} - {part}))
        _need(not other, f"{part}: hinged, but {word} to {', '.join(other)}")
        held = sorted(glued_with(h["on"], joins) & {*a["motion"], *hinges})
        _need(not held, f"{part}: hinge on {h['on']}, which is {word} to a moving part: {', '.join(held)}")


def _groups(ids, a):
    """The parts in `ids` as joined components (tuples), using only the glue and snaps whose both parts are in `ids`."""
    groups = [[p] for p in ids]
    for x, y in a["glued"]:
        _need((x in a["covers"]) == (y in a["covers"]), f"cover cannot be glued to a non-cover: {x}, {y}")
    joins = a["glued"] + a["snaps"]
    for x, y in joins:
        if x in ids and y in ids:
            gx, gy = (next(g for g in groups if p in g) for p in (x, y))
            if gx is not gy:
                gx.extend(gy)
                groups.remove(gy)
    order = [p for g in joins for p in g]
    return [tuple(sorted(g, key=order.index) if len(g) > 1 else g) for g in groups]


def _bodies(solids, a, present):
    """{name: (solid, fixed, motion or None)} for the parts present now. A fixed body is also the motion end stop."""
    out = {}
    for members in _groups([p for p in solids if p in present], a):
        solid = _joined(solids, members)
        motions = [a["motion"][p] for p in members if p in a["motion"]]
        _need(all(m == motions[0] for m in motions), f"two different motions in one glued body: {'+'.join(members)}")
        motion = motions[0] if motions else None
        out["+".join(members)] = (solid, any(p in a["fixed"] for p in members), motion)
    return out


def _not_held(solid, others, v, pushed):
    """Why a push of PUSH_MM along v met nothing: free for slop.SEARCH_MM, or stopped only after so many mm, by what.
    `pushed` ({direction: parts hit by the push}) adds the directions that do hold, at an intermediate step."""
    t, hit = reasons.blocked(solid, others, v, slop.SEARCH_MM, _hits, free_travel)
    text = f"free for at least {slop.SEARCH_MM:g} mm" if t is None else f"stops only after {reasons.mm(t)} mm at {', '.join(hit) or 'nothing found'} (a push is {PUSH_MM:g} mm)"
    if pushed is not None:
        held = [d for d, h in pushed.items() if h]
        text += f"; held in: {', '.join(held)}" if held else "; held in no direction"
    return text


def _push(step, bodies, down=None):
    rows, edges = [], {}
    anchors = [n for n, b in bodies.items() if b[1]]
    if len(anchors) > 1:      # glue that joins them is not in yet: nothing says they stay put relative to each other
        rows.append(row(step, " | ".join(anchors), "fixed", why="two separate fixed bodies at this step"))
    for name, (solid, fixed, motion) in bodies.items():
        if fixed:
            continue
        others = {n: b[0] for n, b in bodies.items() if n != name}
        edges[name] = set()
        stops = {n: b[0] for n, b in bodies.items() if n != name and b[1]}
        pushed = {d: _hits(solid.translate([c * PUSH_MM for c in v]), stops if motion and d[1] == motion["axis"] else others)
                  for d, v in DIRS.items()}
        for d, v in DIRS.items():
            moves = motion and d[1] == motion["axis"]
            held = pushed[d]
            if not moves:
                edges[name].update(held)
            if down and d != down:
                continue
            if moves:
                run = free_travel(solid, stops, v, motion["travel"] + 2)
                opening = v["xyz".index(motion["axis"])] == motion.get("sign", 1)
                if motion.get("removable") is True and opening:
                    exit_clear = run > motion["travel"] and _comes_out(solid, stops, v)
                    if exit_clear:
                        rows.append(row(step, name, d, run, held, "NOTE", why="removable by design"))
                    else:
                        reason = REMOVAL_INCONCLUSIVE if exit_clear is None else "removable part cannot come out"
                        rows.append(row(step, name, d, run, held, "FAIL", why=reason))
                else:
                    allowed = PUSH_MM if motion.get("removable") is True else motion["travel"] + 1
                    moved = f"at least {run:g}" if run >= motion["travel"] + 2 else f"{run:g}"
                    rows.append(row(step, name, d, run, held, "PASS") if run <= allowed else
                                row(step, name, d, run, held, "FAIL", why=f"moves {moved} mm, allowed {allowed:g} mm"))
            else:
                rows.append(row(step, name, d, None, held, "PASS") if held else
                            row(step, name, d, None, held, why=_not_held(solid, others, v, pushed if down else None)))
    # a cluster that only holds itself floats: every body must reach a fixed one through its holders
    grounded = {n for n, b in bodies.items() if b[1]}
    while True:
        more = {n for n, held in edges.items() if n not in grounded and held & grounded}
        if not more:
            break
        grounded |= more
    rows += [row(step, n, "chain", None, sorted(held), why="held only by parts that do not reach the fixed part")
             for n, held in edges.items() if n not in grounded]
    return rows


def run(folder, checks=()):
    """Hold rows for the folder's assembly.json; `checks` are the mate results. Any bad input is one FAIL row, never a skip."""
    try:
        solids, steps, a, keepouts = _read(folder)
        a["snaps"] = [[c["a"], c["b"]] for c in checks if c["kind"] in ("snap", "screw") and c["status"] == "PASS"]
        rows, present = [], set()
        for name, space in keepouts:
            rows += [row(None, p, "keep-out", why=f"keep-out {name} blocked by {p}") for p, s in solids.items()
                     if not p.startswith("bought:") and (space ^ s).volume() > TOL]
        ids = list(solids)
        crossed = []
        for i, x in enumerate(ids):
            for y in ids[i + 1:]:
                shared = solids[x] ^ solids[y]
                if shared.volume() > TOL:
                    crossed.append(f"{x} and {y} share {shared.volume():.4f} mm3 at {reasons.overlap_place(shared.bounding_box())}")
        _need(not crossed, f"parts overlap as modelled: {'; '.join(crossed)}")
        glue = [{c["a"], c["b"]} for c in checks if c["kind"] == "glue" and c["status"] == "PASS"]
        for x, y in a["glued"]:
            _need({x, y} in glue, f"no passing glue mate in mates.json for {x} and {y}")
        anchors = ["+".join(g) for g in _groups(list(solids), a) if any(p in a["fixed"] for p in g)]
        _need(len(anchors) == 1, f"there must be one fixed body, found {len(anchors)}: {', '.join(anchors)}".rstrip(": "))
        error = fits.printer_error()
        printed = printed_size(solids, error)
        for n, (added, down) in enumerate(steps, 1):
            present |= set(added)
            rows += _push(n, _bodies(printed, a, present), down)
        removable = {p for p, m in a["motion"].items() if m.get("removable") is True}
        removable_bodies = {p for group in _groups(list(solids), a) if set(group) & removable for p in group}
        rows += _push("covers_off", _bodies(printed, a, present - set(a["covers"]) - removable_bodies))
        if a["hinges"]:
            rows += _lids_open(printed, a, present, checks)
    except Exception as e:  # fail closed
        return [row(None, "assembly.json", None, why=f"{type(e).__name__}: {e}")]
    return rows


def _lids_open(solids, a, present, checks):
    """NOTE rows for what turns and comes loose once its clips are let go. A clip opens when the lid does, so either it is
    the hinge itself (a snap-in hinge) or the lid has none: the shapes do not say which, so this is never a FAIL."""
    from print_engineer import sweep    # sweep imports hold
    firm = a["glued"] + [[c["a"], c["b"]] for c in checks if c["kind"] == "screw" and c["status"] == "PASS"
                         and not any(sweep._on_line(c, h) for h in a["hinges"].values())]
    sides = [(glued_with(part, firm), glued_with(h["on"], firm)) for part, h in a["hinges"].items()]
    latches = [{c["a"], c["b"]} for c in checks if c["kind"] == "snap" and c["status"] == "PASS"
               and any({c["a"], c["b"]} & lid and {c["a"], c["b"]} & base for lid, base in sides)]
    if not latches:
        return []
    turning = set().union(*(lid for lid, _ in sides))
    opened = {**a, "snaps": [pair for pair in a["snaps"] if set(pair) not in latches]}
    loose = {}
    for r in _push("lid_open", _bodies(solids, opened, present)):
        if r["status"] == "FAIL" and set(r["part"].split("+")) & turning:
            loose.setdefault(r["part"], []).append(r["direction"])
    return [row("lid_open", name, "clip open", why=f"only its clip holds it ({', '.join(ways)}): fine for a snap-in hinge, "
                "but a clip that opens is a latch, and then the hinge must hold the lid", status="NOTE") for name, ways in loose.items()]


def _joined(solids, names):
    """The named solids as one."""
    whole = solids[names[0]]
    for name in names[1:]:
        whole = whole + solids[name]
    return whole


def _stopped_in(solid, placed):
    """Each of the six directions with the free distance and the parts hit there, longest first (ties keep ORDER)."""
    found = []
    for name in ORDER:
        t, hit = reasons.blocked(solid, placed, DIRS[name], clear(solid, placed, DIRS[name]), _hits, free_travel)
        found.append((t or 0, f"{name} {reasons.mm(t or 0)} mm ({', '.join(hit)})" if hit else f"{name} {reasons.mm(t or 0)} mm"))
    return ", ".join(text for _, text in sorted(found, key=lambda f: -f[0]))


def ways_in(folder, checks=()):
    """One row per part, in step and list order: each part is slid out along +-x, +-y, +-z at its printed size (bought
    parts at registry size) against the parts placed before it. PASS = a straight way out, so a straight way in.
    No straight way = FAIL "no straight way in at step N", except: a part with a passing snap mate with a part already
    placed is a NOTE (goes in by flexing its snap), and a "motion" part that is not removable is a NOTE (goes in past
    its own stop). A "motion" part also passes when its declared opening motion takes it clear out.
    Parts that print joined go in as one body and get the same row each. A snap or stop excuses only a member that has
    no straight way in alone; the other members, as one body, must have a straight way in, else FAIL. A unit where
    every member is excused, or where no member is, FAILs (fail closed).
    Known limit: a part that goes in by a tilt or by two moves fails. No assembly.json: no rows (run() judges bad input)."""
    if not os.path.exists(os.path.join(folder, "assembly.json")):
        return []
    try:
        solids, steps, a, _ = _read(folder)
    except Exception:  # run() reports this
        return []
    try:
        error = fits.printer_error()
        printed = printed_size(solids, error)
        snaps = [(c["a"], c["b"]) for c in checks if c["kind"] == "snap" and c["status"] == "PASS"]
        rows, placed = [], {}
        together = jobs.joined(folder)      # print-in-place / pivot-hold parts go in as one body
        for n, (added, _) in enumerate(steps, 1):
            units, seen = [], set()
            for part in added:
                group = next((g for g in together if part in g), [part])
                if part in seen:
                    continue
                if any(m not in added for m in group if m in printed):
                    rows.append(row(n, part, "way in", why=f"{part} prints joined to {', '.join(m for m in group if m != part)}: "
                                    f"they must be added in the same step"))
                    placed[part] = printed[part]
                    seen.add(part)
                    continue
                members = [m for m in dict.fromkeys(added) if m in group]
                seen.update(members)
                units.append(members)
            for members in units:
                solid = _joined(printed, members)
                motions = {m: a["motion"][m] for m in members if m in a["motion"]}
                stopped = {m for m, v in motions.items() if v.get("removable") is not True}
                snapped = {p for s in snaps for p, q in (s, s[::-1]) if p in members and q in placed} - set(motions)

                # a stop or snap excuses a part that cannot get in alone; one that can still counts for the joined unit
                excused = {m for m in stopped | snapped if not exits(printed[m], placed)}

                def others_get_in(excused):     # an excuse is the part's own: the parts joined to it still need a way in
                    rest = [m for m in members if m not in excused]
                    if not rest:                # a joined unit needs one member that really gets in
                        return len(members) == 1
                    return bool(exits(_joined(printed, rest), placed))

                found = exits(solid, placed)
                opened = [] if found else [_comes_out(solid, placed, DIRS[("-" if v.get("sign", 1) < 0 else "+") + v["axis"]])
                                           for v in motions.values()]
                if found:
                    result = dict(status="PASS", why=f"straight way in along {next(iter(found))}")
                elif any(opened):
                    result = dict(status="PASS", why="comes out along its declared motion")
                elif None in opened:
                    result = dict(why=REMOVAL_INCONCLUSIVE)
                elif (stopped or snapped) and others_get_in(excused):
                    result = dict(status="NOTE", why=" and ".join(
                        ["goes in past its own stop"] * bool(stopped) + ["goes in by flexing its snap"] * bool(snapped)) + ": not checked")
                else:
                    result = dict(why=f"no straight way in at step {n}: {_stopped_in(solid, placed)}")
                rows += [row(n, m, "way in", **result) for m in members]
                placed.update({m: printed[m] for m in members})
    except Exception as e:  # fail closed
        return [row(None, "assembly.json", "way in", why=f"{type(e).__name__}: {e}")]
    return rows


def _chain_row(name, limit, why=None):
    r = dict(name=name, pairs=[], play_mm=None, limit_mm=limit, status="FAIL")
    return dict(r, why=why) if why else r


def _chain(c, solids):
    """Worst-case play along the axis: each later part is slid both ways against the one before it only, at printed
    size, and the pair plays are summed."""
    c = c if isinstance(c, dict) else {}
    r = _chain_row(c.get("name"), c.get("limit_mm"))
    try:
        ids, axis, limit = c.get("parts"), c.get("axis"), c.get("limit_mm")
        _need(isinstance(c.get("name"), str), "a chain needs a name")
        _need(isinstance(ids, list) and len(ids) >= 2, "a chain needs at least 2 parts")
        unknown = [p for p in ids if not (isinstance(p, str) and p in solids)]
        _need(not unknown, f"unknown part {unknown}")
        _need(axis in ("x", "y", "z"), 'axis is "x", "y" or "z"')
        _need(type(limit) in (int, float) and 0 <= limit < math.inf, "limit_mm must be a number, 0 or more")
        error = fits.printer_error()
        printed = printed_size({p: solids[p] for p in ids}, error)
        total, loose = 0.0, []
        for x, y in zip(ids, ids[1:]):
            _need(x != y, f"{x} is next to itself")
            runs = [slop.first_contact(
                lambda t: (printed[y].translate([sign * t * v for v in DIRS["+" + axis]]) ^ printed[x]).volume() > TOL,
                CHAIN_SEARCH_MM, 14) for sign in (1, -1)]
            play = None if None in runs else sum(runs)
            r["pairs"].append(dict(a=x, b=y, play_mm=None if play is None else round(play, 3)))
            if play is None:
                loose.append(f"{x}~{y}")
            else:
                total += play
        _need(not loose, f"not captured within {CHAIN_SEARCH_MM} mm: {', '.join(loose)}")
        r["play_mm"] = round(total, 3)
        r["status"] = "PASS" if r["play_mm"] <= limit else "FAIL"
    except Exception as e:  # fail closed
        r["why"] = f"{type(e).__name__}: {e}"
    return r


def chains(folder):
    """One row per chain in assembly.json; none without the file (run() judges that)."""
    if not os.path.exists(os.path.join(folder, "assembly.json")):
        return []
    try:
        solids, _, a, _ = _read(folder)
        _need(isinstance(a.get("chains", []), list), "chains is a list")
        return [_chain(c, solids) for c in a.get("chains", [])]
    except Exception as e:  # fail closed
        return [_chain_row("assembly.json", None, f"{type(e).__name__}: {e}")]
