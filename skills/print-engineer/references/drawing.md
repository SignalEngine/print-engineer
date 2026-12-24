# Drawing parts for print-engineer

Use this when the user has an idea and no parts yet. You draw the parts in build123d (installed with print-engineer),
export one STL per part into one folder, then go to Step 0 of the skill. `check` and `printable` judge the result.

## 1. Ask (at most 3 questions)

Ask only what you cannot see. Skip a question the user already answered.

1. What does it do, and what load does it carry (held in a hand, hangs a bag, sits on a desk)?
2. What must it fit with? Ask for measured sizes in mm (a phone 75.2 wide, a desk edge 25 thick). Never guess a size
   of a bought part.
3. Which material, and how should the parts join (clips, melt-in threaded inserts, glue or screws)? Ask both in one
   AskUserQuestion: the join answer decides which joints you draw. Save it in `print-engineer.json` (Step 0 of the
   skill then skips its question). For inserts or screws, get the screw size, its length and the insert product too: the
   hole comes from `parts.screw_boss` or `parts.nut_trap`, never from you. Default PLA. PLA creeps under a load held for a long time and softens near 55 °C (a
   hot car, a sunny window): PETG suits that, but the fit table has no PETG rows yet (PLA for every kind, PETG-CF for
   `rotate` only), so a PETG gap raises `KeyError`: say so to the user.

## 2. Rules for the drawing

**Parameters on top.** Every size is a named variable at the top of the script, in mm. The user will ask for "the
same, 5 mm wider": that must be one edit.

**Axes.** XY is the bed, +z is up. Draw every part in its assembled position: the lid sits where it sits when the box
is closed. `print.json` says which way up each part prints; do not move a part to print it.

**Gaps come from the fit table, never from your head.**

```text
from print_engineer import fits
GAP, source = fits.gap("slide", "PLA")      # per side, mm; kinds: glue, slide, rotate, pivot-hold, print-in-place
```

A missing row raises `KeyError`: there is no proven gap for that pair. Say so to the user; do not type a number.

`fits.gap` reads the user's own fit file first (`PRINT_ENGINEER_FITS`, or `~/.config/print-engineer/fits.json`). Rows can
come from the user's printed calibration plate: `print-engineer calibrate plate DIR`, print `DIR/plate.stl`, fill in
`DIR/results.json`, `print-engineer calibrate record DIR/results.json`. The same `fits.gap(kind, material)` call then
returns their measured gap, so a drawing script needs no change.
`tests/test_no_typed_gaps.py` fails on a float literal on a line that names a gap or clearance.

**Joints come from the library.** When the job has a joint in `print_engineer.parts`, use it: it brings its own gap,
its `mates.json` rows and its `assembly.json` steps.

| Job | Module |
|---|---|
| a hinge or axle from a length of 1.75 filament | `pin` |
| a part that clicks in and stays | `catch` |
| line up two parts for gluing | `glue_key` |
| a part that turns and holds its angle | `pivot` (no `hinges` entry: its clicks read as a jam) |
| hold a bought part (a battery, a board) | `cradle` |
| route a cable through a part | `cable_channel` |
| a screw into a melt-in insert, or straight into plastic | `screw_boss` |
| a screw into a nut | `nut_trap` |

Each module has `build(params)`; read its docstring for the parameters. A plain groove, slot or socket is a shape, not
a library joint: draw it, and take its gap from `fits.gap(kind, material)`.

A dovetail has no proven gap in print-engineer. Raise it with the user and require a clearance established by a test
print before using one; never guess or type a gap into the design.

**One closed profile beats a union of boxes.** Booleans on faces that exactly touch are the main cause of broken
(non-manifold) meshes. Draw a cross-section as one closed polygon and extrude it. If two bodies must be joined, let
them overlap by 0.01 to 0.1 mm instead of sharing a face.

**Design for the way up it prints.**
- Overhangs: keep them within 45° of vertical (no flatter than 45° from the bed). A short flat ledge can print
  without supports too: the 1.5 mm groove roof in the example below does. `printable` is the judge.
- Bridges: at most 10 mm (`printable` fails longer spans).
- Walls: at least 0.8 mm (2 lines at a 0.4 nozzle; `printable` fails thinner). Use 1.6 mm or more for walls that carry
  load.
