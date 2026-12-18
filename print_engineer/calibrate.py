"""Calibration plate and the rows it writes. `print-engineer calibrate plate DIR [--material NAME]` makes four
folders (frame, slider, peg, pivots) and one plate.stl; you print the plate, answer one word per gap in DIR/results.json, and
`print-engineer calibrate record DIR/results.json` writes your fit rows into the user fit file (fits.py).
Every test hole is its gauge's 2D profile grown by g per side, so a hole's label IS its gap. Gaps come from integers.
The plate never reads a check result: rows come from your answers and from slop's measurement of the plate's own meshes."""
import datetime
import hashlib
import json
import math
import os
import re
import shutil
import tempfile

import manifold3d as mf
import trimesh

from print_engineer import fits, jobs, slop
from print_engineer.design import Assembly
from print_engineer.parts import mesh as to_mesh, pivot

VERSION = 1
BED_MM = 236                                       # A1 bed 256 minus 10 each side
FILAMENT_MM = 1.75
FACET_LOSS_MM = 0.005                              # F29: how far a circle's flats may sit inside the true circle
ROUND_GAPS = [i / 100 for i in range(0, 45, 5)]    # 0.00 .. 0.40
LONG_GAPS = [i / 100 for i in range(10, 45, 5)]    # 0.10 .. 0.40: dovetail slots and pivot pairs
LADDER_MM = (1, 2, 3, 5, 10, 20)
SECTIONS = {"round_z": ROUND_GAPS, "round_xy": ROUND_GAPS, "square_z": ROUND_GAPS, "dovetail": LONG_GAPS, "pivots": LONG_GAPS}
WORDS = {"round_z": ("no-entry", "press", "turns", "loose"), "round_xy": ("no-entry", "press", "turns", "loose"),
         "square_z": ("no-entry", "press", "slides", "loose"), "dovetail": ("no-entry", "slides", "loose"),
         "pivots": ("seized", "holds", "floppy")}
# kind -> (sections that must agree, good word, too-tight words, too-loose words)   [plan settlement 19]
KINDS = {"rotate": (("round_z", "round_xy"), "turns", ("no-entry", "press"), ("loose",)),
         "press": (("round_z", "round_xy"), "press", ("no-entry",), ("turns", "loose")),
         "slide": (("square_z",), "slides", ("no-entry", "press"), ("loose",)),
         "dovetail": (("dovetail",), "slides", ("no-entry",), ("loose",)),
         "pivot-hold": (("pivots",), "holds", ("seized",), ("floppy",))}
ORIENTATION = {"rotate": "vertical and horizontal pin", "press": "vertical and horizontal pin",
               "slide": "square pin, vertical only", "dovetail": "dovetail", "pivot-hold": "strip v2 pivot"}
DOVETAIL = {"mouth": 10.0, "depth": 5.0, "angle_deg": 30.0, "length": 15.0}      # parts/dovetail.py defaults, 15 long
RING_H, PAD_H, WALL_H, SQUARE_MM = 5.0, 5.0, 10.0, 5.0
# the pin each kind's coupon puts in its hole, mm: the size its hole error is read at (from the plate definition above)
PIN_MM = {"rotate": FILAMENT_MM, "press": FILAMENT_MM, "slide": SQUARE_MM, "dovetail": DOVETAIL["mouth"], "pivot-hold": 2 * pivot.CONE_R}
CHAMFER_MM = 2.0
FILES = ("frame/frame.stl", "slider/slider.stl", "peg/peg.stl", "plate.stl")
HOLE_SPREAD_MM = 1.0


class CalibrateError(Exception):
    """One line for the user; the command exits 2 and writes nothing."""


# ---------------------------------------------------------------- geometry
def _name(g):
    return f"{round(g * 100):02d}"


def _key(g):
    return f"{g:.2f}"


def segments(diameter):
    """F29: the fewest circle segments whose flats sit at most FACET_LOSS_MM inside the circle."""
    n = 6
    while diameter * (1 - math.cos(math.pi / n)) / 2 > FACET_LOSS_MM:
        n += 1
    return n


def _box(x0, x1, y0, y1, z0, z1):
    return mf.Manifold.cube((x1 - x0, y1 - y0, z1 - z0)).translate((x0, y0, z0))


def _zcyl(x, y, diameter, z0=-1.0, z1=PAD_H + 1.0, n=None):
    return mf.Manifold.cylinder(z1 - z0, diameter / 2, diameter / 2, n or segments(diameter)).translate((x, y, z0))


def _ycyl(x, z, diameter, y0, y1, n=None):
    return mf.Manifold.cylinder(y1 - y0, diameter / 2, diameter / 2, n or segments(diameter)).rotate((-90, 0, 0)).translate((x, y0, z))


