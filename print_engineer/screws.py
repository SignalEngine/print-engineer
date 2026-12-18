"""Screw numbers: references/screw-rows.json, read once. A missing row raises KeyError with one line, as fits.row does.
Each row = {"kind", "size", "product", "material", "values", "extra", "source", "rank", "label"}. `values` by kind, in mm
unless the name ends in _n (newton):
  clearance             fine, medium, coarse: hole diameter (ISO 273)
  insert-hole           hole, length, od: keyed by insert product, never by screw size
  nut                   thickness (extra.trap_depth: pocket depth)
  nut-pocket-candidate  d: pocket across flats
  pilot-candidate       d: hole diameter
  pullout               force_n, hole: mean pull of extra.n tests in that hole (extra.method: insert, self-tap, nut)
A candidate is a size to print on a test strip, never a default.
check_mate() judges a "screw" row of mates.json: both holes at CAD size, then the pull-out load. The screw is fields, not a solid."""
import json
import math
import os

import manifold3d as mf
import numpy as np

from print_engineer import design, fits, slop

KINDS = ("clearance", "insert-hole", "nut", "nut-pocket-candidate", "pilot-candidate", "pullout")
LABELS = ("KNOW", "KNOW secondary", "INFER", "anecdote", "candidate: the strip decides")
BOSS_WALL_MM = 2.7      # Qidi M3 example (10 mm boss, 4.6 insert), F1; the only FDM number found; caller may raise it
HOLE_EXTRA_MM = 1       # insert hole depth past the insert (CNC Kitchen)
SAME_HOLE_MM = 0.05     # a pull-out row holds only for the hole that was pulled, within this
# shortcut: unsourced (no FDM safety-factor source, F2), replace with Step 1's consequence-class SF when both are merged
SAFETY_FACTOR = 4
# shortcut: the A1 0.20 mm default process; read the slicer process when Step 2 lands
LAYER_MM = 0.2
RING_MM = 1.0           # a part's thickness is read in a ring this wide round its hole, so a ready-made hole does not hide it
# this plan's tolerance, not a published one: half and one 0.1 mm strip step. A hole of size d passes from d - UNDER to d + OVER
UNDER_MM, OVER_MM = 0.05, 0.10
SLAB_MM = 0.1           # thickness is read in slabs this thick along the screw
MEET_MM = 0.2           # the head part must end, and the thread part start, this close to the joint plane
WALL_MIN = 0.8          # two 0.4 mm lines of wall round a hole
SECTORS, SECTOR_FILL, PROBE_MM = 12, 0.9, 0.1   # a hole is read in 30-degree sectors; each must be 90% material in each ring
TEARDROP_SKIP = (10, 11, 0, 1)  # a flat screw's teardrop point and flanks sit within 60 degrees of world up (+x): not read
BITE_MM = 0.02          # a self-tap hole plus the print error must stay this far under the screw size, or the thread has nothing to cut
HEAD_DK = {"M2": 3.8, "M2.5": 4.5, "M3": 5.5, "M4": 7.0, "M5": 8.5, "M6": 10.0, "M8": 13.0}  # ISO 4762 socket head dk max; a bigger head (button, pan) is the caller's limit
MAX_SCREW_MM = 300      # longest screw_length the check accepts
REACH_MM = 5            # _runs reads only this far past the screw's length, so an empty gap far away costs nothing
ENGAGE_D = 1.5          # a self-tapping screw wants 1.5 x its size in thread (the plan's rule of thumb, unsourced)
TAP_RANGE = (0.5, 0.95)  # of the nominal diameter; unsourced bounds that keep a screw from falling through or jamming
NUT_WIDER_MM = 0.5      # a nut pocket must be wider than the clearance hole by more than this
HOLE_NAMES = {"insert": "insert hole", "self-tap": "pilot hole", "nut": "nut pocket"}
NOT_PROVEN = "hole not proven: print the fastener strip"
PUBLISHED = "hole sizes are published, not measured on your printer: print examples/fastener-strip"
TEST_PIECE = "test piece required: pull coupon from examples/fastener-strip"

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "references", "screw-rows.json"), encoding="utf-8") as _f:
    ROWS = json.load(_f)


def _row(kind, what, **match):
    for r in ROWS:
        if r["kind"] == kind and all(r[k] == v for k, v in match.items()):
            return r
    raise KeyError(f"no {kind} row for {what}")


