"""Sliding dovetail along y: slot in the base, tongue and plate on the rail. `gap` is per side, normal to each face,
and REQUIRED: no gap has been proven on a test print yet.
Default sizes: mouth 10, depth 5, flanks 30 deg, 30 long (numbers measured from a downloaded slide test; our outline).
The joint stops nothing along y: the caller closes both ends, and hold.py stays RED until then."""
import math

import manifold3d as mf

from print_engineer.parts import mesh, settings


def build(params):
    p = settings({"gap": None, "mouth": 10.0, "depth": 5.0, "angle_deg": 30.0, "length": 30.0,
                  "width": 30.0, "height": 10.0, "plate_t": 4.0}, params)
    gap = p["gap"]
    if gap is None:
        raise ValueError("gap is required: print the dovetail and slide tests and pick one")
    if not (0 < p["angle_deg"] < 60 and p["depth"] < p["height"]):
        raise ValueError("angle_deg must be between 0 and 60 (both excluded) and depth less than height")
    slope, lean = math.tan(math.radians(p["angle_deg"])), math.cos(math.radians(p["angle_deg"]))
    top, depth, length, width = p["height"], p["depth"], p["length"], p["width"]

    def trapezoid(z0, z1, shrink):
        half = lambda z: p["mouth"] / 2 + (top - z) * slope - shrink
        points = [(-half(z0), z0), (half(z0), z0), (half(z1), z1), (-half(z1), z1)]
        # drawn in x-y, stood up so y becomes z and the extrusion runs along -y
        return mf.CrossSection([points]).extrude(length).rotate((90, 0, 0)).translate((0, length / 2, 0))

    def block(z0, z1):
        return mf.Manifold.cube((width, length, z1 - z0)).translate((-width / 2, -length / 2, z0))

    slot = trapezoid(top - depth, top + 0.01, 0.0)
    rail = trapezoid(top - depth + gap, top + gap + 0.01, gap / lean) + block(top + gap, top + gap + p["plate_t"])
    return {"solids": {"base": mesh(block(0, top) - slot), "rail": mesh(rail)}, "cutter": mesh(slot),
            "mates": [{"a": "rail.stl", "b": "base.stl", "kind": "slide", "material": "PLA"}],
            "assembly": [{"add": ["base.stl"], "down": "-z"}, {"add": ["rail.stl"]}],
            "fixed": ["base.stl"], "glued": []}