def _xcyl(y, z, diameter, x0, x1, n=None):
    return mf.Manifold.cylinder(x1 - x0, diameter / 2, diameter / 2, n or segments(diameter)).rotate((0, 90, 0)).translate((x0, y, z))


def _ccw(points):
    area = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1]))
    return list(points) if area > 0 else list(reversed(points))


def _grown(points, g, extrude):
    cs = mf.CrossSection([_ccw(points)])
    if g:
        cs = cs.offset(g, mf.JoinType.Miter, 10.0)
    return cs.extrude(extrude)


def _dovetail_points(top, top_over=0.0):
    """The tongue profile in x-z, widest at its free end (z = top - depth), `mouth` wide at z = top (+ top_over beyond)."""
    slope = math.tan(math.radians(DOVETAIL["angle_deg"]))
    half = lambda z: DOVETAIL["mouth"] / 2 + (top - z) * slope
    z0, z1 = top - DOVETAIL["depth"], top + top_over
    return [(-half(z0), z0), (half(z0), z0), (half(z1), z1), (-half(z1), z1)]


def _along_y(cs, length, y_mid):
    """A CrossSection drawn in x-z (as x-y), stood up and run `length` along y centred on y_mid."""
    return cs.extrude(length).rotate((90, 0, 0)).translate((0, y_mid + length / 2, 0))


def _slot(x, y_mid, g, length):
    """Dovetail slot cutter in the pad: the tongue profile grown by g, open at the pad top, through along y."""
    cs = mf.CrossSection([_ccw(_dovetail_points(WALL_H, 1.0))])
    if g:
        cs = cs.offset(g, mf.JoinType.Miter, 10.0)
    return _along_y(cs, length, y_mid).translate((x, 0, 0))


def _tongue(length, y_mid, z_top):
    cs = mf.CrossSection([_ccw(_dovetail_points(z_top))])
    return _along_y(cs, length, y_mid)


def _chamfer(solid, x, y, dx, dy, z1):
    """Cut a CHAMFER_MM 45 degree vertical corner at (x, y); (dx, dy) point into the pad."""
    c = CHAMFER_MM
    tri = mf.CrossSection([_ccw([(0, 0), (c * dx, 0), (0, c * dy)])]).extrude(z1 + 2).translate((x, y, -1))
    return solid - tri


class Coupon:
    """One test hole: its section, label gap, the cutter that made it, and the gauge posed in it (both in frame coordinates)."""
    def __init__(self, section, gap, center, gauge, block):
        self.section, self.gap, self.center, self.gauge, self.block = section, gap, center, gauge, block

    @property
    def id(self):
        return f"{self.section}/{_key(self.gap)}"


def _gauge_round_z(x, y):
    return mf.Manifold.cylinder(PAD_H + 4, FILAMENT_MM / 2, FILAMENT_MM / 2, 128).translate((x, y, -2))


def _gauge_round_xy(x, z, y):
    return mf.Manifold.cylinder(WALL_H + 4, FILAMENT_MM / 2, FILAMENT_MM / 2, 128).rotate((0, 90, 0)).translate((x - 2, y, z))


