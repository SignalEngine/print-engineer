"""A screw into a nut: a hex pocket in the thread part's far face, and the clearance hole through both parts. One build() per
screw. Cut `cutter` from the thread part and `clearance_cutter` from the head part with design.cut; there is no solid to add.
No source gives a printed pocket size, so `pocket_mm` (across the flats) and `pocket_source` are your own strip result
(examples/fastener-strip). A nut other than M3 also needs pocket_depth_mm and pocket_depth_source.
`at` is the point on the joint plane where the screw crosses; `axis` is the way the screw travels ("-z" = down)."""
import math

import manifold3d as mf

from print_engineer import screws
from print_engineer.parts import settings
from print_engineer.parts.screw_boss import PAST_MM, bore, joined, lookup, require


def build(params):
    p = settings({"head_part": None, "thread_part": None, "material": None, "size": None, "pocket_mm": None,
                  "pocket_source": None, "pocket_depth_mm": None, "pocket_depth_source": None, "at": None, "axis": None,
                  "screw_length": None, "head_thickness": None, "thread_thickness": None, "clearance": "medium",
                  "load_n": None}, params)
    require(p, "head_part", "thread_part", "material", "size", "at", "axis", "screw_length", "head_thickness",
            "thread_thickness")
    if p["pocket_mm"] is None or not p["pocket_source"]:
        raise ValueError(f"a nut needs pocket_mm and pocket_source; {screws.NOT_PROVEN}")
    axis, far = p["axis"], p["thread_thickness"]
    through = lookup(screws.clearance, p["size"], p["clearance"])
    depth = lookup(screws.pocket_depth, p["size"], p["pocket_depth_mm"], p["pocket_depth_source"])
    thickness = screws.nut_thickness(p["size"])
    if thickness is not None and depth < thickness:
        raise ValueError(f"pocket_depth_mm {depth:g} is under the nut's thickness {thickness:g}")
    if p["pocket_mm"] <= through + screws.NUT_WIDER_MM:
        raise ValueError(f"pocket_mm {p['pocket_mm']:g} must be more than {screws.NUT_WIDER_MM:g} mm wider than the clearance hole {through:g}")
    if not 0 < depth < far:
        raise ValueError(f"nut pocket depth {depth:g} must be under thread_thickness {far:g}")
    pose = screws.frame(p["at"], axis)
    flats = p["pocket_mm"] + (0 if axis in ("+z", "-z") else screws.LAYER_MM / 4)
    corner = flats / 2 / math.cos(math.pi / 6)
    pocket = mf.Manifold.cylinder(depth + PAST_MM, corner, corner, 6).translate((0, 0, far - depth))   # a corner points up
    return joined(p, "nut", pose, {}, bore(through, -PAST_MM, far + PAST_MM, axis) + pocket,
                  bore(through, -p["head_thickness"] - PAST_MM, PAST_MM, axis),
                  **{k: p[k] for k in ("pocket_mm", "pocket_source", "pocket_depth_mm", "pocket_depth_source")})
