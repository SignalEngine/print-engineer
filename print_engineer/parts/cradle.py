"""Board cradle: an open pocket for a bought part, trapped by the caller's cover (`over`), like pin. No lips, no snap.
Pocket = registry box + the `slide` PLA gap per side; the walls stop one gap above the board, where the cover sits.
The part's keep-out boxes (the XIAO USB plug) are cut out. The board drops in along -z; the cradle prints floor-down.
`over` is the id of the cover part. The caller models it and fixes it to the cradle."""
import manifold3d as mf

from print_engineer import bought, fits
from print_engineer.parts import mesh, settings


def build(params):
    p = settings({"part": None, "over": None, "wall": 1.6, "floor": 1.2, "folder": None}, params)
    part, over, wall, floor = p["part"], p["over"], p["wall"], p["floor"]
    if not (part and over) or over in ("board.stl", "cradle.stl"):
        raise ValueError("name the bought part and the cover part that goes on over it")
    registry, still = bought.load(p["folder"]), [0, 0, 0]
    bought.box(part, still, still, registry)                 # raises for an unknown or caliper-list part
    x, y, z = registry["parts"][part]["size"]
    at = [0, 0, floor + z / 2]
    gap = fits.gap("slide", "PLA")[0]
    top = floor + z + gap

    def block(half_x, half_y, z0, z1):
        return mf.Manifold.cube((2 * half_x, 2 * half_y, z1 - z0)).translate((-half_x, -half_y, z0))

    cutter = block(x / 2 + gap, y / 2 + gap, floor, top)
    for _, keep in bought.keepouts(part, at, still, registry):
        cutter += keep
    cradle = block(x / 2 + gap + wall, y / 2 + gap + wall, 0, top) - cutter
    board = f"bought:{part}"        # never a stand-in mesh: placed from the registry, so its keep-outs stay judged
    return {"solids": {"cradle": mesh(cradle)},
            "cutter": mesh(cutter),
            "mates": [{"a": board, "b": "cradle.stl", "kind": "slide", "material": "PLA"}],
            "assembly": [{"add": ["cradle.stl"], "down": "-z"}, {"add": [{"part": board, "pos": at, "rot": still}], "down": "-z"},
                         {"add": [over]}],
            "fixed": ["cradle.stl"], "glued": []}