def build_frame():
    """(frame manifold, [Coupon], ladder [(nominal, x, y)]). One body."""
    frame = _box(0, 100, 0, 100, 0, RING_H) - _box(10, 90, 10, 90, -1, RING_H + 1)
    coupons, ladder = [], []
    # round-Z strip above the ring
    pad = _box(0, 100, 99, 109, 0, PAD_H)
    for i, g in enumerate(ROUND_GAPS):
        x, y = 10 + 10 * i, 104
        pad -= _zcyl(x, y, FILAMENT_MM + 2 * g, n=segments(FILAMENT_MM + 2 * g))
        coupons.append(Coupon("round_z", g, (x, y), _gauge_round_z(x, y), (x - 4.9, x + 4.9, y - 4.9, y + 4.9, 0, PAD_H)))
    frame += _chamfer(pad, 0, 109, 1, -1, PAD_H)
    # hole ladder above that
    pad = _box(30, 100, 108, 134, 0, PAD_H)
    x = 30 + 4.0
    for d in LADDER_MM:
        cx = x + d / 2
        pad -= _zcyl(cx, 121, d)
        ladder.append((d, cx, 121))
        x += d + 4.0
    frame += _chamfer(pad, 30, 134, 1, -1, PAD_H)
    # square-Z strip on the left face (holes along y)
    pad = _box(-10, 1, 0, 100, 0, PAD_H)
    for i, g in enumerate(ROUND_GAPS):
        x, y = -4.5, 10 + 10 * i
        pad -= _grown([(-SQUARE_MM / 2 + x, -SQUARE_MM / 2 + y), (SQUARE_MM / 2 + x, -SQUARE_MM / 2 + y),
                       (SQUARE_MM / 2 + x, SQUARE_MM / 2 + y), (-SQUARE_MM / 2 + x, SQUARE_MM / 2 + y)], g, PAD_H + 2).translate((0, 0, -1))
        gauge = _box(x - SQUARE_MM / 2, x + SQUARE_MM / 2, y - SQUARE_MM / 2, y + SQUARE_MM / 2, -2, PAD_H + 2)
        coupons.append(Coupon("square_z", g, (x, y), gauge, (-10, 1, y - 4.9, y + 4.9, 0, PAD_H)))
    frame += _chamfer(pad, -10, 0, 1, 1, PAD_H)
    # round-XY wall: free-standing 10 tall, joined to the ring by two low bridges at its ends so the holes run clear through
    pad = _box(110, 120, 0, 100, 0, WALL_H) + _box(99, 111, 0, 6, 0, PAD_H) + _box(99, 111, 94, 100, 0, PAD_H)
    for i, g in enumerate(ROUND_GAPS):
        y = 10 + 10 * i
        pad -= _xcyl(y, WALL_H / 2, FILAMENT_MM + 2 * g, 109, 121)
        gauge = mf.Manifold.cylinder(WALL_H + 4, FILAMENT_MM / 2, FILAMENT_MM / 2, 128).rotate((0, 90, 0)).translate((108, y, WALL_H / 2))
        coupons.append(Coupon("round_xy", g, (115, y), gauge, (110, 120, y - 4.9, y + 4.9, 0, WALL_H)))
    frame += _chamfer(pad, 120, 0, -1, 1, WALL_H)
    # dovetail slots below the ring
    pad = _box(-27, 127, -20, 1, 0, WALL_H)
    for i, g in enumerate(LONG_GAPS):
        x = -16 + 22 * i
        pad -= _slot(x, -12, g, DOVETAIL["length"] + 3)          # open at the front edge, closed by 3 mm of pad at the ring
        gauge = _tongue(DOVETAIL["length"], -12, WALL_H).translate((x, 0, 0))
        coupons.append(Coupon("dovetail", g, (x, -12), gauge, (x - 10.9, x + 10.9, -20, 1, 0, WALL_H)))
    frame += _chamfer(pad, -27, -20, 1, 1, WALL_H)
    return frame, coupons, ladder


def build_slider():
    """One body printed plate-down: a 40 x 20 x 3 plate and the nominal dovetail tongue on it (neck at the plate, flare
    5 mm up). The leading edges carry a 0.4 mm 45 degree chamfer. The square peg is its own part (build_peg)."""
    c, length = 0.4, DOVETAIL["length"]
    slope = math.tan(math.radians(DOVETAIL["angle_deg"]))
    neck, flare = DOVETAIL["mouth"] / 2, DOVETAIL["mouth"] / 2 + DOVETAIL["depth"] * slope
    z0, z1 = 3.0, 3.0 + DOVETAIL["depth"]
    y0, y1 = -length / 2, length / 2

    def ring(wn, wf, zn, zf, y):
        return [(x, y, z) for x in (-wn, wn) for z in (zn,)] + [(x, y, z) for x in (-wf, wf) for z in (zf,)]
    # the section sits 0.01 into the plate; the leading (y0) end is pulled in by c on every side
    tongue = mf.Manifold.hull_points([(x + TONGUE_X, y, z) for x, y, z in
                                      ring(neck, flare, z0 - 0.01, z1, y1) + ring(neck, flare, z0 - 0.01, z1, y0 + c)
                                      + ring(neck - c, flare - c, z0 - 0.01, z1 - c, y0)])
    return _box(-20, 20, -10, 10, 0, 3) + tongue


def build_peg():
    """The 5 x 5 x 15 square peg, printed lying on a 15 x 5 side (a standing peg has 25 mm2 on the bed). Its length runs
    along y; the y=0 end carries a 0.4 mm 45 degree chamfer, so that end goes into a square hole first."""
    c = 0.4
    return mf.Manifold.hull_points([(x, y, z) for x in (-2.5, 2.5) for y in (c, 15.0) for z in (0.0, 5.0)]
                                   + [(x, 0.0, z) for x in (-2.5 + c, 2.5 - c) for z in (c, 5.0 - c)])


TONGUE_X = -8.0


def build_pivots():
    """[(gap, arm mesh, fork mesh)]: the strip v2 joint at each LONG_GAPS gap."""
    out = []
    for g in LONG_GAPS:
        solids = pivot.build({"gap": g})["solids"]
        out.append((g, solids["arm"], solids["fork"]))
    return out


def _stl(solid):
    return solid if isinstance(solid, trimesh.Trimesh) else to_mesh(solid)


def _moved(m, offset):
    m = m.copy()
    m.apply_translation(offset)
    return m


