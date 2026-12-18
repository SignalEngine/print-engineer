"""Slide every moving part through its travel: any overlap must be a declared flex feature that is not over-bent.

assembly.json "flex" (optional) = [{"part": "x.stl" (the part that bends), "box": [[x0,y0,z0],[x1,y1,z1]] (assembly
frame), "length_mm", "thickness_mm", "width_mm", "material", "layers", "repeated"}]: strength.py's row without the load.
A motion entry may carry "sign": -1 (default 1) and "coupled": ["x.stl"] (its gear or pinion partners, never part of
the fixed body: that moving part is not swept against them, and each gets a NOTE row). "removable": true (hold.py: it
must leave in the opening direction and stop within 1 mm in the closing direction) is checked here to be true or false;
the sweep is unchanged. A body is a part plus everything
joined to it by "glued" pairs or passing snap or screw mates; the whole body of a moving part moves. Every other part and every
other STL in the folder is present, at CAD size. Positions: every slop.STEP_MM below travel, plus travel - END_MM; contact within
END_MM of travel is the end stop and is not judged. An overlap body counts as flex only when it lies wholly inside the
box of a part it involves. Its depth is its extent on the entry's optional "bend_axis" ("x", "y" or "z"); without it,
its smaller extent across the two axes that are not the motion axis.
Known limits: gear drives are not simulated; a flex box cannot follow a moving part, so flex on one is an error.
shortcut: a contact shorter than slop.STEP_MM can be stepped over, shrink the step if parts get that thin."""
import math
import os

from print_engineer import strength
from print_engineer import hold, slop

END_MM = 0.01
FLEX_KEYS = ("part", "box", "length_mm", "thickness_mm", "width_mm", "material", "layers", "repeated")


def _row(part, why="", status="FAIL", at_mm=None, depth_mm=None, strain_pct=None, limit_pct=None):
    return dict(part=part, status=status, at_mm=at_mm, depth_mm=depth_mm, strain_pct=strain_pct, limit_pct=limit_pct,
                why=why)


def _flex(entries, solids):
    hold._need(isinstance(entries, list), "flex is a list")
    for f in entries:
        hold._need(isinstance(f, dict) and set(f) - {"bend_axis"} == set(FLEX_KEYS),
                   f"a flex entry has exactly the keys {FLEX_KEYS}, plus optionally bend_axis")
        hold._need(f.get("bend_axis", "x") in ("x", "y", "z"), 'bend_axis is "x", "y" or "z"')
        hold.snap(dict(f, feature="flex", deflection_mm=1.0, force_n=None))     # the same value checks as a snap
        hold._need(isinstance(f["part"], str) and f["part"] in solids, f"flex part {f['part']!r} is not in the folder")
        box = f["box"]
        hold._need(isinstance(box, list) and len(box) == 2
                   and all(isinstance(p, list) and len(p) == 3 and all(type(c) in (int, float) and math.isfinite(c)
                                                                      for c in p) for p in box)
                   and all(lo < hi for lo, hi in zip(*box)), "flex box is [[x0,y0,z0],[x1,y1,z1]] with each low < high")
    return entries


