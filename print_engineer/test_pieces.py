"""Test prints. pin_coupon: a filament pin in a blind bore, closed by a keyed part glued on top. fastener_strip: M3 insert
holes, pilot holes, clearance holes and nut pockets, to find the sizes that fit on your printer."""
import math

import manifold3d as mf
import trimesh

from print_engineer import design, screws
from print_engineer.parts import glue_key, mesh, pin

PIN_LENGTH = 5.0


def pin_coupon(blocked=True):
    """The pin in a glued pair: blind bore in the keyed base, the keyed part on top closes it.
    blocked=False leaves the part off (the tests' seeded defect)."""
    key = glue_key.build({"base_t": 7.0})      # the bore floor is the thin wall: 1.5 mm, not 0.5
    joint = pin.build({"bore": "base.stl", "blockers": ["base.stl", "part.stl"], "length": PIN_LENGTH})
    solids = {"base": trimesh.boolean.difference([key["solids"]["base"], joint["cutter"]]), "pin": joint["solids"]["pin"]}
    mates, steps, glued = list(joint["mates"]), list(joint["assembly"]), []
    if blocked:
        solids["part"] = key["solids"]["part"]
        mates += key["mates"]   # glue mate judged on the PLA glue row; no PETG-CF glue row exists yet
        glued = key["glued"]
    else:
        steps = steps[:-1]
        steps[-1] = {"add": steps[-1]["add"]}
    return {"solids": solids, "mates": mates, "assembly": steps, "fixed": joint["fixed"], "glued": glued, "stock": joint["stock"]}


STRIP_PITCH, STRIP_PER_ROW, STRIP_PLATE = 10, 12, (130, 45, 12)
ROW_Y, NUMBER_DY, NUMBER_DEEP = 13, -9, 0.6
STROKE, DIGIT_W, DIGIT_H = 0.8, 2.8, 4.8
SEVEN = ("abcdef", "bc", "abged", "abgcd", "fgbc", "afgcd", "afgedc", "abc", "abcdefg", "abcdfg")     # lit strokes of 0 to 9


def _number(n):
    """The number as seven-segment strokes, centred, 2 x NUMBER_DEEP high (cut at the top face)."""
    x1, y1, h = DIGIT_W - STROKE, DIGIT_H - STROKE, DIGIT_H / 2
    boxes = {"a": (0, y1, DIGIT_W, STROKE), "g": (0, y1 / 2, DIGIT_W, STROKE), "d": (0, 0, DIGIT_W, STROKE),
             "f": (0, h, STROKE, h), "b": (x1, h, STROKE, h), "e": (0, 0, STROKE, h), "c": (x1, 0, STROKE, h)}
    step, text = DIGIT_W + 1, str(n)
    strokes = [mf.Manifold.cube((w, d, 2 * NUMBER_DEEP)).translate((i * step + x, y, -NUMBER_DEEP))
               for i, digit in enumerate(text) for x, y, w, d in (boxes[s] for s in SEVEN[int(digit)])]
    return mf.Manifold.batch_boolean(strokes, mf.OpType.Add).translate((-(len(text) * step - 1) / 2, -DIGIT_H / 2, 0))


def strip_holes():
    """[(what, mm)] in strip order, M3 only. Every size is a screws.py row, or a step up from one."""
    first, _, _, _ = screws.insert("cnck-m3x5.7")
    pockets = {round(5.45 + 0.05 * k, 3) for k in range(12)} | set(screws.candidates("nut-pocket-candidate", "M3"))
    return ([("insert", round(first + 0.1 * k, 3)) for k in range(5)]
            + [("pilot", d) for d in screws.candidates("pilot-candidate", "M3")]
            + [("clearance", d) for d in sorted(screws.clearance("M3", t) for t in ("fine", "medium", "coarse"))]
            + [("nut pocket", d) for d in sorted(pockets)])


def fastener_strip():
    """One plate with every M3 hole size to try, numbered from 1. Holes run down from the top face; the plate round each
    hole is at least one boss wall thick, so it is the pull coupon too."""
    length, width, thick = STRIP_PLATE
    insert_depth, trap = screws.insert("cnck-m3x5.7")[1], screws.pocket_depth("M3")
    deep = {"insert": insert_depth, "pilot": 10, "clearance": thick + 1, "nut pocket": trap}
    past, cuts = 1, []
    for i, (what, d) in enumerate(strip_holes()):
        x = (i % STRIP_PER_ROW - (STRIP_PER_ROW - 1) / 2) * STRIP_PITCH
        y = ROW_Y if i < STRIP_PER_ROW else ROW_Y - width / 2
        if what == "nut pocket":
            corner = d / 2 / math.cos(math.pi / 6)
            hole = (mf.Manifold.cylinder(trap + past, corner, corner, 6).translate((0, 0, -trap))
                    + screws.rod(screws.clearance("M3"), -thick - past, 0))
        else:
            hole = screws.rod(d, -deep[what], past)
        cuts += [hole.translate((x, y, thick)), _number(i + 1).translate((x, y + NUMBER_DY, thick))]
    plate = mf.Manifold.cube((length, width, thick)).translate((-length / 2, -width / 2, 0))
    return {"solids": {"strip": mesh(design.cut(plate, *cuts))}, "holes": strip_holes()}