def _write_stl(path, mesh):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mesh.export(path)


def _sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def pivot_files():
    return [f"pivots/{role}_g{_name(g)}.stl" for g in LONG_GAPS for role in ("arm", "fork")]


def seal(block):
    rest = {k: v for k, v in block.items() if k != "seal"}
    return hashlib.sha256(json.dumps(rest, sort_keys=True).encode()).hexdigest()


def _folder(directory, sub, names, mates=(), fixed=None):
    """print.json, assembly.json and mates.json through design.Assembly; one step per part, or per mated pair."""
    a = Assembly(fixed=fixed or [names[0]])
    for n in names:
        a.part(n, up=[0, 0, 1])
    for m in mates:
        a.mate(*m)
    if mates:
        for i, m in enumerate(mates):
            a.step([m[1], m[0]], **({"down": "-z"} if i < len(mates) - 1 else {}))
    else:
        a.step(list(names))
    a.write(os.path.join(directory, sub))


def _layout(groups):
    """Shelf-pack groups of meshes (each moves as one) into BED_MM x BED_MM, 5 mm apart. Returns the offset per group."""
    gap = 5.0
    offsets, x, y, row_h = [], 0.0, 0.0, 0.0
    for i, meshes in enumerate(groups):
        lo = [min(m.bounds[0][k] for m in meshes) for k in (0, 1)]
        hi = [max(m.bounds[1][k] for m in meshes) for k in (0, 1)]
        w, h = hi[0] - lo[0], hi[1] - lo[1]
        if i and x + w > BED_MM:                    # the frame is first and sets the row; the rest start right of it
            x, y, row_h = 0.0, y + row_h + gap, 0.0
        offsets.append((x - lo[0], y - lo[1], -min(m.bounds[0][2] for m in meshes)))   # every group stands on z=0
        x, row_h = x + w + gap, max(row_h, h)
    if y + row_h > BED_MM + 1e-6 or any(max(m.bounds[1][0] for m in g) + o[0] > BED_MM + 1e-6 for g, o in zip(groups, offsets)):
        raise CalibrateError(f"the plate does not fit in {BED_MM} x {BED_MM} mm")
    return offsets


def make_plate(directory, material="PLA"):
    """Write the four folders, plate.stl and results.json into `directory`. Returns the printed text."""
    if not isinstance(material, str) or not material.strip() or re.search(r"[/\\\x00]", material):
        raise CalibrateError(f"--material: {material!r} is not a material name")
    results = os.path.join(directory, "results.json")
    used = [os.path.join(directory, n) for n in ("results.json", "plate.stl", "frame", "slider", "peg", "pivots") if os.path.lexists(os.path.join(directory, n))]
    if used:
        raise CalibrateError(f"{', '.join(used)}: already there; pick a new folder so nothing of yours is overwritten")
    frame_mesh = _stl(build_frame()[0])
    slider_mesh = _stl(build_slider())
    peg_mesh = _stl(build_peg())
    pairs = [(g, _stl(arm), _stl(fork)) for g, arm, fork in build_pivots()]
    _write_stl(os.path.join(directory, "frame", "frame.stl"), frame_mesh)
    _write_stl(os.path.join(directory, "slider", "slider.stl"), slider_mesh)
    _write_stl(os.path.join(directory, "peg", "peg.stl"), peg_mesh)
    for g, arm, fork in pairs:
        _write_stl(os.path.join(directory, "pivots", f"arm_g{_name(g)}.stl"), arm)
        _write_stl(os.path.join(directory, "pivots", f"fork_g{_name(g)}.stl"), fork)
    _folder(directory, "frame", ["frame.stl"])
    _folder(directory, "slider", ["slider.stl"])
    _folder(directory, "peg", ["peg.stl"])
    names = [f"{role}_g{_name(g)}.stl" for g in LONG_GAPS for role in ("fork", "arm")]
    _folder(directory, "pivots", names, fixed=[n for n in names if n.startswith("fork")],
            mates=[(f"arm_g{_name(g)}.stl", f"fork_g{_name(g)}.stl", "pivot-hold", material) for g in LONG_GAPS])
    groups = [[frame_mesh], [slider_mesh], [peg_mesh]] + [[arm, fork] for _, arm, fork in pairs]
    offsets = _layout(groups)
    plate = trimesh.util.concatenate([_moved(m, o) for g, o in zip(groups, offsets) for m in g])
    _write_stl(os.path.join(directory, "plate.stl"), plate)
    block = {"version": VERSION, "material": material,
             "gaps": {k: [_key(g) for g in v] for k, v in SECTIONS.items()},
             "sha256": {p: _sha(os.path.join(directory, p)) for p in (*FILES, *pivot_files())}}
    block["seal"] = seal(block)
    template = {"plate": block, "printer": "", "nozzle_mm": "", "layer_mm": "", "filament_profile": "", "date": "",
                "pin_measured_mm": "", "holes": {str(d): "" for d in LADDER_MM},
                "frame": {"outer_x_mm": "", "bar_bottom_mm": "", "bar_top_mm": ""},
                "_note": f"outer_x_mm: measure the plate's outer edge across the round-Z strip, nominal {outer_x_nominal():g} mm. "
                         + _order_text(_pivot_rows(pairs, offsets[3:]))}
    for section, gaps in SECTIONS.items():
        template[section] = {_key(g): "" for g in gaps}
    with open(results, "w", encoding="utf-8") as f:
        json.dump(template, f, indent=1)
        f.write("\n")
    return _instructions(directory, material, _pivot_rows(pairs, offsets[3:]))