def clearance(size, tol="medium"):
    values = _row("clearance", size, size=size)["values"]
    if tol not in values:
        raise KeyError(f"no clearance {tol!r} for {size} (known: {', '.join(values)})")
    return values[tol]


def insert(product):
    """(hole diameter, hole depth, insert outer diameter, row)."""
    r = _row("insert-hole", product, product=product)
    v = r["values"]
    return v["hole"], v["length"] + HOLE_EXTRA_MM, v["od"], r


def insert_for(size, product):
    """insert(product), only when that product is sold for this screw size."""
    if not any(r["kind"] == "insert-hole" and r["size"] == size for r in ROWS):
        raise KeyError(f"no sourced insert hole for {size}")
    _row("insert-hole", f"{size} {product}", size=size, product=product)
    return insert(product)


def nut(size):
    """(thickness, pocket depth, row)."""
    r = _row("nut", size, size=size)
    return r["values"]["thickness"], r["extra"]["trap_depth"], r


def nut_thickness(size):
    """The nut's thickness from its row, or None for a size with no nut row (nothing to compare a pocket depth with)."""
    try:
        return nut(size)[0]
    except KeyError:
        return None


def pocket_depth(size, depth_mm=None, source=None):
    """Nut pocket depth: the caller's strip result, else the nut row (M3 only)."""
    if depth_mm is None:
        return nut(size)[1]
    if not source:
        raise ValueError(f"pocket_depth_mm needs pocket_depth_source; {NOT_PROVEN}")
    return depth_mm


def candidates(kind, size):
    """The sizes to print on a test strip, small to large."""
    found = sorted(r["values"]["d"] for r in ROWS if r["kind"] == kind and r["size"] == size and "d" in r["values"])
    if not found:
        raise KeyError(f"no {kind} row for {size}")
    return found


def pullout(method, size, material, hole_mm=None):
    """The pull-test row for this join, or None: no data. A row with a hole applies only to that hole."""
    for r in ROWS:
        if r["kind"] == "pullout" and (r["extra"]["method"], r["size"], r["material"]) == (method, size, material):
            hole = r["values"]["hole"]
            if hole is None or (hole_mm is not None and abs(hole - hole_mm) <= SAME_HOLE_MM + 1e-9):
                return r
    return None


def table_errors(rows):
    errors, seen = [], set()
    for r in rows:
        extra = r["extra"] or {}
        # candidates differ only in their size, pull-out rows in their method
        key = tuple(v for v in (r["kind"], r["size"], r["product"], r["material"], extra.get("method"), r["values"].get("d")) if v is not None)
        if key in seen:
            errors.append(f"duplicate row {key}")
        seen.add(key)
        if not r["source"].strip():
            errors.append(f"row {key} has no source")
        for word, known in (("kind", KINDS), ("rank", fits.RANKS), ("label", LABELS)):
            if r[word] not in known:
                errors.append(f"row {key} has unknown {word} {r[word]!r}")
    return errors


def frame(at, axis):
    """3x4 matrix, screw frame to part frame: origin `at`, z the way the screw travels, x world up when the screw lies flat."""
    if axis not in design.AXES:
        raise ValueError(f"axis must be one of {', '.join(design.AXES)}, got {axis!r}")
    i, sign = design.AXES[axis]
    z = np.eye(3)[i] * sign
    x = np.eye(3)[0 if i == 2 else 2]
    return np.column_stack([x, np.cross(z, x), z, np.asarray(at, float)])


def rod(d, lo, hi):
    """Cylinder of diameter d round the screw axis, from lo to hi along it."""
    if not hi > lo:
        raise ValueError(f"nothing to cut or probe between {lo:g} and {hi:g} mm along the screw")
    return mf.Manifold.cylinder(hi - lo, d / 2, d / 2, 64).translate((0, 0, lo))


def tap_range(size):
    """(least, most) self-tap pilot hole for a screw size: 0.5 x to 0.95 x the nominal diameter (the brain's ruling; 1.8 mm M3 passes)."""
    return round(TAP_RANGE[0] * float(size[1:]), 6), round(TAP_RANGE[1] * float(size[1:]), 6)


