"""A stepped insert (body + leading boss, like a motor) in a shaped pocket of a printed holder, retained by a lid glued on with glue_key locators.
Run: python design.py <out folder>. draw(out, cutter) lets a test swap the pocket's cutter for a broken one."""
import json
import sys
from pathlib import Path

import manifold3d as mf
import numpy as np
import trimesh

from print_engineer import fits
from print_engineer.design import Assembly, cut, pocket
from print_engineer.parts import glue_key

GAP, GAP_SOURCE = fits.gap("slide", "PLA")      # per side, insert in its pocket
W, H = 40, 30                                    # holder block: 40 x 40 x 30
BODY_D, BODY_H = 24, 20                          # insert body (top)
BOSS_D, BOSS_H = 8, 6                            # insert boss (leads on the way in, -z)
LID_T = 3
PEGS = [(-15.0, -15.0), (15.0, -15.0), (15.0, 15.0)]    # clear of the pocket; three corners: the lid fits one way round
SEGMENTS = 96


def cylinder(d, z0, z1):
    return mf.Manifold.cylinder(z1 - z0, d / 2, quality=SEGMENTS).translate((0, 0, z0))


def solid(m, z):
    """A glue_key mesh (its glue face at z = 0) as a manifold with the glue face at z."""
    return mf.Manifold(mf.Mesh(np.asarray(m.vertices, np.float32), np.asarray(m.faces, np.uint32))).translate((0, 0, z))


def stl(solid, path):
    m = solid.to_mesh()
    trimesh.Trimesh(np.array(m.vert_properties)[:, :3], np.array(m.tri_verts)).export(path)


top = H - GAP                                    # insert top: its vertical play under the lid is one slide gap
block = mf.Manifold.cube((W, W, H)).translate((-W / 2, -W / 2, 0))
insert = cylinder(BODY_D, top - BODY_H, top) + cylinder(BOSS_D, top - BODY_H - BOSS_H, top - BODY_H)
key = glue_key.build({"plate": (W, W), "part_t": LID_T, "pegs": PEGS})
lid = solid(key["solids"]["part"], H)               # 40 x 40 x 3 plate, pegs below it into the holder top
sockets = solid(key["cutter"], H)


def draw(out, cutter=None):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    holder = pocket(block, insert, kind="slide", material="PLA", down="-z") if cutter is None else cut(block, cutter)
    holder = cut(holder, sockets)
    for name, solid in (("holder", holder), ("insert", insert), ("lid", lid)):
        stl(solid, out / f"{name}.stl")
    a = Assembly(fixed=["holder.stl"], glued=[["lid.stl", "holder.stl"]])
    a.part("holder.stl", up=[0, 0, 1])
    a.part("insert.stl", up=[0, 0, -1])
    a.part("lid.stl", up=[0, 0, -1])          # top face down, pegs up: no supports
    a.mate("insert.stl", "holder.stl", "slide", "PLA")
    a.mate("lid.stl", "holder.stl", "glue", "PLA")
    a.step(["holder.stl"], down="-z")
    a.step(["insert.stl"], down="-z")
    a.step(["lid.stl"])
    a.write(out)
    (out / "print-engineer.json").write_text(json.dumps({"join": "glue", "around": []}, indent=1) + "\n")


if __name__ == "__main__":
    draw(sys.argv[1])
    print("pocket gap", GAP, GAP_SOURCE)
