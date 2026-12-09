"""Locating keys for a glued join: pegs on one part, sockets in the other, faces touching at z = 0.
Numbers: a glued foot-to-body joint: 3 pegs of 4 x 4, sockets 4.5 deep, placed so the part only fits one way round.
Gap: fits "glue" PLA."""
import manifold3d as mf

from print_engineer import fits
from print_engineer.parts import mesh as _mesh, settings

SEGMENTS = 64


def build(params):
    p = settings({"pegs": [(-10.0, -20.0), (10.0, -20.0), (0.0, 20.0)], "peg_d": 4.0, "peg_h": 4.0, "socket_depth": 4.5,
                  "plate": (30.0, 50.0), "base_t": 6.0, "part_t": 5.0, "gap": fits.gap("glue", "PLA")[0]}, params)
    width, length = p["plate"]
    half = p["peg_d"] / 2
    if any(abs(x) + half > width / 2 or abs(y) + half > length / 2 for x, y in p["pegs"]):
        raise ValueError("every peg must be inside the plate")
    if not p["socket_depth"] > p["peg_h"]:
        raise ValueError("socket_depth must be more than peg_h")
    base = mf.Manifold.cube((width, length, p["base_t"]), True).translate((0, 0, -p["base_t"] / 2))
    part = mf.Manifold.cube((width, length, p["part_t"]), True).translate((0, 0, p["part_t"] / 2))
    cutter = mf.Manifold()
    for x, y in p["pegs"]:
        r = p["peg_d"] / 2
        part += mf.Manifold.cylinder(p["peg_h"], r, r, SEGMENTS).translate((x, y, -p["peg_h"]))
        socket = mf.Manifold.cylinder(p["socket_depth"], r + p["gap"], r + p["gap"], SEGMENTS)
        cutter += socket.translate((x, y, -p["socket_depth"]))
    return {"solids": {"base": _mesh(base - cutter), "part": _mesh(part)}, "cutter": _mesh(cutter),
            "mates": [{"a": "part.stl", "b": "base.stl", "kind": "glue", "material": "PLA"}],
            "assembly": [{"add": ["base.stl"], "down": "-z"}, {"add": ["part.stl"]}],
            "fixed": ["base.stl"], "glued": [["part.stl", "base.stl"]]}