- Layer lines are the weak direction. A part that flexes (a clip arm, a catch) must flex along the layers: print it
  flat.
- Bottom edges: a chamfer (0.3 to 0.5 mm at 45°) beats a fillet; a fillet at the bed is a small overhang. The first
  layer spreads, and the chamfer hides it.
- A round hole on its side sags at the top: give it a teardrop or diamond top, only for a hole nothing turns in. A hole
  a pin turns in stays round (a teardrop lets the pin shift).
- A slot or hole that opens to the side in the print pose has a roof: that roof is an overhang. Open it to the top as
  printed. A lip that starts in air needs support at any slope.
- Text: cut it in (deboss) on top faces; it prints cleaner than raised text.

**On a Bambu A1:** the bed is 256 x 256 x 256 mm, and the printer has no enclosure: PLA, PETG and TPU print well;
ABS and ASA warp.

**build123d traps.**
- A selector can match nothing; `fillet` then raises "Fillets requires that edges be selected". Print `len(edges)`
  when unsure.
- `Locations` on a face uses that face's own frame: a hole "at (0, 0)" lands at the face centre.
- `Polygon` and `Box` are centred by default. Pass `align=None` to a `Polygon` to keep your coordinates.
- Curved parts: export with a fine mesh, or the measured gap is off by the facets:

```text
ACCURACY = 0.005      # STL mesh accuracy in mm (angular: 10x), not a fit gap
export_stl(part, "part.stl", tolerance=ACCURACY, angular_tolerance=ACCURACY * 10)
```

**Look at it.** A model can pass every mesh test with a hole in the wrong face. Render the parts (`"$PE" check` prints
a viewer link) and look before you hand off.

## 3. Export

One STL per part, all in one folder, all in the assembled position: `export_stl(part, "name.stl")`. A STEP copy keeps
the exact shape for later edits: `export_step(part, "name.step")` (optional; print-engineer reads only the STLs).

Then write the four JSON files (Step 1 of the skill says what each holds): `mates.json`, `assembly.json`,
`print.json` and `print-engineer.json`.

## 4. Worked example: a box with a sliding lid

A 40 x 60 x 24 mm box in PLA. The lid slides in two grooves along y and comes fully out at the front (-y), as in many
pencil boxes; the back wall closes the grooves and stops the lid. Run the blocks in order, in an empty folder, with the
print-engineer Python (`.venv/bin/python`).

Parameters and the gap:

```python
from build123d import Box, Plane, Polygon, Pos, export_stl, extrude

from print_engineer import fits
from print_engineer.design import Assembly, cut

GAP, GAP_SOURCE = fits.gap("slide", "PLA")   # per side
W, D, H = 40, 60, 24                         # outside size of the box
wall, floor_t = 3, 2
lid_t = 2.4                                  # lid thickness
reach = 1.2                                  # how far the lid goes into each side wall

lid_z = H - 2.5 - lid_t                      # underside of the lid
top = lid_z + lid_t                          # top of the lid
roof = top + GAP                             # flat groove roof: the lid's vertical play is GAP
shelf = lid_z - GAP                          # groove floor, and the top of the cut-down front wall
inner = W / 2 - wall                         # half the inside width
side = inner + reach + GAP                   # groove side wall
```

Two helpers: a box between two corners, and a closed cross-section in the XZ plane extruded along y.

```python
def block(x0, x1, y0, y1, z0, z1):
    return Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2) * Box(x1 - x0, y1 - y0, z1 - z0)


def along_y(y0, y1, points):
    """points are (x, z); Plane.XZ extrudes toward -y, so start at y1."""
    return Pos(0, y1, 0) * extrude(Plane.XZ * Polygon(*points, align=None), y1 - y0)
```

The box: the outside, minus the inside, minus the front wall above the groove floor, minus the grooves. Each groove
profile is one closed polygon with a flat roof one gap above the lid, so the lid's vertical play is exactly the gap.
The roof is a 1.5 mm flat ledge; the box prints upright without supports (`printable` says so).