def hexprism(af, lo, hi):
    """Hex prism, af across the flats, a corner along x (as parts/nut_trap.py cuts the pocket), from lo to hi along the screw."""
    if not hi > lo:
        raise ValueError(f"nothing to cut or probe between {lo:g} and {hi:g} mm along the screw")
    r = af / 2 / math.cos(math.pi / 6)
    return mf.Manifold.cylinder(hi - lo, r, r, 6).translate((0, 0, lo))


def _runs(part, name, hole, length):
    """The part's material in the ring round its hole, as contiguous (lo, hi) runs along the screw, read in 0.1 mm slabs,
    only within `length` + 5 mm of the joint plane (the screw cannot reach further)."""
    box, reach = part.bounding_box(), length + REACH_MM
    lo, hi = max(box[2] - 1, -reach), min(box[5] + 1, reach)
    if not hi > lo:
        raise ValueError(f"{name} has no material round the screw axis: check `at` and `axis`")
    ring = part ^ (rod(hole + 2 * RING_MM, lo, hi) - rod(hole, lo - 1, hi + 1))
    if ring.volume() <= slop.OVERLAP_MM3:
        raise ValueError(f"{name} has no material round the screw axis: check `at` and `axis`")
    zlo, zhi = ring.bounding_box()[2], ring.bounding_box()[5]
    first, last = math.floor(zlo / SLAB_MM + 1e-9), math.ceil(zhi / SLAB_MM - 1e-9)
    full = [k for k in range(first, last) if ring.slice((k + 0.5) * SLAB_MM).area() * SLAB_MM > slop.OVERLAP_MM3]
    runs = []
    for k in full:
        if runs and runs[-1][1] == k:
            runs[-1][1] = k + 1
        else:
            runs.append([k, k + 1])
    return [(round(a * SLAB_MM, 6), round(b * SLAB_MM, 6)) for a, b in runs]


def _weak_sector(part, ring, skip):
    """The first sector (30 degrees round the screw axis, from +x towards +y) of `ring` that `part` fills under half, or None."""
    inside = part ^ ring
    box = ring.bounding_box()
    reach = 4 * (box[3] - box[0] + 1)
    for k in range(SECTORS):
        if k in skip:
            continue
        a0, a1 = 2 * math.pi * k / SECTORS, 2 * math.pi * (k + 1) / SECTORS
        wedge = mf.Manifold.extrude(mf.CrossSection([np.array([(0, 0), (reach * math.cos(a0), reach * math.sin(a0)),
                                                                (reach * math.cos(a1), reach * math.sin(a1))])]), box[5] - box[2] + 2).translate((0, 0, box[2] - 1))
        whole = (ring ^ wedge).volume()
        if (inside ^ wedge).volume() < SECTOR_FILL * whole:
            return k
    return None


def _hole_problem(part, name, what, d, lo, hi, hexagon=False, flat=False, notes=None):
    """Why the hole of size d between lo and hi is not what the mate says, or None. Too small: material inside it. Too big and
    thin wall: a ring round it must be half material in each of 12 sectors. A screw lying flat has a teardrop hole, so the
    four sectors within 60 degrees of world up (TEARDROP_SKIP) are not read."""
    shape = hexprism if hexagon else rod
    if (part ^ shape(d - UNDER_MM, lo, hi)).volume() > slop.OVERLAP_MM3:
        return f"{what} too small or missing in {name} (want {d:g} mm)"
    if hi - lo < PROBE_MM:
        if notes is not None:
            notes.append(f"{what} in {name} is under {PROBE_MM:g} mm long: its size and wall were not probed")
        return None
    skip = TEARDROP_SKIP if flat else ()
    inner, found = d + OVER_MM, []
    for width, text in ((PROBE_MM, f"{what} too big in {name} (want {d:g} mm)"),
                        (2 * WALL_MIN, f"{what} in {name} has a wall under {WALL_MIN:g} mm")):
        ring = shape(inner + width, lo, hi) - shape(inner, lo - 1, hi + 1)
        if _weak_sector(part, ring, skip) is not None:
            found.append(text)      # a missing wall fails both rings; say both
    return "; ".join(found) or None


