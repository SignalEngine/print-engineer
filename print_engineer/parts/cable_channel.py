"""Cable channel: a U base along x and a lid whose two side walls flex over the base ridges and hook under them.
Numbers: MakerWorld 1798646 v1.8 (numbers only, our outline: the inward bead and the corner chamfers are left out).
The lid rests on the base wall tops and lifts 2 x `play` before the 45 deg catch. `hook` is the catch depth past the
ridge; any other value leaves strength.PROVEN_SNAPS and goes back under the strain rule. The ends are open: the
caller stops the lid sliding along x. `cutter` is the cable space."""
import manifold3d as mf

from print_engineer import strength
from print_engineer.parts import mesh, settings

LID = next(p for p in strength.PROVEN_SNAPS if p["name"] == "raceway-lid")
PLAY = 0.13                                   # per side; 1798646 v1.8 seated play 0.127/0.132
FLANGE, RIDGE, INNER, GROOVE = 8.0, 7.5, 6.0, 1.0   # base half widths; GROOVE is its depth under the ridge
FLOOR, HEIGHT, CATCH_Z = 1.5, 9.644, 4.0      # the base's 45 deg catch face is z = |y| - CATCH_Z
LID_HALF, TOP, LEAD = 9.0, 1.5, 0.35          # lid half width, top thickness, lead-in under the hook


def prism(points, length):
    """A (y, z) outline run along x."""
    return mf.CrossSection([points]).extrude(length).rotate((90, 0, 90))


def build(params):
    p = settings({"length": 50.0, "hook": LID["deflection_mm"], "play": PLAY}, params)
    length, hook, drop = p["length"], p["hook"], LID["length_mm"]
    groove = RIDGE - GROOVE
    half = [(FLANGE, 0), (FLANGE, FLOOR), (groove, FLOOR), (groove, groove - CATCH_Z), (RIDGE, RIDGE - CATCH_Z),
            (RIDGE, HEIGHT), (INNER, HEIGHT), (INNER, FLOOR)]
    base = prism(half + [(-y, z) for y, z in reversed(half)], length)

    # lid z = 0 is the hook tip; resting, its top inner face is on the base wall tops
    face = LID_HALF - LID["thickness_mm"]                                # lid wall inner face
    tip = RIDGE - hook
    rise = -CATCH_Z - (HEIGHT - drop) - 2 * p["play"]                    # the catch face is z = |y| + rise
    half = [(tip + LEAD, 0), (LID_HALF, 0), (LID_HALF, drop + TOP)]
    inner = [(face, drop), (face, face + rise), (tip, tip + rise), (tip, LEAD)]
    outline = half + [(-y, z) for y, z in reversed(half)] + [(-y, z) for y, z in reversed(inner)] + inner
    lid = prism(outline, length).translate((0, 0, HEIGHT - drop))

    cable = prism([(-INNER, FLOOR), (INNER, FLOOR), (INNER, HEIGHT), (-INNER, HEIGHT)], length)
    return {"solids": {"base": mesh(base), "lid": mesh(lid)}, "cutter": mesh(cable),
            "mates": [{"a": "lid.stl", "b": "base.stl", "kind": "snap", "feature": "cantilever",
                       "length_mm": drop, "thickness_mm": round(LID_HALF - face, 3), "width_mm": length,
                       "material": LID["material"], "layers": LID["layers"], "repeated": True,
                       "deflection_mm": round(RIDGE - tip, 3), "force_n": None}],
            "assembly": [{"add": ["base.stl"], "down": "-z"}, {"add": ["lid.stl"]}],
            "fixed": ["base.stl"], "glued": []}