```python
box = cut(block(-W / 2, W / 2, -D / 2, D / 2, 0, H),
          block(-inner, inner, -D / 2 + wall, D / 2 - wall, floor_t, H + 1),
          block(-inner, inner, -D / 2 - 1, -D / 2 + wall, shelf, H + 1),
          along_y(-D / 2 - 1, D / 2 - wall,
                  [(-side, shelf), (side, shelf), (side, roof), (-side, roof)]))
```

The lid: a plate one gap narrower than the grooves on each side and one gap short of the back wall.

```python
half = side - GAP
lid = block(-half, half, -D / 2, D / 2 - wall - GAP, lid_z, top)
```

Cut with `print_engineer.design.cut(body, *tools)` (build123d and manifold; not SolidCraft or OpenSCAD) and not with `-`: it
raises `cut N removed nothing` when a tool lands in empty space, so a missed cut stops the script. Use it for every cut.

Export both parts where they sit, then write the metadata files with `print_engineer.design.Assembly`. The lid slides fully out of the front: its `travel` is its
whole length, and `"removable": true` tells print-engineer that coming out along -y is the design. print-engineer still
checks that the lid stops against the back wall (+y). The lid prints upside down (`up` is -z), flat face on the bed.

```python
travel = round(lid.bounding_box().size.Y, 3)   # the lid's whole length: closed until it is out of the box
export_stl(box, "box.stl")
export_stl(lid, "lid.stl")

assembly = Assembly(fixed=["box.stl"], motion={"lid.stl": {
    "axis": "y", "travel": travel, "sign": -1, "removable": True,
}})
# A part that turns: Assembly(..., hinges={"flap.stl": {"on": "box.stl", "point": [x, y, z],
#                                      "axis": "x", "sign": -1, "limit": 100}})
assembly.part("box.stl", up=[0, 0, 1])
assembly.part("lid.stl", up=[0, 0, -1])
assembly.mate("box.stl", "lid.stl", "slide", "PLA")
assembly.step(["box.stl"], down="-z")
assembly.step(["lid.stl"])
assembly.write(".")
with open("print-engineer.json", "w", encoding="utf-8") as f:
    f.write('{"join": "glue"}\n')
```

The lid has no fixed joint, so the join style (`glue` here) only matters for parts that have one.

A design of one printed part (one solid body in one STL, and no other model file in the folder) has no joints: declare no `mate`, put the part in `fixed` and give it one `step` without
`down`. `check` then prints a NOTE that there is no fit to check. If the part must fit a real object (a desk edge, a
phone), say so to the user: print-engineer did not check that fit.

For a print-in-place design that needs no assembly, call `write(folder, include_assembly=False)` in a folder without
an existing `assembly.json`. Use that form for fit and printability checks. The `guide` command requires
explicit assembly steps. To set per-part infill for slice-sweep, pass `infill` to `part`. Use one writer per
output folder. Each file is replaced atomically.

Then, in that folder:

```text
"$PE" check .        # PASS box.stl~lid.stl slide/PLA ... exit 0
"$PE" printable .    # PASS: 2/2 parts printable (needs OrcaSlicer)
```

`tests/test_drawing_guide.py` runs these blocks and both commands on every test run, so this example stays true.

## A design around a real object

A real board, phone or motor is looked up, registered with `bought add` and placed in `assembly.json`; never guess its size.
Give it one keep-out for each plug, slot or button the user must reach:

```
print-engineer bought add <name> --size X Y Z --source datasheet --ref <url> --keepout "upper plug" 12 20 4.5 1 44 6.9
```

`--keepout NAME X Y Z OX OY OZ` (repeatable): X Y Z is the size, as big as the plug and long enough to go out through the
wall; OX OY OZ is the offset from the centre of the part's box to the centre of the keep-out, in the part's own frame. It
takes the part's source and ref. `check` fails a printed part that fills a keep-out. A placed bought part with no keep-out
gets the NOTE `nothing checks that its plugs and openings can be reached`. List each placed part in `around` in
`print-engineer.json` (`"around": ["bought:<name>"]`).

A bought part is one solid box, so a peg through its mounting hole fails as an overlap. Hold a board with ledges and
clips instead, and say so to the user. An object the user only gave a size for goes in `around` as
`{"what": "desk edge", "size_from": "user: 25 mm"}` and gets the NOTE `not checked: fit to desk edge (user: 25 mm)`.

