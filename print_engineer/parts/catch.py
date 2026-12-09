"""Snap catch: an H clip (two arms per end, printed flat) in a blind socket, pushed in along +x, pulled out by hand.
Numbers: strip v2 K3 (MakerWorld 810535, numbers only, our outline; catch face 70 deg), hand-tested on a Bambu Lab A1
2026-12-07. Socket mouth face at x = 0; the clip sits pulled back until its catch touches the shoulder.
`hook` is the catch depth; the arm bends hook less the mouth play (0.945 for K3). Any other value leaves
strength.PROVEN_SNAPS and goes back under the strain rule."""
import math

import manifold3d as mf

from print_engineer import strength
from print_engineer.parts import mesh, settings

K3 = next(p for p in strength.PROVEN_SNAPS if p["name"] == "k3-clip")
THICK = 4.8                                  # clip, along z
HALF_L, HALF_W = 7.8, 3.8                    # clip: half length, half width over the arm faces
CATCH_DEG, LEAD_DEG = 70.0, 40.0             # from the insertion axis
MOUTH = HALF_W + 0.2                         # half slot mouth: 0.2 per side
HOOK = 1.145                                 # catch depth, 810535
SHOULDER, DEPTH, POCKET, SLOT_H = 6.2, 8.0, 5.5, 5.0   # from the mouth face; POCKET is a half width
BLOCK = (10.0, 15.0, 10.0)


def build(params):
    p = settings({"hook": HOOK}, params)
    hook = p["hook"]
    tip = HALF_L - hook / math.tan(math.radians(LEAD_DEG))
    root = tip - hook / math.tan(math.radians(CATCH_DEG))
    web, inner = HALF_L - K3["length_mm"], HALF_W - K3["thickness_mm"]
    # one quarter of the H, from the +x end round the top; mirrored for the rest
    arm = [(web, inner), (HALF_L, inner), (HALF_L, HALF_W), (tip, HALF_W + hook), (root, HALF_W)]
    top = arm + [(-x, y) for x, y in reversed(arm)]
    outline = top + [(x, -y) for x, y in reversed(top)]
    # where the catch face crosses the mouth edge sits on the shoulder (computed for the K3 hook)
    seat = SHOULDER - (tip + (MOUTH - HALF_W - hook) / math.tan(math.radians(CATCH_DEG)))
    clip = mf.CrossSection([outline]).extrude(THICK).translate((seat, 0, -THICK / 2))

    def box(x0, x1, half_y, half_z):
        return mf.Manifold.cube((x1 - x0, 2 * half_y, 2 * half_z)).translate((x0, -half_y, -half_z))

    cutter = box(-0.01, SHOULDER, MOUTH, SLOT_H / 2) + box(SHOULDER, DEPTH, POCKET, SLOT_H / 2)
    socket = box(0, BLOCK[0], BLOCK[1] / 2, BLOCK[2] / 2) - cutter
    return {"solids": {"socket": mesh(socket), "clip": mesh(clip)}, "cutter": mesh(cutter),
            "mates": [{"a": "clip.stl", "b": "socket.stl", "kind": "snap", "feature": "cantilever",
                       "length_mm": K3["length_mm"], "thickness_mm": K3["thickness_mm"], "width_mm": THICK,
                       "material": K3["material"], "layers": K3["layers"], "repeated": True,
                       "deflection_mm": round(hook - (MOUTH - HALF_W), 3), "force_n": None}],
            "assembly": [{"add": ["socket.stl"], "down": "-z"}, {"add": ["clip.stl"]}],
            "fixed": ["socket.stl"], "glued": []}
