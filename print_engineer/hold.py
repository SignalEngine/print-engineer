"""Nothing may float: each non-fixed body is pushed 1 mm. At an intermediate assembly step only that step's "down" push
is judged; the final step and the covers-off pass are judged along +-x, +-y, +-z. Printed parts are pushed at their
printed size (shrunk by the printer error). On a declared motion axis only the fixed body (and parts glued to it) stops
the run. There is exactly one fixed body, at every step. A glued pair counts only with a passing "glue" mate, and only once both its parts are in. A pair with a passing "snap"
mate counts as glued without being listed (a snapped cover still comes off in covers_off). A bought part's keep-out
boxes may not be entered by any printed part; they hold nothing. chains() measures the stacked play of a part chain. free_travel steps to the first contact (slop.first_contact).

<folder>/assembly.json = {"steps": [{"add": ["a.stl"], "down": "-z"},
  {"add": [{"part": "bought:sg90", "pos": [x, y, z], "rot": [rx, ry, rz]}]}],       (the last step has no "down")
  "fixed": [ids], "covers": [ids], "glued": [[a, b]], "motion": {id: {"axis": "x|y|z", "travel": mm}},
  "chains": [{"name": "...", "parts": [ordered ids], "axis": "x|y|z", "limit_mm": mm}]}
A step may also carry "tools", "consumables" (lists of text) and "note" (text): only guide.py reads them.
STLs are relative to the folder and already in the assembled pose."""
import json
import math
import os

from print_engineer import strength
from print_engineer import bought, fits, slop

DIRS = {"+x": (1, 0, 0), "-x": (-1, 0, 0), "+y": (0, 1, 0), "-y": (0, -1, 0), "+z": (0, 0, 1), "-z": (0, 0, -1)}
TOL = slop.OVERLAP_MM3
PUSH_MM = 1.0
MAX_TRAVEL_MM = 300     # bed-size class; the search steps along the whole travel
CHAIN_SEARCH_MM = 20    # a pair still free this far is not captured
KEYS = ("steps", "fixed", "covers", "glued", "motion", "chains", "flex")    # flex: judged by sweep.py
MOTION_KEYS = ("axis", "travel", "sign", "coupled")    # sign, coupled: read by sweep.py
GUIDE_KEYS = ("tools", "consumables", "note")    # read by guide.py
SNAP_KEYS = ("feature", "length_mm", "thickness_mm", "width_mm", "material", "layers", "repeated", "deflection_mm",
             "force_n")    # strength.py's row, from its docstring


def row(step, part, direction, travel=None, held_by=(), status="FAIL", **why):
    return dict(step=step, part=part, direction=direction, travel=travel, held_by=list(held_by), status=status, **why)


def _hits(solid, others):
    return [name for name, other in others.items() if (solid ^ other).volume() > TOL]


def free_travel(solid, others, v, dmax, iters=9):
    """Largest slide (mm, capped at dmax) along v before the first overlap."""
    t = slop.first_contact(lambda d: bool(_hits(solid.translate([c * d for c in v]), others)), dmax, iters)
    return dmax if t is None else round(t, 3)


def _need(ok, message):
    if not ok:
        raise ValueError(message)


def snap(mate):
    """(ok, text) of strength.check on a snap mate. Validated here: check() trusts its row."""
    missing = [k for k in SNAP_KEYS if k not in mate]
    _need(not missing, f"snap mate is missing {', '.join(missing)}")
    _need(mate["material"] in strength.STRAIN_LIMIT, f"no strength numbers for material {mate['material']!r}")
    _need(mate["layers"] in ("along", "across"), 'layers is "along" or "across"')
    _need(type(mate["repeated"]) is bool, "repeated is true or false")
    loads = [mate[k] for k in ("deflection_mm", "force_n") if mate[k] is not None]
    _need(len(loads) == 1, "a snap needs exactly one of deflection_mm or force_n")
    _need(all(type(v) in (int, float) and 0 < v < math.inf
              for v in (mate["length_mm"], mate["thickness_mm"], mate["width_mm"], *loads)),
          "lengths and loads must be numbers over 0")
    return strength.check(mate)