## Design tactics (any build)

Each tactic says when to use it, how, and what proves it.

**Split a round part on its axis and pin it with dowels.** When: a rod, handle or tube that would need supports printed
whole. How: cut it in two along its axis so each half prints flat face down. Cut a socket into both flat faces and
print a separate dowel; no pegs stick out below either half. The socket gap is the table's glue gap. Proof: the script
below checks both halves sit flat on z = 0 with nothing below it; `check` judges each dowel as a glue mate in both
halves, and glue the top half to the dowels (`glued`), not to the bottom half: two flat faces have no gap to judge.

```python
import manifold3d as mf

from print_engineer import fits
from print_engineer.design import cut

GLUE, _ = fits.gap("glue", "PLA")            # per side, dowel in its socket
D, L = 17.0, 60.0                            # the rod: 17 across, 60 long, split along its axis
DOWEL_D, DOWEL_L, DEPTH = 6.0, 8.0, 4.5      # each socket is deeper than half the dowel
SPOTS = [-20.0, 20.0]                        # along the rod

rod = mf.Manifold.cylinder(L, D / 2, quality=96).rotate([0, 90, 0]).translate([-L / 2, 0, 0])
half = rod ^ mf.Manifold.cube([L + 2, D + 2, D]).translate([-L / 2 - 1, -D / 2 - 1, 0])   # flat face on z = 0
sockets = [mf.Manifold.cylinder(DEPTH, DOWEL_D / 2 + GLUE, quality=48).translate([x, 0, 0]) for x in SPOTS]
half = cut(half, *sockets)                   # one cut per socket: a socket that misses raises
dowel = mf.Manifold.cylinder(DOWEL_L, DOWEL_D / 2, quality=48)
# The two halves are the same part; the top one is turned over when it goes on.
for name, part in (("bottom half", half), ("top half", half)):
    assert part.bounding_box()[2] == 0.0, f"{name}: material below z = 0"
    assert part.slice(0.0).area() > 0.9 * D * L, f"{name}: the flat face is not on z = 0"
print("half", round(half.volume(), 1), "mm3, dowel", round(dowel.volume(), 1), "mm3, socket gap", GLUE)
```

**Draw a pocket from the part that goes in it.** When: an insert the design contains (a printed part, or a printed
dummy of a bought part) that is not a box: stepped, L-shaped, with a boss. How: `design.pocket(body, insert,
kind="slide", down="-z")` grows the insert by the table gap and sweeps it out along the way in, so the pocket has no
undercut. The sweep matters when a part wider than the opening must pass through (a foot under a shaft); the example's
insert is widest at the open side, so even a pocket with no sweep lets it in from the top. Proof: `examples/shaped-pocket/`
runs it through `check` (fit PASS at the table gap, FAIL at gap 0); `tests/test_pocket.py` cuts a wide foot through. A
bought part in the registry is still judged as its box, not its real shape.

**Try a moving linkage as points first.** When: parts that swing or slide together (a 4-bar, a gripper, a folding
arm). How: before any solid, compute the joint positions over the whole range of motion in a few lines. A position
that has no answer means the links cannot reach there. Proof: the script below runs every angle and checks that the
rocker length stays the same. This 4-bar has ground 50, crank 20, coupler 50, rocker 40: the shortest link plus the
longest (70) is less than the other two (90), so the crank turns all the way round.

```python
import math

ground, crank, coupler, rocker = 50.0, 20.0, 50.0, 40.0
pivot = (ground, 0.0)                         # rocker pivot; the crank pivot is at (0, 0)
print("angle x y")
for angle in range(0, 331, 30):
    bx, by = crank * math.cos(math.radians(angle)), crank * math.sin(math.radians(angle))
    dx, dy = pivot[0] - bx, pivot[1] - by
    span = math.hypot(dx, dy)                 # coupler and rocker must both reach across this
    along = (coupler ** 2 - rocker ** 2 + span ** 2) / (2 * span)
    side = coupler ** 2 - along ** 2
    assert side >= 0, f"the links cannot reach at {angle} degrees"
    cx = bx + (along * dx - math.sqrt(side) * dy) / span
    cy = by + (along * dy + math.sqrt(side) * dx) / span
    assert abs(math.hypot(cx - pivot[0], cy - pivot[1]) - rocker) < 1e-6
    print(f"{angle} {cx:.1f} {cy:.1f}")
```

