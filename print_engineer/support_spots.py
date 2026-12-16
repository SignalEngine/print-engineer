"""Where the slicer put supports that carry a part: the top of a support with model right above it.
Read from OrcaSlicer's own G-code, so it is the slicer's decision, not a guess. Used by slice_gate (prints the lines) and
printable (turns them into the design frame, prints the SUPPORT lines). Nothing here changes a verdict.
A spot is a list of 1 mm x/y cells. A cell is a top when no support follows in the same cell within WINDOW_MM above and a
model move lies in it within WINDOW_MM above. Frame of `spots`: the sliced STL (the plate turn and shift are undone)."""
import bisect
import json
import math
import re
import zipfile

import numpy as np

WINDOW_MM = 1.0           # on a Prusa MK4S profile the first model move is 0.78 mm above the support
STEP_MM = 0.25            # shortcut: a move is sampled every 0.25 mm, so a chord shorter than that at a cell corner is missed
JOIN_XY, JOIN_Z = 2, 1.5  # cells at most 2 apart in x and y, tops at most 1.5 mm apart in z are one spot
MIN_CELLS = 2
BED_MM = 0.5              # a top this low is the first layers, not an overhang
SHOW = 3
LINE = "support spot: "
ADVICE = ("SUPPORT: change only these places: put solid material under the overhang, slope it at 45 degrees from solid "
          "material, open a closed roof to the top as printed, or change the print direction.")
NOT_SUPPORT = ("custom", "skirt", "brim", "")


def _arc(x, y, nx, ny, c, clockwise):
    """Points along a G2 (clockwise) or G3 arc from (x, y) to (nx, ny) about (x + I, y + J), every STEP_MM or less."""
    cx, cy = x + float(c.get("I", 0)), y + float(c.get("J", 0))
    a0, a1 = math.atan2(y - cy, x - cx), math.atan2(ny - cy, nx - cx)
    sweep = (a0 - a1) % (2 * math.pi) if clockwise else (a1 - a0) % (2 * math.pi)
    sweep = sweep or 2 * math.pi        # same start and end: a full circle
    radius = math.hypot(x - cx, y - cy)
    n = max(1, math.ceil(radius * sweep / STEP_MM))
    turn = -sweep if clockwise else sweep
    return [(cx + radius * math.cos(a0 + turn * i / n), cy + radius * math.sin(a0 + turn * i / n)) for i in range(n + 1)]


def _centre(x, y, nx, ny, c, clockwise):
    """I/J for an arc: as written, or worked out from an R-form arc (R > 0 is the short way round)."""
    if "R" not in c or "I" in c or "J" in c:
        return c
    r = float(c["R"])
    dx, dy = nx - x, ny - y
    d = math.hypot(dx, dy)
    if d == 0 or d > 2 * abs(r) + 1e-6:
        raise ValueError(f"G-code arc R{r} cannot join two points {d:.3f} mm apart")
    h = math.sqrt(max(r * r - d * d / 4, 0))
    side = (-1 if clockwise else 1) * (1 if r > 0 else -1)      # centre left of the chord for a short CCW arc
    return {"I": (dx / 2 - side * h * dy / d), "J": (dy / 2 + side * h * dx / d)}


