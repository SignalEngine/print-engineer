"""A PLA box with a flat lid held by four M3 screws in melt-in inserts. parts.screw_boss gives the bosses, both holes and the mates.
Run: python design.py <out folder>. draw(out, ...) lets a test break one hole or drop the mates."""
import json
import sys
from pathlib import Path

import manifold3d as mf
import numpy as np
import trimesh

from print_engineer import screws
from print_engineer.design import Assembly, cut
from print_engineer.parts import screw_boss

W, D, H, WALL = 60, 40, 25, 2.5                  # box outside, open at the top
LID_T = 3
PRODUCT = "cnck-m3x5.7"
INSERT_OD = screws.insert(PRODUCT)[2]
INSET = WALL + screws.BOSS_WALL_MM + INSERT_OD / 2 + 0.5        # boss centre from the outside, boss 0.5 off both walls
CORNERS = [(sx * (W / 2 - INSET), sy * (D / 2 - INSET)) for sx in (-1, 1) for sy in (-1, 1)]


def solid(m):
    return mf.Manifold(mf.Mesh(np.asarray(m.vertices, np.float32), np.asarray(m.faces, np.uint32)))


def stl(solid, path):
    m = solid.to_mesh()
    trimesh.Trimesh(np.array(m.vert_properties)[:, :3], np.array(m.tri_verts)).export(path)


def block(x, y, z0, z1):
    return mf.Manifold.cube((x, y, z1 - z0)).translate((-x / 2, -y / 2, z0))


def join(x, y):
    return screw_boss.build({"head_part": "lid.stl", "thread_part": "box.stl", "material": "PLA", "size": "M3",
                             "method": "insert", "product": PRODUCT, "at": (x, y, H), "axis": "-z", "screw_length": 8,
                             "head_thickness": LID_T, "boss_height": H - WALL})


joins = [join(x, y) for x, y in CORNERS]
shell = block(W, D, 0, H) - block(W - 2 * WALL, D - 2 * WALL, WALL, H + 1)
for j in joins:
    shell += solid(j["solids"]["boss"])
plate = block(W, D, H, H + LID_T)


def draw(out, insert_cutters=None, lid_cutters=None, mates=True):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    insert_cutters = [solid(j["cutter"]) for j in joins] if insert_cutters is None else insert_cutters
    lid_cutters = [solid(j["clearance_cutter"]) for j in joins] if lid_cutters is None else lid_cutters
    stl(cut(shell, *insert_cutters) if insert_cutters else shell, out / "box.stl")
    stl(cut(plate, *lid_cutters), out / "lid.stl")
    a = Assembly(fixed=joins[0]["fixed"], covers=["lid.stl"])
    a.part("box.stl", up=[0, 0, 1])
    a.part("lid.stl", up=[0, 0, 1])
    a.mates += [row for j in joins for row in j["mates"]] if mates else []
    a.steps += joins[0]["assembly"]         # the four joins share one lid, so one assembly order
    a.write(out)
    (out / "print-engineer.json").write_text(json.dumps({"join": "insert", "around": []}, indent=1) + "\n")


if __name__ == "__main__":
    draw(sys.argv[1])