def _read(folder):
    """-> (solids {id: Manifold}, steps [[id]], assembly dict, keep-outs [(name, Manifold)]).
    Raises on anything it cannot trust."""
    with open(os.path.join(folder, "assembly.json"), encoding="utf-8") as f:
        a = json.load(f)
    _need(isinstance(a, dict) and not set(a) - set(KEYS), f"assembly.json must be an object with keys from {KEYS}")
    _need(isinstance(a.get("steps"), list) and a["steps"], "no steps")
    registry = bought.load()
    solids, steps, keepouts = {}, [], []
    for number, step in enumerate(a["steps"], 1):
        _need(isinstance(step, dict) and isinstance(step.get("add"), list) and step["add"], 'a step is {"add": [...]}')
        for key in ("tools", "consumables"):
            _need(isinstance(step.get(key, []), list) and all(isinstance(v, str) for v in step.get(key, [])),
                  f"step {number}: {key} is a list of text")
        _need(isinstance(step.get("note", ""), str), f"step {number}: note is text")
        judged = set(step) - set(GUIDE_KEYS)
        if number < len(a["steps"]):
            _need(judged == {"add", "down"} and step["down"] in DIRS,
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
                solids[part] = slop.load(os.path.join(folder, part))
            ids.append(part)
        steps.append((ids, step.get("down")))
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
    return solids, steps, a, keepouts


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
        solid = solids[members[0]]
        for p in members[1:]:
            solid += solids[p]
        motions = [a["motion"][p] for p in members if p in a["motion"]]
        _need(all(m == motions[0] for m in motions), f"two different motions in one glued body: {'+'.join(members)}")
        motion = motions[0] if len(motions) == 1 else None
        out["+".join(members)] = (solid, any(p in a["fixed"] for p in members), motion)
    return out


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
        for d, v in DIRS.items():
            moves = motion and d[1] == motion["axis"]
            held = _hits(solid.translate([c * PUSH_MM for c in v]), stops if moves else others)
            if not moves:
                edges[name].update(held)
            if down and d != down:
                continue
            if moves:
                run = free_travel(solid, stops, v, motion["travel"] + 2)
                rows.append(row(step, name, d, run, held, "PASS" if run <= motion["travel"] + 1 else "FAIL"))
            else:
                rows.append(row(step, name, d, None, held, "PASS" if held else "FAIL"))
    # a cluster that only holds itself floats: every body must reach a fixed one through its holders
    grounded = {n for n, b in bodies.items() if b[1]}
    while True:
        more = {n for n, held in edges.items() if n not in grounded and held & grounded}
        if not more:
            break
        grounded |= more
    rows += [row(step, n, "chain", None, sorted(held)) for n, held in edges.items() if n not in grounded]
    return rows


def run(folder, checks=()):
    """Hold rows for the folder's assembly.json; `checks` are the mate results. Any bad input is one FAIL row, never a skip."""
    try:
        solids, steps, a, keepouts = _read(folder)
        a["snaps"] = [[c["a"], c["b"]] for c in checks if c["kind"] == "snap" and c["status"] == "PASS"]
        rows, present = [], set()
        for name, space in keepouts:
            rows += [row(None, p, "keep-out", why=f"keep-out {name} blocked by {p}") for p, s in solids.items()
                     if not p.startswith("bought:") and (space ^ s).volume() > TOL]
        ids = list(solids)
        for i, x in enumerate(ids):
            for y in ids[i + 1:]:
                overlap = (solids[x] ^ solids[y]).volume()
                _need(overlap <= TOL, f"parts overlap as modelled: {x} and {y} share {overlap:.4f} mm3")
        glue = [{c["a"], c["b"]} for c in checks if c["kind"] == "glue" and c["status"] == "PASS"]
        for x, y in a["glued"]:
            _need({x, y} in glue, f"no passing glue mate in mates.json for {x} and {y}")
        anchors = ["+".join(g) for g in _groups(list(solids), a) if any(p in a["fixed"] for p in g)]
        _need(len(anchors) == 1, f"there must be one fixed body, found {len(anchors)}: {', '.join(anchors)}".rstrip(": "))
        error = fits.printer_error()
        printed = {p: s if p.startswith("bought:") else slop.shrink(s, error) for p, s in solids.items()}
        for n, (added, down) in enumerate(steps, 1):
            present |= set(added)
            rows += _push(n, _bodies(printed, a, present), down)
        rows += _push("covers_off", _bodies(printed, a, present - set(a["covers"])))
    except Exception as e:  # fail closed
        return [row(None, "assembly.json", None, why=f"{type(e).__name__}: {e}")]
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
        printed = {p: solids[p] if p.startswith("bought:") else slop.shrink(solids[p], error) for p in ids}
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