def _extrusions(gcode):
    """(x0, y0, x1, y1, z, is_support) for each straight piece of an extruding move; arcs come as short chords."""
    x = y = z = e = 0.0
    shift_x = shift_y = 0.0     # G92 X/Y renames where the head is; it does not move it
    feature, relative, xy_relative = "", True, False
    for line in gcode.splitlines():
        if line.startswith(";"):
            m = re.match(r"^;\s*(?:FEATURE|TYPE):\s*(.*)", line)
            if m:
                feature = m[1].strip().lower()
                continue
            m = re.match(r"^;\s*(?:Z_HEIGHT|Z):\s*(-?[\d.]+)", line)
            if m:
                z = float(m[1])
            continue
        line = line.split(";", 1)[0]        # a comment after a move is not part of it
        if line.startswith("G90"):
            xy_relative = False
        elif line.startswith("G91"):
            xy_relative = relative = True       # Marlin: G91 makes E relative too
        if line.startswith("M82"):
            relative = False
        elif line.startswith("M83"):
            relative = True
        elif line.startswith("G92"):
            c = dict(re.findall(r"\b([XYE])(-?[\d.]+)", line))
            e = float(c.get("E", e))
            shift_x = x - float(c["X"]) if "X" in c else shift_x
            shift_y = y - float(c["Y"]) if "Y" in c else shift_y
        elif line[:3] in ("G0 ", "G1 ", "G2 ", "G3 "):
            c = dict(re.findall(r"\b([XYEIJR])(-?[\d.]+)", line))
            if xy_relative:
                nx, ny = x + float(c.get("X", 0)), y + float(c.get("Y", 0))
            else:
                nx = float(c["X"]) + shift_x if "X" in c else x
                ny = float(c["Y"]) + shift_y if "Y" in c else y
            put = float(c["E"]) if "E" in c else 0.0
            pushed = "E" in c and (put > 0 if relative else put > e)
            e = put if not relative and "E" in c else e
            arc = line[:2] in ("G2", "G3")
            if pushed and ("X" in c or "Y" in c or arc) and feature not in NOT_SUPPORT:
                points = _arc(x, y, nx, ny, _centre(x, y, nx, ny, c, line[:2] == "G2"), line[:2] == "G2") if arc else [(x, y), (nx, ny)]
                for (ax, ay), (bx, by) in zip(points, points[1:]):
                    yield ax, ay, bx, by, z, feature.startswith("support")
            x, y = nx, ny


def _cells(gcode):
    """({cell: sorted support layer heights}, {cell: sorted model layer heights}); a cell is (floor x, floor y)."""
    support, model = {}, {}
    for x0, y0, x1, y1, z, is_support in _extrusions(gcode):
        n = max(1, math.ceil(math.hypot(x1 - x0, y1 - y0) / STEP_MM))
        target = support if is_support else model
        for i in range(n + 1):
            cell = (math.floor(x0 + (x1 - x0) * i / n), math.floor(y0 + (y1 - y0) * i / n))
            target.setdefault(cell, set()).add(round(z, 3))
    return ({c: sorted(v) for c, v in support.items()}, {c: sorted(v) for c, v in model.items()})


def _tops(support, model):
    """[(i, j, z)] for every support top that has model right above it."""
    tops = []
    for cell, zs in support.items():
        above = model.get(cell)
        if not above:
            continue
        for k, z in enumerate(zs):
            if z <= BED_MM or (k + 1 < len(zs) and zs[k + 1] <= z + WINDOW_MM + 1e-6):
                continue
            at = bisect.bisect_right(above, z + 1e-6)
            if at < len(above) and above[at] <= z + WINDOW_MM + 1e-6:
                tops.append((cell[0], cell[1], z))
    return tops


def _groups(tops):
    by_cell = {}
    for i, j, z in tops:
        by_cell.setdefault((i, j), []).append(z)
    left, groups = set(tops), []
    while left:
        stack, group = [left.pop()], []
        while stack:
            i, j, z = stack.pop()
            group.append((i, j, z))
            for di in range(-JOIN_XY, JOIN_XY + 1):
                for dj in range(-JOIN_XY, JOIN_XY + 1):
                    for z2 in by_cell.get((i + di, j + dj), ()):
                        if abs(z2 - z) <= JOIN_Z and (i + di, j + dj, z2) in left:
                            left.discard((i + di, j + dj, z2))
                            stack.append((i + di, j + dj, z2))
        groups.append(group)
    return groups


