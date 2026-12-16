"""Pin-hinge jewellery box with a captive 1.75 mm filament pin. Run: python hinge_box.py <out folder>."""
import json
import sys
from pathlib import Path

from build123d import Box, Cylinder, Plane, Polygon, Pos, Rot, export_stl, extrude

from print_engineer import fits
from print_engineer.design import Assembly, cut

OUT = Path(sys.argv[1])
GAP, GAP_SOURCE = fits.gap("rotate", "PLA")      # per side: pin in bore, lid knuckle in notch, knuckle ends
GLUE_GAP, _ = fits.gap("glue", "PLA")            # per side: plug in its counterbore
W, D, H = 80, 54, 40                             # box body, closed (x = hinge direction); the hinge adds ~7 behind, so ~60 deep overall
wall, floor_t, lid_t = 2.4, 2.4, 3.0
beam_wall = 1.5                                  # material behind/in front of the lid knuckle bowl
beam_drop = 9.0                                  # vertical face of the beam below the rim, then a 45 degree underside
FILAMENT_D = 1.75
R = 5.0                                          # knuckle outer radius
kb = 10.0                                        # width of each box end knuckle
blind = 2.0                                      # wall left at the closed (-x) end of the bore
plug_r, plug_len = 3.0, 3.0                      # glued end plug on the +x end
pin_play = 1.0                                   # total end play of the pin between blind end and plug

Hb = H - lid_t - GAP                             # box rim; hinge axis is at (y = D/2, z = Hb)
top = Hb + GAP + lid_t                           # top of lid (= H)
bore_r = FILAMENT_D / 2 + GAP
YA, ZA = D / 2, Hb                               # hinge axis; the beam sits behind the box's back face


def block(x0, x1, y0, y1, z0, z1):
    return Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2) * Box(x1 - x0, y1 - y0, z1 - z0)


def cyl_x(x0, x1, r):
    return Pos((x0 + x1) / 2, YA, ZA) * (Rot(0, 90, 0) * Cylinder(r, x1 - x0))


xl, xr = -W / 2, W / 2
# ---- box
box = cut(block(xl, xr, -D / 2, D / 2, 0, Hb),
          block(xl + wall, xr - wall, -D / 2 + wall, D / 2 - wall, floor_t, Hb + 1))
for x0, x1 in ((xl, xl + kb), (xr - kb, xr)):
    box = box + block(x0, x1, YA - R, YA + R, 0, Hb) + cyl_x(x0, x1, R)
y_f, y_b = YA - R - GAP - beam_wall, YA + R + GAP + beam_wall       # beam front and back faces
z_d = Hb - beam_drop
beam_pts = [(y_f, Hb), (y_b, Hb), (y_b, z_d), (D / 2, z_d - (y_b - D / 2)),
            (D / 2 - wall, z_d - (D / 2 - wall - y_f)), (y_f, z_d)]
bx0, bx1 = xl + kb - 0.05, xr - kb + 0.05
beam = extrude(Plane.YZ * Polygon(*beam_pts, align=None), bx1 - bx0)
beam = Pos(bx1, 0, 0) * beam
box = box + beam
box = cut(box,
          cyl_x(xl + kb, xr - kb, R + GAP),                       # bowl for the lid knuckle
          cyl_x(xl + blind, xr + 1, bore_r),                      # pin bore, blind at -x
          cyl_x(xr - plug_len, xr + 1, plug_r + GLUE_GAP))        # counterbore for the plug

# ---- lid
lid = block(xl, xr, -D / 2, D / 2, Hb + GAP, top)
knuckle = cyl_x(xl + kb + GAP, xr - kb - GAP, R) & block(xl, xr, YA - R - 1, YA + R + 1, ZA - R - 1, top)
lid = lid + knuckle
lid = cut(lid,
          cyl_x(xl - 1, xl + kb + GAP, R + GAP),
          cyl_x(xr - kb - GAP, xr + 1, R + GAP),
          cyl_x(xl + kb + GAP, xr - kb - GAP, bore_r))

# ---- plug (flush with the +x end) and pin (cut filament)
plug = cyl_x(xr - plug_len, xr, plug_r)
pin_x0 = xl + blind
pin_len = (xr - plug_len) - pin_x0 - pin_play
pin = cyl_x(pin_x0 + pin_play / 2, pin_x0 + pin_play / 2 + pin_len, FILAMENT_D / 2)

ACCURACY = 0.005      # STL mesh accuracy in mm (angular: 10x), not a fit gap
OUT.mkdir(parents=True, exist_ok=True)
for name, solid in (("box", box), ("lid", lid), ("plug", plug), ("pin", pin)):
    if not export_stl(solid, str(OUT / f"{name}.stl"), tolerance=ACCURACY, angular_tolerance=ACCURACY * 10):
        sys.exit(f"export failed: {name}.stl")

a = Assembly(fixed=["box.stl"], glued=[["plug.stl", "box.stl"]])
a.stock("pin.stl", diameter=FILAMENT_D)
a.part("box.stl", up=[0, 0, 1])
a.part("lid.stl", up=[0, 0, -1])
a.part("plug.stl", up=[1, 0, 0])
a.mate("pin.stl", "box.stl", "rotate", "PLA")
a.mate("pin.stl", "lid.stl", "rotate", "PLA")
a.mate("box.stl", "lid.stl", "rotate", "PLA")
a.mate("plug.stl", "box.stl", "glue", "PLA")
a.step(["box.stl"], down="-z")
a.step(["lid.stl"], down="-z")
a.step(["pin.stl"], down="-z")
a.step(["plug.stl"])
a.write(OUT)
(OUT / "print-engineer.json").write_text(json.dumps({"join": "glue", "around": []}, indent=1) + "\n")
print("pin length (cut filament):", round(pin_len, 2), "mm; gap", GAP, GAP_SOURCE)