**Stop a gap opening when the part flexes.** When: a slot, jaw or split ring that opens under load. How: tie the two
ends together with a brace that has locating pins, rather than making the plate thicker. Proof: `check` passes the
brace's mates, and a test print of the loaded joint does not open.

**Give more walls only to the parts that carry load.** When: one part takes the load and the rest do not. How: add
`"walls": N` (1 to 20) to that part's entry in `print.json`. `slice-sweep` slices it at those walls and `export` writes
them into the part's Orca project; parts without it keep the profile's own value. Parts that print as one job need the
same walls. Test-print the weakest joint first, then raise walls on the part that actually broke, not on every part.
Proof: the exported project's settings show the walls, and `slice-sweep` shows the extra grams.

**Choose a screw join, and let the library size its holes.** When: parts that must come apart, or a load along the screw.
How:

- Nut (`nut_trap`): high load, or many re-assemblies. The pocket size comes from the user's strip.
- Melt-in insert (`screw_boss`, method `insert`): repeated assembly in PLA, PETG or ABS, M2 to M5. Published hole sizes.
- Screw straight into plastic (`screw_boss`, method `self-tap`): few assemblies, and only after the strip.

The strip is `examples/fastener-strip`: the user prints it, tries their own screws, inserts and nuts, and gives you the number
that fits. Pass it as `hole_mm` or `pocket_mm`, with its source. Add the boss to the thread part, then cut `cutter` from that
part and `clearance_cutter` from the head part. Copy the `screw` mate, one per screw, and use one of the assembly lists.

Put an insert in with a soldering iron at the print temperature plus 10 to 20 °C: melt it in 90 % of the way, then press it
flush with something flat (CNC Kitchen).

Vibration: no Loctite 242/271 on plastic (stress cracking; Henkel 242 TDS, adhesivesmag); a nylon-insert nut is not a true
lock (BoltScience).

Proof: the script below checks the hole against the insert row; `examples/screwed-lid/` runs four of these through `check`.

```python
from print_engineer import screws
from print_engineer.parts import screw_boss

PRODUCT = "cnck-m3x5.7"
join = screw_boss.build({"head_part": "lid.stl", "thread_part": "box.stl", "material": "PLA", "size": "M3",
                         "method": "insert", "product": PRODUCT, "at": (0, 0, 25), "axis": "-z", "screw_length": 8,
                         "head_thickness": 3, "boss_height": 20})
hole, depth = screws.insert(PRODUCT)[:2]
assert abs(join["cutter"].extents[0] - hole) < 0.01, "the hole is not the insert row's"
assert abs(25 - join["cutter"].bounds[0][2] - depth) < 0.01, "the hole is not as deep as the insert needs"
print("screw mate", join["mates"][0]["size"], join["mates"][0]["product"], "hole", hole)
```

## 5. Hand off

You now have a folder of parts: go to Step 0 of the skill.

## Draw it in SolidCraft

Use this when the user chooses SolidCraft. Run the script in an empty SolidCraft output folder. It writes
`assembly.json`, `mates.json` and `print.json` through `print_engineer.design.Assembly`, plus
`print-engineer.json` for the join preference. Hand-written metadata remains supported for existing designs. For a
different design, declare its physical metadata explicitly.

From the print-engineer checkout, install the optional extra with `.venv/bin/python -m pip install -e '.[solidcraft]'`. Run the
script below with the print-engineer Python and the SolidCraft CLI available in that environment, passing the
SolidCraft folder as its required output directory. It saves the editable `design.sc`, exports `box.stl` and
`lid.stl` in their assembled positions, and writes the assembly metadata. Then run `check` and `printable` in that
folder as shown in the build123d example.