def _sweep(group, movers, motion, solids, flex):
    axis, travel, sign = "xyz".index(motion["axis"]), motion["travel"], motion.get("sign", 1)
    end = max(travel - END_MM, 0.0)
    positions = {i * slop.STEP_MM for i in range(math.ceil(end / slop.STEP_MM))} | {end}
    coupled = motion.get("coupled", [])
    worst, jam = None, None     # worst = (strain / limit, at, depth, strain, limit)
    for t in sorted(positions):
        shift = [0.0, 0.0, 0.0]
        shift[axis] = sign * t
        for name in group:
            moved = solids[name].translate(shift)
            for other, solid in solids.items():
                if other in group or (name in movers and other in coupled):
                    continue
                overlap = moved ^ solid
                if overlap.volume() <= slop.OVERLAP_MM3:
                    continue
                for body in overlap.decompose():
                    if body.volume() <= slop.OVERLAP_MM3:
                        continue
                    bounds = body.bounding_box()
                    low, high = bounds[:3], bounds[3:]
                    inside = [f for f in flex if f["part"] in (name, other)
                              and all(a >= b for a, b in zip(low, f["box"][0]))
                              and all(a <= b for a, b in zip(high, f["box"][1]))]
                    if not inside:
                        jam = jam or (f"jams at {motion['axis']} = {round(sign * t, 3)} mm: {name} into {other}, "
                                      f"outside every flex box (overlap {[round(v, 2) for v in low]} to "
                                      f"{[round(v, 2) for v in high]})")
                        continue
                    for f in inside:
                        across = ["xyz".index(f["bend_axis"])] if "bend_axis" in f else [i for i in range(3) if i != axis]
                        depth = min(high[i] - low[i] for i in across)
                        strain = strength.cantilever_strain_pct(depth, f["thickness_mm"], f["length_mm"])
                        limit = strength.STRAIN_LIMIT[f["material"]][f["repeated"]] * (0.5 if f["layers"] == "across" else 1)
                        if worst is None or strain / limit > worst[0]:
                            worst = (strain / limit, t, depth, strain, limit)
    numbers = {}
    if worst:
        numbers = dict(at_mm=round(sign * worst[1], 3), depth_mm=round(worst[2], 3), strain_pct=round(worst[3], 3),
                       limit_pct=worst[4])
    why = [jam] if jam else []
    if worst and worst[0] > 1:
        why.append(f"flex feature over its strain limit at {motion['axis']} = {numbers['at_mm']} mm")
    return _row("+".join(sorted(group)), "; ".join(why), "FAIL" if why else "PASS", **numbers)


def bodies(solids, a, checks):
    """{part: its body}. The one body rule, shared with view.py; sets a["snaps"] from the passing snap and screw mates."""
    a["snaps"] = [[c["a"], c["b"]] for c in checks if c["kind"] in ("snap", "screw") and c["status"] == "PASS"]
    return {p: set(g) for g in hold._groups(list(solids), a) for p in g}


def run(folder, checks=()):
    """`checks` are the mate results (passing snaps join bodies, as in hold.py). One row per moving body, then its NOTE rows; none without assembly.json (hold.py judges that). Any bad input is a FAIL row."""
    if not os.path.exists(os.path.join(folder, "assembly.json")):
        return []
    try:
        solids, _, a, _ = hold._read(folder)
        for name in hold.models(folder, besides=list(solids)):
            solids[name] = slop.load(os.path.join(folder, name))
        flex = _flex(a.get("flex", []), solids)
        body = bodies(solids, a, checks)
        fixed = set().union(*(body[p] for p in a["fixed"]))
        moving = set().union(*(body[p] for p in a["motion"]))
        hold._need(not any(f["part"] in moving for f in flex), "flex on a moving part is not followed")
        rows, done = [], set()
        for part, motion in a["motion"].items():
            if part in done:
                continue
            hold._need(type(motion.get("sign", 1)) is int and motion.get("sign", 1) in (1, -1), f"{part}: sign is 1 or -1")
            hold._need(type(motion.get("removable", False)) is bool, f"{part}: removable is true or false")
            group = body[part]
            hold._need(not group & set(a["fixed"]), f"{part}: a moving part is glued or snapped to the fixed body")
            hold._need(all(a["motion"][p] == motion for p in group if p in a["motion"]),
                       f"two different motions in one body: {'+'.join(sorted(group))}")
            done |= group
            coupled = motion.get("coupled", [])
            hold._need(isinstance(coupled, list) and all(isinstance(c, str) and c in solids and c not in group
                                                         for c in coupled),
                       f"{part}: coupled is a list of other parts in the folder")
            hold._need(not set(coupled) & fixed, f"{part}: coupled cannot name a fixed part")
            movers = group & set(a["motion"])
            rows.append(_sweep(group, movers, motion, solids, flex))
            rows += [_row(rows[-1]["part"], f"not swept against {c} (coupled drive)", "NOTE") for c in coupled]
        return rows
    except Exception as e:  # fail closed
        return [_row("assembly.json", f"{type(e).__name__}: {e}")]