def _resolve(m):
    """(error, fields) for a screw mate's own numbers: method, size, screw_length, hole or pocket. The error is the text check_mate
    gives; the guide skips a mate that has one. fields = (d, source, notes, through, depth, row)."""
    size, method = m.get("size"), m.get("method")
    if method not in HOLE_NAMES:
        return f"method must be one of {', '.join(HOLE_NAMES)}, got {method!r}", None
    if not isinstance(size, str) or not any(r["kind"] == "clearance" and r["size"] == size for r in ROWS):
        return f"size must be one with a clearance row, got {size!r}", None
    length = m.get("screw_length")
    if length is None:
        return f"screw_length missing for {method} screw {m.get('a')}~{m.get('b')}", None
    if isinstance(length, bool) or not isinstance(length, (int, float)) or not math.isfinite(length) or not 0 < length <= MAX_SCREW_MM:
        return f"screw_length must be a number over 0 and at most {MAX_SCREW_MM} mm, got {length!r}", None
    word = "pocket" if method == "nut" else "hole"
    d, source, notes, row, depth = m.get(f"{word}_mm"), m.get(f"{word}_source"), [], None, None
    if d is not None and (isinstance(d, bool) or not isinstance(d, (int, float)) or not math.isfinite(d) or d <= 0):
        return f"{word}_mm must be a number over 0, got {d!r}", None
    if method == "insert":
        try:
            published, depth, od, row = insert_for(size, m.get("product"))
        except KeyError as e:
            return str(e.args[0]), None
        if d is None:
            d, source = published, row["source"]
            notes.append(PUBLISHED)
        elif not published - 0.5 <= d <= od - OVER_MM - PROBE_MM:
            return f"insert hole {d:g} is outside {published - 0.5:g} to {od - OVER_MM - PROBE_MM:g} mm for {m['product']} (the insert's {od:g} mm outside, less the print error)", None
    if d is None or not source:
        return NOT_PROVEN, None
    through = clearance(size, m.get("clearance", "medium"))
    if method == "self-tap" and not tap_range(size)[0] <= d <= tap_range(size)[1]:
        return f"self-tap hole {d:g} mm is outside {tap_range(size)[0]:g} to {tap_range(size)[1]:g} mm for {size}", None
    if method == "self-tap" and d + OVER_MM + BITE_MM > float(size[1:]):
        return (f"self-tap hole {d:g} mm plus the {OVER_MM:g} mm print error leaves the {size} thread under {BITE_MM:g} mm to cut"), None
    if method == "nut":
        thickness = nut_thickness(size)
        try:
            depth = pocket_depth(size, m.get("pocket_depth_mm"), m.get("pocket_depth_source"))
        except ValueError as e:
            return str(e), None
        if thickness is not None and depth < thickness:
            return f"nut pocket depth {depth:g} mm is under the nut's {thickness:g} mm", None
        if d <= through + NUT_WIDER_MM:
            return f"nut pocket {d:g} mm must be more than {NUT_WIDER_MM:g} mm wider than the clearance hole {through:g} mm", None
    return None, (d, source, notes, through, depth, row)


def validate(m):
    """The error text check_mate gives for a screw mate's own fields, or None when they are fine."""
    try:
        return _resolve(m)[0]
    except (KeyError, ValueError, TypeError, OverflowError) as e:
        return str(e.args[0]) if e.args else type(e).__name__