```text
import sys
import json
from pathlib import Path

import solidcraft
from print_engineer import fits
from print_engineer.design import Assembly

output_dir = Path(sys.argv[1]).resolve()
output_dir.mkdir(parents=True, exist_ok=True)

W, D, H = 40, 60, 24
wall, floor_t = 3, 2
lid_t, reach = 2.4, 1.2
lid_setback = 2.5
GAP, GAP_SOURCE = fits.gap("slide", "PLA")
parameters = {
    "W": (W, "mm"), "D": (D, "mm"), "H": (H, "mm"),
    "wall": (wall, "mm"), "floor_t": (floor_t, "mm"),
    "lid_t": (lid_t, "mm"), "reach": (reach, "mm"),
    "lid_setback": (lid_setback, "mm"), "GAP": (GAP, "mm"),
}

with solidcraft.headless(allow_paths=[str(output_dir)]) as design:
    for name, (value, unit) in parameters.items():
        design.call("parameters.add", name=name, expression=value, unit=unit)

    steps = [
        ("solid.box", dict(length="W", width="D", height="H", center=[0, 0, "H/2"], body_name="box")),
        ("solid.box", dict(length="W-2*wall", width="D-2*wall", height="H-floor_t+1",
                            center=[0, 0, "(floor_t+H+1)/2"], operation="cut", targets=["box"])),
        ("solid.box", dict(length="W-2*wall", width="wall+1", height="H+1-(H-lid_setback-lid_t-GAP)",
                            center=[0, "-D/2+(wall-1)/2", "(H+1+H-lid_setback-lid_t-GAP)/2"],
                            operation="cut", targets=["box"])),
        ("solid.box", dict(length="2*(W/2-wall+reach+GAP)", width="D+1-wall",
                            height="(H-lid_setback+GAP)-(H-lid_setback-lid_t-GAP)",
                            center=[0, "-(wall+1)/2", "(H-lid_setback+GAP+H-lid_setback-lid_t-GAP)/2"],
                            operation="cut", targets=["box"])),
        ("solid.box", dict(length="2*(W/2-wall+reach)", width="D-wall-GAP", height="lid_t",
                            center=[0, "-(wall+GAP)/2", "H-lid_setback-lid_t/2"], body_name="lid")),
    ]
    for command, parameters_for_step in steps:
        design.call(command, **parameters_for_step)

    design.call("file.save", path=str(output_dir / "design.sc"), format="container")
    for body, filename in (("box", "box.stl"), ("lid", "lid.stl")):
        design.call("file.export_stl", path=str(output_dir / filename), bodies=[body])

travel = round(D - wall - GAP, 3)
assembly = Assembly(fixed=["box.stl"], motion={"lid.stl": {
    "axis": "y", "travel": travel, "sign": -1, "removable": True,
}})
# A part that turns: Assembly(..., hinges={"flap.stl": {"on": "box.stl", "point": [x, y, z],
#                                      "axis": "x", "sign": -1, "limit": 100}})
assembly.part("box.stl", up=[0, 0, 1])
assembly.part("lid.stl", up=[0, 0, -1])
assembly.mate("box.stl", "lid.stl", "slide", "PLA")
assembly.step(["box.stl"], down="-z")
assembly.step(["lid.stl"])
assembly.write(output_dir)
with (output_dir / "print-engineer.json").open("w", encoding="utf-8") as metadata:
    json.dump({"join": "glue"}, metadata, indent=1)
    metadata.write("\n")
```

### Find a SolidCraft plugin for the project

Search the [SolidCraft Workshop](https://workshop.solidcraft.io/) and
[community plugin directory](https://tharje.github.io/solidcraft-plugins/) for the specific part or operation
before drawing it from scratch. Search for the mechanism too, such as a slider, hinge or belt drive. The listings
change. Open the candidate's publisher page and release notes to confirm what it makes, how it stays editable,
which SolidCraft versions it supports, and which permissions it requests. Check compatibility against the user's
SolidCraft version when known. If you cannot verify a match, say what you checked and continue with native modeling.

Suggest up to two useful matches. For each, say what it would save on this project and provide the publisher's
Workshop or release link so the user can choose whether to download it. Use an already installed plugin if the user
chooses it and it fits the job. Downloading and installing a new plugin is a separate choice. Export the result and
run the same print-engineer fit, hold, and printability checks that apply to other designs.
