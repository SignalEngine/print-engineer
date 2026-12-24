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
its smaller extent across the two axes that are not the motion axis. A turn moves in both of those, so an entry a hinge
bends must have one.
assembly.json "hinges" (hold.py) are turned after the slides, one row each: the hinged part and everything glued or
screwed to it, from closed to "limit" degrees, everything else closed. Step: the angle that moves the group's farthest point slop.STEP_MM;
the last END_MM of that point's arc is the end stop. A flex box on a turned part is in the closed position. Angles are
the opening angle from closed. Snaps on what turns are ignored, a lid clip must release: one to a part away from the hinge's
body gets a NOTE, and so does a press, print-in-place or pivot-hold mate. A screw on the hinge line between the hinged part and the part it is "on", or parts glued or screwed to them, is read as the pivot and gets
a NOTE; off the line it holds the hinge shut, which is an error. So is a joint between a sliding part and one that turns.
Known limits: gear drives are not simulated; a flex box cannot follow a sliding part, so flex on one is an error; one
hinge turns at a time, everything else closed; the hinge pin's friction is not judged.
shortcut: a contact shorter than slop.STEP_MM can be stepped over, shrink the step if parts get that thin."""
import math
import os

from print_engineer import strength
from print_engineer import hold, slop

END_MM = 0.01
BOX_MM = 1e-4       # rounding allowed at the faces of a flex box: turning an overlap back moves it by less
PIVOT_MM = 0.1      # how far a pivot screw may sit from the hinge line
HOLDS = {"press": "pressed onto", "print-in-place": "linked to", "pivot-hold": "linked to"}   # mates that may carry a part along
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


def _judge(group, skip, axis, positions, solids, flex):
    """`axis` is the slide's, None for a turn. Put `group` at each of `positions` [(value, move, unmove)] against every other solid, less the pairs `skip` names.
    move(solid) takes a part there; unmove(overlap) brings an overlap back to the drawn position, where the flex box of
    a part in `group` is. -> (worst, jam): worst = (strain / limit, value, depth, strain, limit); jam = (value, name,
    other, low, high), the first overlap outside every flex box."""
    worst, jam = None, None
    for value, move, unmove in positions:
        for name in group:
            moved = move(solids[name])
            for other, solid in solids.items():
                if other in group or skip(name, other):
                    continue
                overlap = moved ^ solid
                if overlap.volume() <= slop.OVERLAP_MM3:
                    continue
                for body in overlap.decompose():
                    if body.volume() <= slop.OVERLAP_MM3:
                        continue
                    bounds = body.bounding_box()
                    inside = []
                    for f in flex:
                        if f["part"] not in (name, other):
                            continue
                        box = unmove(body).bounding_box() if f["part"] in group else bounds
                        if (all(a >= b - BOX_MM for a, b in zip(box[:3], f["box"][0]))
                                and all(a <= b + BOX_MM for a, b in zip(box[3:], f["box"][1]))):
                            inside.append((f, box))
                    if not inside:
                        jam = jam or (value, name, other, [round(v, 2) for v in bounds[:3]],
                                      [round(v, 2) for v in bounds[3:]])
                        continue
                    for f, box in inside:
                        hold._need("bend_axis" in f or axis is not None, f"flex on {f['part']}: a hinge bends it, give "
                                   'its "bend_axis" ("x", "y" or "z": the way it bends)')
                        across = ["xyz".index(f["bend_axis"])] if "bend_axis" in f else [i for i in range(3) if i != axis]
                        depth = min(box[i + 3] - box[i] for i in across)
                        strain = strength.cantilever_strain_pct(depth, f["thickness_mm"], f["length_mm"])
                        limit = strength.STRAIN_LIMIT[f["material"]][f["repeated"]] * (0.5 if f["layers"] == "across" else 1)
                        if worst is None or strain / limit > worst[0]:
                            worst = (strain / limit, value, depth, strain, limit)
    return worst, jam


def _numbers(worst):
    return dict(depth_mm=round(worst[2], 3), strain_pct=round(worst[3], 3), limit_pct=worst[4]) if worst else {}


def _positions(step, end):
    return sorted({i * step for i in range(math.ceil(end / step))} | {end})


def _sweep(group, movers, motion, solids, flex):
    axis, travel, sign = "xyz".index(motion["axis"]), motion["travel"], motion.get("sign", 1)
    coupled = motion.get("coupled", [])

    def at(t):
        shift = [0.0, 0.0, 0.0]
        shift[axis] = sign * t
        return t, lambda s: s.translate(shift), lambda s: s     # flex on a sliding part is refused: nothing to unmove

    positions = [at(t) for t in _positions(slop.STEP_MM, max(travel - END_MM, 0.0))]
    worst, jam = _judge(group, lambda name, other: name in movers and other in coupled, axis, positions, solids, flex)
    numbers = _numbers(worst)
    if worst:
        numbers["at_mm"] = round(sign * worst[1], 3)
    why = []
    if jam:
        t, name, other, low, high = jam
        why.append(f"jams at {motion['axis']} = {round(sign * t, 3)} mm: {name} into {other}, "
                   f"outside every flex box (overlap {low} to {high})")
    if worst and worst[0] > 1:
        why.append(f"flex feature over its strain limit at {motion['axis']} = {numbers['at_mm']} mm")
    return _row("+".join(sorted(group)), "; ".join(why), "FAIL" if why else "PASS", **numbers)


def _turn(group, hinge, solids, flex):
    axis, sign, point = "xyz".index(hinge["axis"]), hinge.get("sign", 1), hinge["point"]
    across = [i for i in range(3) if i != axis]
    radius = max(math.hypot(*(v[i] - point[i] for i in across))
                 for name in group for v in solids[name].to_mesh().vert_properties[:, :3])

    def about(solid, degrees):
        turn = [0.0, 0.0, 0.0]
        turn[axis] = degrees
        return solid.translate([-c for c in point]).rotate(turn).translate(point)

    def at(angle):
        return angle, lambda s: about(s, sign * angle), lambda s: about(s, -sign * angle)

    step = math.degrees(slop.STEP_MM / radius)
    end = max(hinge["limit"] - math.degrees(END_MM / radius), 0.0)
    worst, jam = _judge(sorted(group), lambda name, other: False, None, [at(t) for t in _positions(step, end)], solids, flex)
    numbers, angle = _numbers(worst), round(worst[1], 3) if worst else None
    why = []
    if jam:
        t, name, other, low, high = jam
        why.append(f"jams at {round(float(t), 3)} deg: {name} into {other}, outside every flex box (overlap {low} to {high})")
    if worst and worst[0] > 1:
        why.append(f"flex feature over its strain limit at {angle} deg")
    return dict(_row("+".join(sorted(group)) + " (hinge)", "; ".join(why), "FAIL" if why else "PASS", **numbers),
                at_deg=angle, turned_deg=hinge["limit"])


def _on_line(check, hinge):
    """True when the screw of a mate result lies on the hinge line."""
    axis = "xyz".index(hinge["axis"])
    return check["axis"][-1] == hinge["axis"] and math.hypot(
        *(check["at"][i] - hinge["point"][i] for i in range(3) if i != axis)) <= PIVOT_MM


def bodies(solids, a, checks):
    """{part: its body}. The one body rule, shared with view.py and builds.py. Sets from the passing snap and screw mates:
    a["snaps"], less the hinge pivots and the snaps on what turns; a["rigid"], the glued and screwed pairs;
    a["hinge_notes"], [(hinged part, text)] for what was left out. Raises when a screw or snap locks a hinge."""
    hinges = a.setdefault("hinges", {})
    passing = [c for c in checks if c["status"] == "PASS"]
    # a bracket may be screwed on: the pivot is looked for through every screw that is on no hinge line
    firm = a["glued"] + [[c["a"], c["b"]] for c in passing
                         if c["kind"] == "screw" and not any(_on_line(c, h) for h in hinges.values())]
    stuck = {p: hold.glued_with(p, firm) for part, h in hinges.items() for p in (part, h["on"])}

    # a post or an ear may be clipped on: it counts for the side it is clipped to. A clip between two firm bodies is a latch
    known = set().union(*stuck.values())
    clips = [[c["a"], c["b"]] for c in passing if c["kind"] == "snap" and not {c["a"], c["b"]} <= known]

    def turns_on(c, part):
        """True when the screw is the pivot of `part`: on the hinge line, one end on each side."""
        if not _on_line(c, hinges[part]):
            return False
        on, ends = hinges[part]["on"], {c["a"], c["b"]}
        one, other = (hold.glued_with(p, firm + clips) for p in (part, on))
        if one & other:
            hold._need(not ends & one or ends <= stuck[part] | stuck[on],
                       f"{part}: the screw between {c['a']} and {c['b']} is on the hinge line, and a part there is clipped "
                       "to both sides of the hinge: glue it to the side it stays with")
            one, other = stuck[part], stuck[on]
        return any(x in one and y in other for x, y in ((c["a"], c["b"]), (c["b"], c["a"])))

    joins = [(c["kind"], [c["a"], c["b"]], {part for part in hinges if turns_on(c, part)} if c["kind"] == "screw" else set())
             for c in passing if c["kind"] in ("snap", "screw")]
    a["rigid"] = a["glued"] + [pair for kind, pair, pivot in joins if kind == "screw" and not pivot]
    turning = {part: hold.glued_with(part, a["rigid"]) for part in hinges}
    turns = set().union(*turning.values())
    a["snaps"] = [pair for kind, pair, pivot in joins if not pivot and (kind == "screw" or not turns & set(pair))]
    # a glue mate with no `glued` row turns nothing here, but the two still get glued
    pasted = [[c["a"], c["b"]] for c in passing if c["kind"] == "glue"]
    hold.hinge_bodies(a, a["rigid"] + pasted, a["rigid"] + pasted + a["snaps"], "joined")
    for x, y in pasted:
        for part, group in turning.items():
            hold._need(len(group & {x, y}) != 1, f"{part}: turns, but {x} and {y} have a glue mate and no `glued` row in "
                       "assembly.json: add the row, so both turn together")
    for _, pair, pivot in joins:        # the pivot of one hinge may still hold another one shut
        for part in set(hinges) - pivot if pivot else ():
            hold._need(hinges[part]["on"] not in hold.glued_with(part, a["rigid"] + [pair]),
                       f"{part}: hinged, but the screw between {pair[0]} and {pair[1]} joins it to {hinges[part]['on']}")
    a["hinge_notes"] = []
    held = joins + [(c["kind"], [c["a"], c["b"]], set()) for c in passing if c["kind"] in HOLDS]
    pressed = [[c["a"], c["b"]] for c in passing if c["kind"] == "press"]
    for part, h in hinges.items():
        sides = turning[part], hold.glued_with(h["on"], a["rigid"])
        through = [p for p in pressed if not all(side & set(p) for side in sides)]     # a rim pressed shut is a latch, not a pin
        if h["on"] in hold.glued_with(part, a["rigid"] + through):
            a["hinge_notes"].append((part, f"press fits join it to {h['on']}: it turns only with a bearing between them, not with a pin pressed into both"))
        base = hold.glued_with(h["on"], a["rigid"] + a["snaps"])
        for kind, pair, pivot in held:
            if part in pivot:
                a["hinge_notes"].append((part, f"{pair[0]} is screwed to {pair[1]} on the hinge line: that screw is read as the pivot, use no second one"))
            elif kind != "screw" and len(turning[part] & set(pair)) == 1 and not base & set(pair):
                x, y = pair if pair[0] in turning[part] else pair[::-1]
                a["hinge_notes"].append((part, f"{y} is {HOLDS.get(kind, 'clipped to')} {x} but not turned with it: glue them (`glued` and a passing `glue` mate) if it should turn"))
    return {p: set(g) for g in hold._groups(list(solids), a) for p in g}


def free_slides(a, checks):
    """Raise when a passing joint ties a sliding part to the fixed body or to a part that turns, pivots and lid clips
    included: hold.py joins on every one of them, so such a slide would borrow its end stop from the other part."""
    every = a["glued"] + [[c["a"], c["b"]] for c in checks if c["kind"] in ("snap", "screw", "glue") and c["status"] == "PASS"]
    for part in a["motion"]:
        tied = hold.glued_with(part, every)
        hold._need(not tied & set(a["fixed"]), f"{part}: a moving part is glued or snapped to the fixed body")
        turning = sorted(tied & set(a["hinges"]))
        hold._need(not turning, f"{part}: a moving part is glued or snapped to {', '.join(turning)}, which turns; "
                                "take that mate out")


def run(folder, checks=()):
    """`checks` are the mate results (passing snaps join bodies, as in hold.py). One row per moving body, then its NOTE rows, then the same per hinge; none without assembly.json (hold.py judges that). Any bad input is a FAIL row."""
    if not os.path.exists(os.path.join(folder, "assembly.json")):
        return []
    try:
        solids, _, a, _ = hold._read(folder)
        for name in hold.models(folder, besides=list(solids)):
            solids[name] = slop.load(os.path.join(folder, name))
        flex = _flex(a.get("flex", []), solids)
        body = bodies(solids, a, checks)
        free_slides(a, checks)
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
        for part, hinge in a["hinges"].items():
            rows.append(_turn(hold.glued_with(part, a["rigid"]), hinge, solids, flex))
            rows += [_row(rows[-1]["part"], text, "NOTE") for name, text in a["hinge_notes"] if name == part]
        return rows
    except Exception as e:  # fail closed
        return [_row("assembly.json", f"{type(e).__name__}: {e}")]
