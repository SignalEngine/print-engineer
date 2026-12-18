"""A screw join: a boss on the thread part, its hole (melt-in insert or self-tapping pilot) and the clearance hole through the
head part. One build() per screw. Union the boss into the thread part first, then cut `cutter` from it and
`clearance_cutter` from the head part with design.cut. Hole sizes come from screws.py; a self-tap hole has no sourced size,
so it needs your own strip result (examples/fastener-strip).
`at` is the point on the joint plane where the screw crosses; `axis` is the way the screw travels ("-z" = down)."""
import manifold3d as mf

from print_engineer import screws
from print_engineer.parts import mesh, settings

BOSS_OVER_MM = 1.0   # a blind insert hole is its insert plus 1 mm; the boss must be at least as tall as that hole
PAST_MM = 0.1       # cutters stick out of the open face, so no skin is left


def bore(d, lo, hi, axis):
    """Round hole; a teardrop with its point up when it lies flat, so its roof prints without support."""
    hole = screws.rod(d, lo, hi)
    if axis in ("+z", "-z"):
        return hole
    tip = mf.Manifold.cube((d / 4, d / 4, hi - lo), True).rotate((0, 0, 45))
    tip = tip.translate((d / 2 ** 0.5 - d / 4 / 2 ** 0.5, 0, (lo + hi) / 2))
    return mf.Manifold.batch_hull([hole, tip])


def lookup(get, *args):
    try:
        return get(*args)
    except KeyError as e:       # a missing row: one line, without KeyError's quotes
        raise ValueError(e.args[0]) from None


def require(p, *names):
    missing = [n for n in names if p[n] is None]
    if missing:
        raise ValueError(f"missing parameter: {', '.join(missing)}")


def joined(p, method, pose, solids, cutter, through, **fields):
    """The library's return shape, shared with nut_trap."""
    row = {"a": p["head_part"], "b": p["thread_part"], "kind": "screw", "material": p["material"], "size": p["size"],
           "method": method, "at": [float(v) for v in p["at"]], "axis": p["axis"], "screw_length": p["screw_length"],
           "clearance": p["clearance"], "load_n": p["load_n"], **fields}
    return {"solids": {k: mesh(s.transform(pose)) for k, s in solids.items()}, "cutter": mesh(cutter.transform(pose)),
            "clearance_cutter": mesh(through.transform(pose)), "mates": [{k: v for k, v in row.items() if v is not None}],
            "assembly": [{"add": [p["thread_part"]], "down": p["axis"]}, {"add": [p["head_part"]]}],
            "fixed": [p["thread_part"]], "glued": []}


def build(params):
    p = settings({"head_part": None, "thread_part": None, "material": None, "size": None, "method": None, "product": None,
                  "hole_mm": None, "hole_source": None, "at": None, "axis": None, "screw_length": None,
                  "head_thickness": None, "boss_height": None, "boss_wall": screws.BOSS_WALL_MM, "clearance": "medium",
                  "load_n": None}, params)
    require(p, "head_part", "thread_part", "material", "size", "method", "at", "axis", "screw_length", "head_thickness",
            "boss_height")
    size, d = p["size"], p["hole_mm"]
    through = lookup(screws.clearance, size, p["clearance"])
    if d is not None and not p["hole_source"]:
        raise ValueError(f"hole_mm needs hole_source; {screws.NOT_PROVEN}")
    if p["method"] == "insert":
        published, depth, od, row = lookup(screws.insert_for, size, p["product"])
        d = published if d is None else d
        if p["boss_height"] < row["values"]["length"] + BOSS_OVER_MM:
            raise ValueError(f"boss_height {p['boss_height']:g} must be at least the insert length plus {BOSS_OVER_MM:g} mm "
                             f"({row['values']['length'] + BOSS_OVER_MM:g} mm)")
    elif p["method"] == "self-tap":
        if d is None:
            raise ValueError(f"self-tap needs hole_mm and hole_source; {screws.NOT_PROVEN}")
        least, most = screws.tap_range(size)
        if not least <= d <= most:
            raise ValueError(f"self-tap hole_mm {d:g} must be {least:g} to {most:g} mm for {size}")
        depth, od = p["screw_length"] - p["head_thickness"], d
    else:
        raise ValueError(f"method must be insert or self-tap, got {p['method']!r} (a nut: parts.nut_trap)")
    pose = screws.frame(p["at"], p["axis"])
    # the cutters run past the joint plane; the hole depth counts from that plane
    return joined(p, p["method"], pose, {"boss": screws.rod(od + 2 * p["boss_wall"], 0, p["boss_height"])},
                  bore(d, -PAST_MM, depth, p["axis"]),
                  bore(through, -p["head_thickness"] - PAST_MM, PAST_MM, p["axis"]),
                  product=p["product"], hole_mm=p["hole_mm"], hole_source=p["hole_source"])
