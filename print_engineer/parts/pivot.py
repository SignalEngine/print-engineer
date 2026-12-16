"""Print-in-place cone pivot with 12 detents: holds a pose. Joint axis along +y through (0, 0, AXIS_Z), flat on z = 0.
Numbers: a test strip printed on a Bambu Lab A1 (J20 and J25 passed).
Idea and numbers only from the Stack-chan arm (CC BY-NC-SA); this outline is our own. Gap: fits "pivot-hold" PLA.
A pivot-hold mate makes the arm and its fork one print job (jobs.py): they print joined, in their assembled position."""
import math

import manifold3d as mf

from print_engineer import fits
from print_engineer.parts import mesh, settings

SEGMENTS = 64
AXIS_Z, HUB_R, MID_T, CHEEK_T, CONE_R, CONE_H = 5.6, 8.0, 6.2, 5.9, 3.8, 3.4
DIM_R, DIM_D, DIM_PCD_R, NDIM = 1.281, 0.619, 5.7, 12
BAR_L, BAR_H, BLK_X0, BLK_X1, BLK_H = 40.0, 10.0, -24.0, -8.5, 10.5


def _box(x0, x1, y0, y1, z0, z1):
    return mf.Manifold.cube((x1 - x0, y1 - y0, z1 - z0)).translate((x0, y0, z0))


def _ycyl(r0, r1, y0, y1):
    """Cylinder or cone on the joint axis: radius r0 at y0, r1 at y1 (either order)."""
    if y0 > y1:
        r0, r1, y0, y1 = r1, r0, y1, y0
    return mf.Manifold.cylinder(y1 - y0, r0, r1, SEGMENTS).rotate((-90, 0, 0)).translate((0, y0, AXIS_Z))


def _ball(r, deg, y):
    a = math.radians(deg)
    return mf.Manifold.sphere(r, SEGMENTS).translate((DIM_PCD_R * math.cos(a), y, AXIS_Z + DIM_PCD_R * math.sin(a)))


def build(params):
    p = settings({"gap": fits.gap("pivot-hold", "PLA")[0], "cone_deg": 45.0}, params)
    if not 0 < p["cone_deg"] <= 45:
        raise ValueError(f"cone_deg must be over 0 and at most 45, got {p['cone_deg']}")
    gap, h = p["gap"], MID_T / 2
    slope = math.tan(math.radians(p["cone_deg"]))          # cone_deg is the half angle from the axis
    side = gap + 0.02
    face, out = h + side, h + side + CHEEK_T
    offset = gap / math.cos(math.radians(p["cone_deg"]))   # radial shift of a cone offset by gap along its normal

    def socket_r(a):                                       # a = distance from the middle-link face
        return CONE_R - a * slope + offset

    arm = _ycyl(HUB_R, HUB_R, -h, h) + _box(0, BAR_L, -h, h, 0, BAR_H)
    fork = _box(BLK_X0, BLK_X1, -out, out, 0, BLK_H)
    cutter = mf.Manifold()
    for s in (-1, 1):
        arm += _ycyl(CONE_R + 0.01 * slope, max(CONE_R - CONE_H * slope, 0.01), s * (h - 0.01), s * (h + CONE_H))
        y0, y1 = sorted((s * face, s * out))
        fork += _ycyl(HUB_R, HUB_R, y0, y1) + _box(BLK_X1 - 0.01, 0, y0, y1, 0, BLK_H)
        cutter += _ycyl(socket_r(side - 0.01), socket_r(CONE_H + gap), s * (face - 0.01), s * (h + CONE_H + gap))
    for s in (-1, 1):
        for i in range(NDIM):
            arm -= _ball(DIM_R, 90 + 360 / NDIM * i, s * (h + DIM_R - DIM_D))
    fork -= cutter
    for s in (-1, 1):   # one bump per cheek at 12 o'clock: the dimple sphere shrunk by the gap
        y0, y1 = sorted((s * (h - 1.0), s * (face + 0.01)))
        fork += _ball(DIM_R - gap, 90, s * (h + DIM_R - DIM_D)) ^ _box(-3, 3, y0, y1, 0, 20)
    bed = _box(-60, 60, -30, 30, -20, 0)
    return {"solids": {"arm": mesh(arm - bed), "fork": mesh(fork - bed)}, "cutter": mesh(cutter),
            "mates": [{"a": "arm.stl", "b": "fork.stl", "kind": "pivot-hold", "material": "PLA"}],
            "assembly": [{"add": ["fork.stl", "arm.stl"]}], "fixed": ["fork.stl"], "glued": []}