def _pivot_rows(pairs, offsets):
    """The pivot pairs' gaps as they sit on the plate: rows from the front (low y), each row left to right."""
    def front_left(meshes, o):
        return round(min(m.bounds[0][1] for m in meshes) + o[1], 3), min(m.bounds[0][0] for m in meshes) + o[0]
    placed = sorted((*front_left((arm, fork), o), g) for (g, arm, fork), o in zip(pairs, offsets))
    rows = {}
    for y, _, g in placed:
        rows.setdefault(y, []).append(_key(g))
    return list(rows.values())


def _order_text(pivot_rows):
    """Which gap is which on the printed plate (from SECTIONS and the layout, not typed)."""
    strips = "; ".join(f"{s}: " + ", ".join(_key(g) for g in SECTIONS[s])
                       for s in ("round_z", "round_xy", "square_z", "dovetail"))
    pivots = " / ".join(", ".join(r) for r in pivot_rows)
    return (f"Strips: gaps run smallest to largest starting at the cut corner: {strips}. "
            f"Pivot pairs left to right as on the plate (rows from the front, ' / ' between rows): {pivots}.")


def _instructions(directory, material, pivot_rows):
    key = "\n".join(f"  {s}: {' | '.join(w)}" for s, w in WORDS.items())
    return (f"wrote {directory}/plate.stl, frame/, slider/, peg/, pivots/ and results.json (material {material})\n"
            f"Answer one word per gap in results.json (blank = not tested):\n{key}\n"
            f"Also fill: printer, nozzle_mm, layer_mm, filament_profile, date (YYYY-MM-DD), pin_measured_mm (your filament), "
            f"holes (measured mm of the 1, 2, 3, 5, 10, 20 mm holes), frame (outer_x_mm across the round-Z strip, bar_bottom_mm, bar_top_mm).\n"
            f"{_order_text(pivot_rows)}\n"
            f"Before printing, run: print-engineer printable {directory}/frame, {directory}/slider, {directory}/peg, {directory}/pivots\n"
            f"Print: open {directory}/plate.stl in Bambu Studio or OrcaSlicer, pick your printer and the filament profile for "
            f"{material} (on a Bambu A1: Generic {material} @BBL A1), print, fill {directory}/results.json, then run "
            f"print-engineer calibrate record {directory}/results.json")