def check_mate(a, b, m):
    """(ok, text, notes) for a screw row: a is the head part, b the thread part, both in the assembly pose. The join is read at
    the screw: the head part's run of material in the ring round the screw must end at the joint plane, the thread part's must
    start there, and the screw must be long enough to engage, and no longer than the thread part or a blind hole allows."""
    pair = f"{m['a']}~{m['b']}"
    error, fields = _resolve(m)
    if error:
        return False, error, []
    size, method, length = m["size"], m["method"], m["screw_length"]
    d, source, notes, through, depth, row = fields
    rot = frame(m["at"], m["axis"])
    back = np.column_stack([rot[:, :3].T, -rot[:, :3].T @ rot[:, 3]])
    a, b = a.transform(back), b.transform(back)
    flat = m["axis"] in ("+x", "-x", "+y", "-y")
    heads = [r for r in _runs(a, m["a"], through, length) if r[1] <= MEET_MM]
    threads = [r for r in _runs(b, m["b"], d / math.cos(math.pi / 6) if method == "nut" else d, length) if r[0] >= -MEET_MM]
    if not heads:
        raise ValueError(f"{m['a']} has no material round the screw axis: check `at` and `axis`")
    if not threads:
        raise ValueError(f"{m['b']} has no material round the screw axis: check `at` and `axis`")
    (hlo, hhi), (tlo, thi) = max(heads, key=lambda r: r[1]), min(threads, key=lambda r: r[0])
    if max(abs(hhi), abs(tlo)) > MEET_MM:
        return False, f"{m['a']} and {m['b']} do not meet at the screw (gap {max(abs(hhi), abs(tlo)):g} mm)", []
    engaged = length - (hhi - hlo)
    problems = [_hole_problem(a, m["a"], "clearance hole", through, hlo, hhi, flat=flat, notes=notes)]
    abox, bbox = a.bounding_box(), b.bounding_box()
    # the screw goes in from outside: nothing may close the head part below its clearance hole
    head = HEAD_DK[size]
    if hlo - 0.01 > abox[2] - 1 and (a ^ rod(head, abox[2] - 1, hlo - 0.01)).volume() > slop.OVERLAP_MM3:
        return False, f"no way in for the screw: {m['a']} has no {head:g} mm path for the {size} head below the clearance hole", []
    if method == "nut":
        if length < (hhi - hlo) + thi:
            return False, f"screw {length:g} mm ends {(hhi - hlo) + thi - length:g} mm short of the nut's far face", []
        # a known limit: the nut goes in along +z only, so a side-entry nut slot reads as closed
        if bbox[5] + 1 > thi + 0.01 and (b ^ hexprism(d - 0.001, thi + 0.01, bbox[5] + 1)).volume() > slop.OVERLAP_MM3:
            return False, f"no way in for the nut: {m['b']} is narrower than the {d:g} mm pocket above it", []
        problems += [_hole_problem(b, m["b"], "nut pocket", d, thi - depth, thi, True, flat, notes),
                     _hole_problem(b, m["b"], "clearance hole", through, tlo, thi - depth, flat=flat, notes=notes)]
    else:
        if method == "self-tap":
            want = ENGAGE_D * float(size[1:])
            if engaged < want:
                return False, f"thread engagement {engaged:g} mm, want at least {want:g} mm (1.5 x screw size)", []
            if engaged > thi - tlo + 0.01:
                return False, (f"screw comes out of {m['b']}: engagement {engaged:g} mm, {m['b']} is {thi - tlo:g} mm "
                               f"thick at the screw"), []
            reach = engaged
            notes.append(f"screw {pair} self-tap hole {d:g} from {source}: strip result, not a published value")
        else:
            long_enough = 0.5 * row["values"]["length"]
            if engaged < long_enough:
                return False, f"screw reaches {engaged:g} mm into the insert, want at least {long_enough:g} mm", []
            reach = depth
        problems.append(_hole_problem(b, m["b"], HOLE_NAMES[method], d, 0, reach, flat=flat, notes=notes))
        if method == "insert" and not any(problems):
            if engaged > thi - tlo + 0.01:
                problems.append(f"screw goes {engaged:g} mm into {m['b']}, which is {thi - tlo:g} mm thick at the screw: it comes out")
            # the screw's own path must be open: material inside its size before `engaged` is the hole's bottom
            elif (b ^ rod(float(size[1:]), 0, engaged)).volume() > slop.OVERLAP_MM3:
                problems.append(f"screw goes {engaged:g} mm into {m['b']} but its hole ends sooner")
    problems = [p for p in problems if p]
    if problems:
        return False, "; ".join(problems), []
    ok, pull, note = pull_verdict(m, d)
    return ok, f"{HOLE_NAMES[method]} {d:g} mm ({source}), clearance hole {through:g} mm" + pull, notes + note


def pull_verdict(m, hole_mm):
    """(ok, text, notes) for the load along the screw: only a pull test of this join gives a number."""
    load = m.get("load_n")
    if load is None:
        return True, "", [f"screw {m['a']}~{m['b']} pull-out not checked: no load given"]
    row = pullout(m["method"], m["size"], m["material"], hole_mm)
    if row is None or row["product"] != m.get("product"):
        return True, "", [TEST_PIECE]
    allowed = row["values"]["force_n"] / SAFETY_FACTOR
    ok = 0 <= load <= allowed
    return ok, (f"; pull-out load {load:g} N {'within' if ok else 'over'} {allowed:.1f} N "
                f"({row['label']}, n={row['extra']['n']}; SF {SAFETY_FACTOR} unsourced)"), []