def spots(gcode, item_transform):
    """Largest first (most cells, then lowest z): [{"cells": n, "low": [x, y, z], "high": [x, y, z]}] in the frame of
    the sliced STL. `item_transform` is the 12 numbers of the 3MF build item: 3 rotation rows, then the shift."""
    v = np.array([float(q) for q in item_transform]).reshape(4, 3)
    if not np.isfinite(v).all() or abs(np.linalg.det(v[:3])) < 1e-9:
        raise ValueError("build item transform is not a finite turn")
    plate, shift = v[:3].T, v[3]
    found = []
    for group in _groups(_tops(*_cells(gcode))):
        cells = {(i, j) for i, j, _ in group}
        if len(cells) < MIN_CELLS:
            continue
        zs = [z for _, _, z in group]
        xs, ys = [i for i, _ in cells], [j for _, j in cells]
        corners = np.array([[x, y, z] for x in (min(xs), max(xs) + 1) for y in (min(ys), max(ys) + 1)
                            for z in (min(zs), max(zs))], float)
        back = np.linalg.solve(plate, (corners - shift).T).T
        found.append({"cells": len(cells), "low": [round(float(c), 3) for c in back.min(0)],
                      "high": [round(float(c), 3) for c in back.max(0)]})
    return sorted(found, key=lambda s: (-s["cells"], s["low"][2]))


def item_transform(archive):
    """The 12 numbers of the one build item in a sliced .3mf. Raises unless there is exactly one."""
    with zipfile.ZipFile(archive) as z:
        items = re.findall(r"<item\b[^>]*>", z.read("3D/3dmodel.model").decode("utf-8", "replace"))
    if len(items) != 1:
        raise ValueError(f"{len(items)} build items in sliced.3mf, expected one")
    found = re.search(r'\btransform="([^"]+)"', items[0])
    numbers = [float(q) for q in found[1].split()] if found else []
    if len(numbers) != 12:
        raise ValueError("the build item has no 12-number transform")
    return numbers


def slice_lines(gcode_path, archive):
    """The `support spot:` lines for a finished slice, or one WARN line. Never raises."""
    try:
        with open(gcode_path, encoding="utf-8", errors="ignore") as f:
            found = spots(f.read(), item_transform(archive))
        return [LINE + json.dumps(s) for s in found]
    except Exception as e:
        return [f"WARN: support spots unknown: {type(e).__name__}: {e}"]


def parse(output):
    """The spots in the text a slice_gate run printed."""
    found = []
    for line in output.splitlines():
        if line.startswith(LINE):
            try:
                spot = json.loads(line[len(LINE):])
            except ValueError:
                continue
            if _valid(spot):
                found.append(spot)
    return found


def _valid(spot):
    """A spot as `spots` makes it: a positive whole cell count and two corners of 3 finite numbers, low <= high."""
    try:
        corners = [spot["low"], spot["high"]]
        ok = (type(spot["cells"]) is int and spot["cells"] > 0
              and all(isinstance(c, list) and len(c) == 3 for c in corners))
        return ok and all(type(q) in (int, float) and math.isfinite(q) for c in corners for q in c) and all(
            a <= b for a, b in zip(*corners))
    except (TypeError, KeyError):
        return False


def to_design(found, rotation, shift):
    """The spots in the frame of the part as drawn. `rotation` (4x4) and `shift` are what printable._oriented did."""
    back = np.linalg.inv(np.asarray(rotation, float)[:3, :3])
    out = []
    for s in found:
        lo, hi = np.array(s["low"], float), np.array(s["high"], float)
        corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
        design = (corners - np.array(shift, float)) @ back.T
        out.append({"cells": s["cells"], "low": [round(float(c), 1) for c in design.min(0)],
                    "high": [round(float(c), 1) for c in design.max(0)], "height_mm": round(float(hi[2]), 1)})
    return out


def _span(a, b):
    return f"{math.floor(a)}..{math.ceil(b)}"


def lines(name, row):
    """The SUPPORT lines printed under a failed part's line. Empty when the row does not need supports."""
    found = row.get("support_spots")
    if not found:
        if row.get("support_blocks_bridges_free"):
            return [f"SUPPORT {name}: place not found; look at the slice"]
        return []
    out = [f"SUPPORT {name}: x {_span(s['low'][0], s['high'][0])}, y {_span(s['low'][1], s['high'][1])}, "
           f"z {_span(s['low'][2], s['high'][2])} (design frame), {math.ceil(s['height_mm'])} mm above the bed"
           for s in found[:SHOW]]
    if len(found) > SHOW:
        out.append(f"SUPPORT {name}: and {len(found) - SHOW} more in printable.json")
    return out + [ADVICE]