# ---------------------------------------------------------------- record
def _load_results(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        raise CalibrateError(f"{path}: {e}") from e
    if not isinstance(data, dict) or not isinstance(data.get("plate"), dict):
        raise CalibrateError(f"{path}: no plate block")
    return data


def _verify_plate(path, data):
    block = data["plate"]
    here = os.path.dirname(os.path.abspath(path))
    expected = {"version", "material", "gaps", "sha256", "seal"}
    if set(block) != expected or block.get("version") != VERSION or block.get("seal") != seal(block):
        raise CalibrateError(f"{path}: the plate block was edited; make a new plate (print-engineer calibrate plate DIR)")
    if block["gaps"] != {k: [_key(g) for g in v] for k, v in SECTIONS.items()} or set(block["sha256"]) != {*FILES, *pivot_files()}:
        raise CalibrateError(f"{path}: the plate block was edited; make a new plate (print-engineer calibrate plate DIR)")
    for name, digest in block["sha256"].items():
        stl = os.path.join(here, name)
        if not os.path.isfile(stl):
            raise CalibrateError(f"{stl}: missing; record needs the plate files next to results.json")
        if _sha(stl) != digest:
            raise CalibrateError(f"{stl}: changed since the plate was made")
    return here


def _answers(data, path):
    """{section: {gap_key: word}} for the answered gaps only. Refuses an unknown word."""
    out = {}
    for section, gaps in SECTIONS.items():
        raw = data.get(section) or {}
        if not isinstance(raw, dict):
            raise CalibrateError(f"{path}: {section} must be an object of gap: answer")
        unknown = set(raw) - {_key(g) for g in gaps}
        if unknown:
            raise CalibrateError(f"{path}: {section}: no gap {sorted(unknown)[0]}")
        out[section] = {}
        for k, word in raw.items():
            if word in ("", None):
                continue
            if word not in WORDS[section]:
                raise CalibrateError(f"{path}: {section} {k}: {word!r} is not one of {', '.join(WORDS[section])}")
            out[section][k] = word
    return out


def _holes(data, path, material):
    """The measured hole pairs as fit-file entries; refuses a hole 1 mm or more from nominal."""
    pairs, seen = [], {}
    raw = data.get("holes") or {}
    if not isinstance(raw, dict):
        raise CalibrateError(f"{path}: holes must be an object of nominal: measured")
    for nominal, measured in raw.items():
        if measured in ("", None):
            continue
        try:
            n, m = float(nominal), float(measured)
        except (TypeError, ValueError, OverflowError):
            raise CalibrateError(f"{path}: hole {nominal}: {measured!r} is not a number") from None
        if not (math.isfinite(n) and math.isfinite(m)):
            raise CalibrateError(f"{path}: hole {nominal}: {measured!r} is not a number")
        if n in seen:
            raise CalibrateError(f"holes: {seen[n]} and {nominal} are the same size")
        seen[n] = nominal
        if abs(n - m) > HOLE_SPREAD_MM or m <= 0:
            raise CalibrateError(f"{path}: hole {nominal}: measured {measured} is more than {HOLE_SPREAD_MM:g} mm from nominal; measure again")
        pairs.append({"material": material, "nominal_mm": n, "measured_mm": m, "source": "calibrate plate"})
    return sorted(pairs, key=lambda h: h["nominal_mm"])


def _classify(words, good, tight, loose):
    return "good" if words == good else "tight" if words in tight else "loose"


def _gap_status(kind, answers):
    """{gap_key: 'good' | 'tight' | 'loose'} over the gaps every orientation of the kind answered (the worse wins).
    Blanks are skipped. Raises CalibrateError when the good gaps are not one contiguous run."""
    sections, good, tight, loose = KINDS[kind]
    keys = sorted(set.intersection(*(set(answers[s]) for s in sections)))
    status = {}
    for k in keys:
        marks = {_classify(answers[s][k], good, tight, loose) for s in sections}
        status[k] = "tight" if "tight" in marks else "loose" if "loose" in marks else "good"
    order = {"tight": 0, "good": 1, "loose": 2}
    seq = [(k, status[k]) for k in keys]
    for i in range(len(seq) - 1):
        if order[seq[i + 1][1]] < order[seq[i][1]]:
            bad = seq[i + 1][0]
            shown = ", ".join(f"{k} " + "/".join(answers[sec][k] for sec in sections) for k, _ in seq[max(0, i - 1):i + 3])
            raise CalibrateError(f"{kind}: the answers are not in order ({shown}); re-test {bad}")
    return status


def _coupons():
    _, coupons, _ = build_frame()
    return {c.id: c for c in coupons}


def _local(frame, c):
    x0, x1, y0, y1, z0, z1 = c.block
    return frame ^ _box(x0, x1, y0, y1, z0 - 1, z1 + 1)


def _measure(kind, section, gap_key, here, frame_cache, coupons, material, error):
    """slop.check_mate of the plate's own meshes at one gap, judged with `error`: the dict with tight and loose."""
    if section == "pivots":
        arm, fork = (slop.load(os.path.join(here, "pivots", f"{r}_g{_name(float(gap_key))}.stl")) for r in ("arm", "fork"))
        return slop.check_mate(arm, fork, "pivot-hold", material, error)
    if "frame" not in frame_cache:
        frame_cache["frame"] = slop.load(os.path.join(here, "frame", "frame.stl"))
    c = coupons[f"{section}/{gap_key}"]
    return slop.check_mate(c.gauge, _local(frame_cache["frame"], c), kind, material, error)


def _up(x):
    return math.ceil(round(x * 100, 6)) / 100


def _down(x):
    return math.floor(round(x * 100, 6)) / 100


def _below(x):
    return (math.ceil(round(x * 100, 6)) - 1) / 100


def _above(x):
    return (math.floor(round(x * 100, 6)) + 1) / 100


def _rows(data, answers, here, material, holes):
    """[(kind, row dict)] and printed lines for the kinds with a good set."""
    printer, nozzle, layer, profile, date = (data.get(k) for k in ("printer", "nozzle_mm", "layer_mm", "filament_profile", "date"))
    rows, lines = [], []
    statuses = {kind: _gap_status(kind, answers) for kind in KINDS}
    if any(statuses.values()):
        for field, value in (("printer", printer), ("nozzle_mm", nozzle), ("layer_mm", layer), ("filament_profile", profile)):
            if value in ("", None):
                raise CalibrateError(f"results.json: fill {field}")
        try:
            datetime.date.fromisoformat(str(date))
        except ValueError:
            raise CalibrateError(f"results.json: date {date!r} is not YYYY-MM-DD") from None
    if answers["round_z"] or answers["round_xy"]:
        pin = data.get("pin_measured_mm")
        try:
            pin = float(pin)
        except (TypeError, ValueError, OverflowError):
            raise CalibrateError("results.json: fill pin_measured_mm (your filament, in mm)") from None
        if not math.isfinite(pin) or abs(pin - jobs.ROD_MM) > jobs.ROD_TOL_MM + 1e-9:
            raise CalibrateError(f"results.json: pin_measured_mm {pin:g} is outside {jobs.ROD_MM - jobs.ROD_TOL_MM:.2f}-"
                                 f"{jobs.ROD_MM + jobs.ROD_TOL_MM:.2f}; the plate's pin gauge is {jobs.ROD_MM} mm filament")
    coupons, cache = _coupons(), {}
    base = fits.printer_error()
    shipped_moving = {r.kind: r.moving for r in fits.ROWS}
    for kind, (sections, good, tight_w, loose_w) in KINDS.items():
        status = statuses[kind]
        if not status:
            continue
        size = PIN_MM[kind]
        measured = fits._pair_error(holes, material, size)     # None: no pairs, so the printer-error value of today is saved
        error = base if measured is None else measured
        S = [k for k, s in status.items() if s == "good"]
        if not S:
            lines.append(f"{kind}/{material}: no gap works in your answers; no row written")
            continue
        lo, hi = min(S), max(S)
        tight_k = [k for k, s in status.items() if s == "tight" and k < lo]
        loose_k = [k for k, s in status.items() if s == "loose" and k > hi]
        get = lambda k, field: [_measure(kind, s, k, here, cache, coupons, material, error)[field] for s in sections]
        loose_limit = (_below(min(get(min(loose_k), "loose"))) if loose_k
                       else _up(min(get(hi, "loose")) + fits.HEADROOM_MM))
        tight_min = (_above(max(get(max(tight_k), "tight"))) if tight_k
                     else _down(max(get(lo, "tight")) - fits.HEADROOM_MM))
        gap = float(lo)
        source = f"{printer} {nozzle}mm {layer}mm {profile} {date} calibrate plate"
        row = {"kind": kind, "material": material, "gap": gap, "loose_limit": loose_limit, "tight_min": tight_min,
               "moving": shipped_moving.get(kind, kind == "dovetail"), "source": source, "rank": "a1",
               "printer": printer, "nozzle_mm": nozzle, "layer_mm": layer, "orientation": ORIENTATION[kind],
               "date": str(date), "smallest_pass": lo, "largest_hold": hi}
        row["error_basis_mm"] = round(error, 6)     # the limits were computed with it, so the row is judged with it later
        parsed = fits._parse_row(row)
        errors = fits.table_errors([parsed, fits.Row("printer-error", "any", base, None, "x", "published")])
        if errors:
            lines.append(f"{kind}/{material}: good range {lo}-{hi} is narrower than the printed error band; "
                         f"re-test with the next gap up (no row written)")
            continue
        rows.append(row)
    return rows, lines


SHRINK_MAX_PCT, FOOT_MAX_MM = 3.0, 1.0


def outer_x_nominal():
    """The plate's outer X length across the round-Z strip (the strip's two ends), read off the frame geometry."""
    box = (build_frame()[0] ^ _box(-50, 250, 103, 105, 1, 2)).bounding_box()
    return box[3] - box[0]


FOOT_NOISE_MM = 0.05      # a bar bottom this much narrower than its top is caliper noise or slicer compensation: read as 0


def _advice(data, material, holes):
    """(entry or None, [NOTE lines]). Slicer advice from the frame measurements and the 10 mm hole."""
    def num(v, name):
        if v in ("", None):
            return None
        try:
            f = float(v)
        except (TypeError, ValueError, OverflowError):
            raise CalibrateError(f"results.json: frame {name}: {v!r} is not a number") from None
        if not math.isfinite(f):
            raise CalibrateError(f"results.json: frame {name}: {v!r} is not a number")
        return f
    f = data.get("frame") or {}
    ox, top, bottom = (num(f.get(k), k) for k in ("outer_x_mm", "bar_top_mm", "bar_bottom_mm"))
    notes = []
    if f.get("outer_y_mm") not in ("", None):       # an older plate measured Y; the advice is now X, so it is not carried over
        notes.append("NOTE outer_y_mm is from an older plate and is ignored; measure outer_x_mm")
    entry = {"material": material}
    if ox is not None:
        nominal = outer_x_nominal()
        pct = (nominal - ox) / nominal * 100
        if abs(pct) > SHRINK_MAX_PCT:
            raise CalibrateError(f"results.json: frame outer_x_mm {ox:g} is {pct:+.1f} % from the nominal {nominal:g} mm "
                                 f"(over {SHRINK_MAX_PCT:g} %); measure the edge across the round-Z strip again")
        entry["shrink_x_pct"] = round(pct, 3)
    if top is not None and bottom is not None:
        foot = round((bottom - top) / 2, 6)
        if not -FOOT_NOISE_MM <= foot <= FOOT_MAX_MM:
            raise CalibrateError(f"results.json: frame: elephant foot {foot:g} mm is outside -{FOOT_NOISE_MM}..{FOOT_MAX_MM}")
        if foot < 0:
            notes.append(f"NOTE elephant foot {foot:g} mm read as 0")
            foot = 0.0
        entry["elephant_foot_mm"] = round(foot, 3)
    ten = next((h for h in holes if h["nominal_mm"] == 10), None)
    if ten:
        entry["hole_comp_10mm_mm"] = round((ten["nominal_mm"] - ten["measured_mm"]) / 2, 3)
    return (entry if len(entry) > 1 else None), notes


def record(path):
    """Write rows from results.json into the user fit file. Returns the printed lines. CalibrateError = refuse, nothing written."""
    data = _load_results(path)
    here = _verify_plate(path, data)
    material = data["plate"]["material"]
    answers = _answers(data, path)
    holes = _holes(data, path, material)
    target = fits.user_path()
    try:
        current = fits.read_user(target)
    except fits.FitFileError as e:
        raise CalibrateError(f"{e}; fix or delete that file first") from e
    kept = {float(h["nominal_mm"]): h for h in current.holes if h["material"] == material}
    merged = sorted({**kept, **{float(h["nominal_mm"]): h for h in holes}}.values(), key=lambda h: h["nominal_mm"])
    rows, lines = _rows(data, answers, here, material, merged)     # measured with the pairs the file will hold
    advice, notes = _advice(data, material, holes)
    out = list(lines) + notes
    if not merged:
        out.append("NOTE holes not measured: size-free error used")
    new_rows = [dict(r) for r in rows]
    mine = {(n["kind"], n["material"], None) for n in new_rows}
    written = [r for r in current.rows if fits.key(r) not in mine]
    for n in new_rows:
        try:
            was = fits.row(n["kind"], n["material"]).gap
        except KeyError:
            was = None
        out.append(f"{n['kind']}/{n['material']} {was} -> {n['gap']} (loose limit {n['loose_limit']}, tight min {n['tight_min']})"
                   if was is not None else f"{n['kind']}/{n['material']} new {n['gap']} (loose limit {n['loose_limit']}, tight min {n['tight_min']})")
    user_rows = [_row_json(r) for r in written] + new_rows
    all_holes = [h for h in current.holes if h["material"] != material] + merged
    old = next((s for s in current.slicer if advice and s.get("material") == material), {})
    slicer = [s for s in current.slicer if not (advice and s.get("material") == material)] + ([{**old, **advice}] if advice else [])
    doc = {"version": fits.FILE_VERSION, "rows": user_rows, "holes": all_holes, "slicer": slicer}
    if not rows and not holes and not advice:
        return out + ["nothing to write"]
    _write(target, doc, current is not fits.EMPTY and os.path.exists(target))
    if advice:
        out.append("slicer advice (not applied): " + ", ".join(f"{k} {v}" for k, v in advice.items() if k != "material"))
        out.append("use print-engineer's hole error or the slicer's X-Y hole compensation, not both; "
                   "if you change a slicer value, print the plate again")
    out.append(f"wrote {target}")
    return out


def _row_json(r):
    d = {"kind": r.kind, "material": r.material, "gap": r.gap, "loose_limit": r.loose_limit, "tight_min": r.tight_min,
         "moving": r.moving, "source": r.source, "rank": r.rank}
    if r.size is not None:
        d["size"] = r.size
    if r.value_mm is not None:
        d["value_mm"] = r.value_mm
    d.update(r.extra or {})
    return d


def _write(target, doc, existed):
    parent = os.path.dirname(target)
    os.makedirs(parent, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=parent, prefix=".fits.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f, indent=1)
            f.write("\n")
        try:
            fits.read_user(tmp)          # the whole file again, before it replaces anything
        except fits.FitFileError as e:
            raise CalibrateError(str(e).replace(tmp, target)) from e
        if existed:
            shutil.copyfile(target, target + ".previous")
            shutil.copymode(target, target + ".previous")
        if existed:
            shutil.copymode(target, tmp)
        os.replace(tmp, target)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
