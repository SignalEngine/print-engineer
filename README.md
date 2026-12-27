# print-engineer
**[Website and live 3D demo →](https://signalengine.github.io/print-engineer/)**

Describe a part to Claude, or draw it in any CAD. print-engineer checks the parts fit, hold, move and print, then writes
the build guide.

Lid too tight? Clip falls out? Needs supports you did not expect? It finds out before you print.

![Five steps: a typed request, the drawn parts, a passing check, the box turned its best way up for printing, then the build guide pictures](docs/images/process.gif)

## What you get

- Checks fit at printed size, not CAD size, for every joint.
- Checks no part can slide or fall out, also with the covers off.
- Checks every part has a straight way in, in build order.
- A length of 1.75 mm filament cut for a pin is declared as `stock` in `assembly.json`: it is checked, held and swept, never printed.
- Finds the best way up for each part and counts real slicer supports. Parts that print joined (print-in-place, pivot-hold) are sliced and exported as one job.
- Gives you ready-made clips, pins and dovetails to add to your design.
- Writes an assembly guide with pictures and an animation, and opens a 3D viewer.

Strength is checked only for clip and tab bending.

## Try it in 60 seconds

Needs Python 3.12 or newer and git. `python3 --version` shows your Python; install commands for each system are
under [Install](#install). The 60 seconds start once those two are installed.

```
python3 --version
git clone https://github.com/SignalEngine/print-engineer
cd print-engineer
./install.sh
export PATH="$PWD/.venv/bin:$PATH"
bash examples/drawer-rattle/run.sh
```

You need Python 3.12 or newer. The `export` line lets `print-engineer` run from any folder.

`./install.sh` takes about 30 seconds. It makes `.venv` here and links the Claude Code skill into `~/.claude/skills/`.
It uses the `python3` on your PATH. Older `python3`? Install 3.12 (macOS: `brew install python@3.12`, untested;
Ubuntu: `sudo apt install python3.12 python3.12-venv`) and run `PYTHON=python3.12 ./install.sh`.

The first FAIL is on purpose: it is the broken drawer. The last lines are:

```
FAIL torso.stl~drawer.stl slide/PLA gap=0.3 tight=0.2 loose=0.791 limits=[0.05, 0.45] (FDM design rules: free sliding fit 0.25-0.3 per side) loosest along y - it moves more along y (0.691) than along x (0.3)
FAIL: 6/7 checks passed, 0/12 hold rows failed, 0/8 entry rows failed, 0/0 chains failed, 0/1 sweep rows failed
exit 1
== after
PASS: 7/7 checks passed, 0/12 hold rows failed, 0/8 entry rows failed, 0/0 chains failed, 0/1 sweep rows failed
exit 0
```

In the summary line, hold rows are pushes of 1 mm on each part that is not fixed: down at a middle build step, all six
directions at the last step and with covers off. Entry rows are one per part: it must slide in straight along
+-x, +-y or +-z past the parts placed before it. A part that goes in by a tilt or by two moves fails this check (known limit).
Chains are the stacked-play limits in `assembly.json`. Sweep rows are
the moving parts slid through their travel.

`gap` is the smallest CAD gap. `tight` and `loose` are the smallest and largest gap per side after printing: the
part's play each way (or the gap, if it is not trapped) minus and plus the printer error. `limits` is the allowed range.

If something fails: `.venv/bin/print-engineer doctor`

The checks take parts from any CAD tool, or Claude draws them for you. [Now try your own part](#use-it-on-your-design).

## Use it on your design

No parts yet? Ask Claude Code to draw them: the skill's
[Draw it](skills/print-engineer/SKILL.md#draw-it-when-there-are-no-parts-yet) step draws them in build123d with gaps
from the fit table, then checks them as below.

The fit and hold checks need only the install above. Supports, walls and best way up also need OrcaSlicer
(see [Install](#install)). The check takes about 5 seconds, plus your export time.

1. `./install.sh` already linked the skill into `~/.claude/skills/`. The skill finds the tool through that link; do not
   move or delete the clone folder.
2. Export one STL per part from your CAD into one folder. Keep every part in its assembled position: do not move parts
   to the origin. A lid laid out beside the box must be moved to its closed position before export.
   - OpenSCAD: one module per part and a `part` variable picks which one to draw. This is how the
     [openscad-box example](examples/openscad-box/box.scad) does it:
     ```
     part = "box";
     module box() { ... }
     module lid() { ... }
     if (part == "box") box(); else lid();
     ```
     Then `openscad --export-format binstl -D 'part="lid"' -o lid.stl box.scad`, once per part.
   - Fusion: export each body as STL without moving it (not tested here).
3. Open a new terminal in that folder. Set PATH with the clone's full path (in the clone, `echo "$PWD/.venv/bin"`
   prints it): `export PATH="/full/path/to/print-engineer/.venv/bin:$PATH"`. Set `ORCA_SLICER` again too, if you use
   it. Add both lines to your shell profile so you only do this once. Then start `claude`.
4. Type: "check my print assembly in this folder". Tell Claude the material (PLA, PETG-CF ...). The slicer checks
   assume a Bambu Lab A1 with generic PLA. For another printer tell Claude your printer, or run
   `print-engineer printable <folder> --printer "Prusa MK4"`.
5. The skill asks once: "How should the parts join: clips, melt-in threaded inserts, glue or screws?" This is how the
   parts that stay together join:
   - glue: they are glued. A lid that slides off is still fine: its own joint is a sliding one.
   - clips: they snap together.
   - melt-in threaded inserts or screws: each screw has its own `screw` mate, and `check` probes its holes. A joint with no
     `screw` mate is shown as a NOTE, not checked.
   - A snap-on lid: answer for the other parts; Claude sets the lid up as a snap joint. A snap joint gets a load check
     of its clip arm (length, thickness, width and how far it bends, parts modelled touching: strain from the Bayer cantilever
     formula against a sourced yield strain, else a test piece), not a gap row.
     `print-engineer probe` lists it as "bending check, no gap row".

   A lid that comes off? Answer for the parts that stay together; Claude sets the lid up as a sliding joint itself.
   Example: a box with a sliding lid. Answer "glue" (nothing else is fixed); the lid is a slide joint.
   Only a box and its lid, nothing else? Answer "glue". The answer never changes a PASS or FAIL; it only adds notes.
6. It writes the 4 files ([what they hold](#describing-your-own-assembly)) and prints the result.
   `print-engineer probe <folder>` reports what is already there and what each part can still move.
7. FAIL: fix the part in CAD, re-export, and ask Claude to check again. What to change:
   - fit: set the gap to the [fit table](#after-a-fail) value.
   - hold: the row says why (`free for at least 3 mm`, or `stops only after N mm at <part>`, and `held in: ...`). Add a part, glue or a catch that blocks the named direction. If a removable part cannot come out,
     clear the obstruction along its opening direction.
   - supports: `printable` prints `SUPPORT` lines (also `"support_spots"` in `printable.json`) that say where. Run
     `print-engineer orient <part.stl> --write`, or reshape the overhang there.
   - wall: make it thicker than the printed minimum.
   - no fit row: a line ending in `(no fit row for (slide, PETG))` (`probe` says "no fit row: print a test piece
     first") means the table has no measured gap for that joint and material yet. Print a small test piece of that
     joint at 2-3 gaps, keep the one that works, and add a row to your fit file (see "Your own fit rows" below) with
     that print as its source. For slide, rotate, press, dovetail and pivot-hold, `print-engineer calibrate plate DIR
     --material PETG` makes the test piece for you and `calibrate record` writes the row.
     `a1` is the rank for your own test print, on any printer.

   PASS: print it.
8. Want the build guide? Ask Claude for the assembly guide (the skill's Step 4 runs `print-engineer guide`; needs f3d
   and ffmpeg). Want to spin it in 3D? Run `print-engineer view <folder>` (needs the cad viewer).

By hand instead: write the [4 files](#describing-your-own-assembly) yourself, then run `print-engineer check <folder>`.

## How the checks work

### Fit at printed size

![A drawer with 0.791 mm of play fails, then the fixed drawer slides in and passes](docs/images/opener.gif)

You change the part in CAD; print-engineer checks it again. Play = how far the closed drawer can move.

![A box and its sliding lid cut across: the lid overlaps the wall and fails, then has a clear gap and passes](docs/images/fit.gif)

A sliding lid on a box (the openscad-box example). Every joint is measured with the printer's error added and removed.

Why: a clamp was loose in the hand while its CAD check passed. A 2.0 mm hole seized on a 1.75 mm filament pin; 2.3 mm turns.

#### After a FAIL

Change the gap in CAD to the fit table's value for that joint, re-export, and check again. print-engineer prints the
source of the value it checked against at the end of each line. It prints no suggested gap: use the table value.

| Joint | Material | Gap per side (mm) | Source |
|---|---|---|---|
| glue | PLA | 0.15 | design value: glued joins 0.15 per side |
| slide | PLA | 0.3 | FDM design rules: free sliding fit 0.25-0.3 per side |
| rotate | PLA | 0.3 | FDM mechanism rules: printed shaft in hole 0.25-0.3 per side |
| rotate | PETG-CF | 0.275 | maintainer test print 2026-12-03, Bambu Lab A1, 0.4 stainless, Generic PETG-CF @BBL A1: 2.3 hole turns on a 1.75 filament pin, 2.0 seized |
| pivot-hold | PLA | 0.2 | maintainer test print 2026-12-07 (strip v2), Bambu Lab A1, 0.4 stainless, Generic PLA @BBL A1: 0.20 and 0.25 pass, 0.30 fails; limits measured by slop on the strip meshes |
| print-in-place | PLA | 0.71 | measured from a proven print-in-place file (4 rings): 0.71-0.73; FDM mechanism rules: >= 0.4 |

Per side: a 0.30 mm slide gap makes the lid 0.60 mm narrower than its opening.

#### Where the numbers come from

- Gaps are per side. Rows are ranked: measured on a Bambu Lab A1 test print (`a1`), then measured from a proven
  file, then a published guide. The `a1` rows were measured on a Bambu Lab A1. The others are from published guides,
  not measured.
- Printed size is the CAD play (or gap) minus and plus the printer error, 0.1 mm per surface until you measure your
  holes. `calibrate record` reads your measured hole pairs at each coupon's pin size and saves the result as that
  row's `error_basis_mm`; a row without one (shipped or hand-written) keeps the 0.1 mm.
- Real printers vary by about that much again, so a borderline PASS can still print tight.
- A joint kind and material with no row is a FAIL, not a guess.
- Slicing defaults to a Bambu Lab A1 with generic PLA; `--printer` changes it. On another printer (a Prusa MK4, say)
  the published rows apply.

#### Still tight after printing?

The fit values are per-side gaps from the table. If a print still comes out tight, widen that joint's gap in CAD by
0.05 mm and reprint. There is no per-printer calibration setting yet.

### Nothing slides or falls out

![A pin lifts out of its hole when nothing holds it; with the part above glued on, it stays put](docs/images/hold.gif)

![A drawer unit goes together in four steps: torso, feet, lids, then the drawer slides in](docs/images/wayin.gif)

Every part is pushed in six directions, at the last step and with covers removed.
A part whose `motion` entry says `"removable": true` must be able to leave: it slides past its declared travel and on clear of the fixed body (a NOTE row; other moving parts in the way are not checked); it must stop within 1 mm in the closing direction.

Why: a test piece fell apart in the hand. Its parts were held only by the cover.

### Real slicer supports

![The lid shown in each of its six ways up with its support count; it ends on -z, 0 support blocks, the best way up](docs/images/supports.gif)

Each part is sliced by OrcaSlicer in each of its six ways up, and support blocks are counted.

Why: a bag holder printed with no supports turned to spaghetti. Its closed end was a 46 mm roof over a hollow tube.

Bought parts: a board, servo or plug has a size with a named source, and printed parts leave space for the plug.

### Best way to slice

![Bars showing print time for each way of slicing the box that passed, fastest first, with the chosen one in orange](docs/images/sweep.png)

`print-engineer slice-sweep <folder>` slices each part in up to 4 ways up: the `up` in `print.json`, then each of the
3 biggest flat faces turned down. Each way up is sliced with no supports, tree supports and normal supports. A row
without supports must also pass the `printable` rules. The winner has the least support material, then the shortest
print. The results go to `sweep.md` and `sweep.json`; `print.json` is not changed.

The openscad-box lid, with `print.json` set to `up [0, 0, 1]` (the wrong way):

```
USE THIS: flat face 1 down (2063.9 mm2), supports none, infill preset, 4.7 g, 0.25 h
```

Flat face 1 is the top of the lid, so the lid prints upside down (`up [0, 0, -1]`). `orient` picks the same way up.
`infill preset` means the process preset's own infill: the lid's `print.json` sets none (the A1 0.20 Standard preset uses 15 %).
The winner is then sliced again at 15, 25 and 40 % infill. For the lid that gives 4.7 g, 4.9 g and 5.2 g, and
0.25 h, 0.25 h and 0.26 h. You pick the infill. A winner with supports is only a proposal: approve the support first.

Export editable OrcaSlicer project plates after reviewing the selected settings:

```
print-engineer export <folder> [--printer "Prusa MK4"] [--orca /path/to/orca-slicer]
```

This writes one project per printed part to `<folder>/print-projects/plate-001.3mf`, and so on. It uses each part's
saved `sweep.json` winner (the profile label must match exactly), or `print.json` orientation/infill with supports off
when no sweep exists. Running export with a supported winner approves that support style for the generated editable
project; it does not slice G-code or send a print job. If the mesh, print settings, or custom preset changes, run `slice-sweep` again before
exporting. A project created by export is ready for inspection in OrcaSlicer, not a print authorization. Re-export moves the previous project set to a numbered `print-projects-previous-NNN` folder.

Run the whole post-drawing workflow with one command:

```
print-engineer finish <folder> [--printer "Prusa MK4"] [--orca /path/to/orca-slicer]
```

It runs check, look, printable, slice-sweep, export, guide and view in order, and stops at the first failed stage. Stage
markers describe the current run; files from an earlier run may still be there. `finish` needs `"around"` in `print-engineer.json`: `[]`, or the registered parts and sized objects the design sits around (exit 2 with one line otherwise; `check` alone does not need it). A passing `finish` ends with `LOOK: open <folder>/look.png`: open it before naming any feature of the design. Starting `finish` manually approves
the saved supported sweep winners for the generated editable projects. It exports G-code-free projects and sends no print job.
Finish needs assembly steps for the guide and viewer. Use one run per design folder, including standalone commands
that write its reports. Use separate design folders when running simultaneously.
Use the stages in `sweep.md` to review each part's selected supports before inspecting the projects in OrcaSlicer.

## Ready-made clips, pins and dovetails to add to your design

![Four ready-made parts, each in two pieces: clip, cable channel, glue key and pivot](docs/images/library.png)

The parts are Python functions in `print_engineer/parts/`, built with manifold3d. Each `build(params)` returns the
solids and the `mates.json` and `assembly.json` rows that check them. To export one as STL from any CAD workflow:

```
.venv/bin/python -c "from print_engineer.parts import catch; [m.export(f'{n}.stl') for n, m in catch.build({})['solids'].items()]"
```

`cradle`, `dovetail`, `nut_trap`, `pin` and `screw_boss` need parameters; their docstrings say which.

| Part | What it does |
|---|---|
| `cable_channel` | A U base and a lid whose side walls flex over the base ridges and hook under them. |
| `catch` | An H clip in a blind socket: pushed in, pulled out by hand. Hand-tested on a Bambu Lab A1. |
| `cradle` | An open pocket for a bought board, held in by your cover. The plug's space is cut out. Pass `"folder"` (the design folder) to find a part kept there. |
| `dovetail` | A sliding dovetail: slot in the base, tongue on the rail. You choose the gap; none is proven yet. |
| `glue_key` | Pegs and sockets that line up a glued joint, so the part only fits one way round. |
| `nut_trap` | A hex pocket for a nut and the screw's hole through both parts. You give the pocket size from your own test strip. |
| `pin` | A length of 1.75 mm filament as a pin, trapped by the parts on both ends. |
| `pivot` | A print-in-place cone pivot with 12 clicks that holds a pose. |
| `screw_boss` | A boss with a hole for a melt-in insert (published size) or a screw straight into plastic (your strip result), and the screw's hole through the other part. |

## Commands

| Command | What it does |
|---|---|
| `print-engineer check <folder>` | fit, hold, stack-up and motion |
| `print-engineer printable <folder>` | slices every part (needs OrcaSlicer) |
| `print-engineer orient <part.stl>` | ranks six ways up; `--write` saves the best |
| `print-engineer slice-sweep <folder>` | slices each part several ways up, with and without supports, then at 15, 25 and 40 % infill; writes `sweep.md` |
| `print-engineer export <folder> [--printer ...] [--orca ...]` | writes one editable OrcaSlicer 3MF project per printed part (needs OrcaSlicer) |
| `print-engineer finish <folder> [--printer ...] [--orca ...]` | runs all seven post-drawing stages; stops at the first failure |
| `print-engineer look <folder>` | writes `look.png`: the assembly and each printed part from several sides, one `LOOK row R column C` line per tile (needs f3d and ffmpeg) |
| `print-engineer cover <assembly> --target <target> --candidate <folder>` | compare prepared covers and save the best passing candidate to `<assembly>/cover-result/` |
| `print-engineer style <folder>` | restyles parts' outer skins from `style.json` and checks every fit feature stayed put; writes `<folder>/styled/` |
| `print-engineer guide <folder>` | writes assembly steps and an animation (needs f3d and ffmpeg) |
| `print-engineer calibrate plate DIR [--material PLA]` | writes the calibration plate: `DIR/frame`, `DIR/slider`, `DIR/peg`, `DIR/pivots` (each a folder `printable` can slice), `DIR/plate.stl` (one print, 236 x 236 mm) and a `DIR/results.json` to fill in |
| `print-engineer calibrate record DIR/results.json` | reads your answers and measurements and writes fit rows, hole pairs and slicer advice into your user fit file (the old file is kept as `fits.json.previous`) |
| `print-engineer choose [DIR] --problem KEY [--ratio N ...] [--need WORD]...` | ranks the sourced mechanisms for a problem (gear, hinge, latch, seal ...) from your numbers and needs; shows what would make the second pick win; refuses like `requirements` |
| `print-engineer probe <folder>` | reports meshes, joints and free directions |
| `print-engineer bought add <name> --size X Y Z --source {datasheet,step,caliper} --ref <text> [--keepout NAME X Y Z OX OY OZ] [--folder DIR]` | adds a sourced or measured part to your user registry, or with `--folder` to `DIR/bought-parts.json`, kept with the design and read by every check of that folder |
| `print-engineer view <folder>` | writes an animated `view.glb` and prints a viewer link |
| `print-engineer builds <folder> [--out DIR]` | writes a Claude 3D Builds project to `DIR/project/` (default `<folder>/3d-builds`): the parts in place, with hinges, slides and glue as joints. It checks nothing |
| `print-engineer doctor` | says which tools are installed |

The program is `.venv/bin/print-engineer`. Exit code 0 is a pass, 1 is a failed check, 2 is a setup or input problem, 3 is out of time.

Each part has 300 seconds for its print check, and each row of `slice-sweep` has the same (a row without supports has it twice: once to judge, once to weigh). When that runs out and nothing else is wrong, the result is `TIMEOUT` with exit code 3: it says nothing against the design. Export the part with a coarser mesh (`check` gives a note when it is far too fine), or give more time with `--time-limit SECONDS` (up to 1200) on `printable`, `orient`, `slice-sweep`, `export`, `finish` or `cover`. In `cover`, a candidate that runs out of time is an `error` row with that reason, and the exit code is 2.

Big or new requests need research before drawing: find five proven designs, choose from 2-3 approaches with the user, and record sourced part sizes and calculations. The skill's `references/research.md` has the steps and a project record template. Add a measured or documented bought part with `print-engineer bought add motor --size 20 10 5 --source datasheet --ref "<datasheet URL>"`; user parts are stored in your config folder and never change the shipped registry.

### Restyle a part and keep every fit

`print-engineer style <folder>` smooths or reshapes a part's outer skin, then proves the fit features did not move. Put a `style.json` in the folder:

```json
{"parts": {"torso.stl": {
   "skin_before": "style/torso.skin0.stl",
   "skin": "style/torso.skin.stl",
   "bed_z": 0.0,
   "ops": [["cut", "style/bay.stl"], ["add", "style/peg.stl"]],
   "keep": [[-20, 20, 5, 30, 59.5, 60.5]]}}}
```

To check a required feature such as a mounting socket, add `interfaces` to that part's entry in `style.json`.

```json
{
  "interfaces": {
    "Mounting socket": {
      "void": [[0, 0, 0.5], [0, 0, 2.5], [0, 0, 4.5]],
      "solid": [[-3, 0, 2.5], [3, 0, 2.5]],
      "margin_mm": 0.2
    }
  }
}
```

`void` points must be empty and `solid` points must lie in material. Read the
coordinates in millimetres from the assembled CAD or STL, using the same origin
and axes as the meshes in `style.json`. Sample the socket mouth, mid-depth and
inner reach, and put solid points beside the walls where practical. In this
example the points are at least 0.4 mm from the nearest surface and the required
margin is 0.2 mm. Set the margin below the smallest planned clearance at your
points. The check verifies the sampled locations and their clearance.

The command names the failed interface and mesh. If `original` fails in
`styled/style-report.json`, check the source mesh and the witness coordinates.
If only `styled` fails, inspect the proposed skin. The report gives the minimum
clearance for each group, with positive values on the required side of the
surface. On an interface failure, `styled/` contains the report and a copy of
the source STL for that part.

The part is rebuilt as the skin, cut flat at `bed_z`, then each op in order (`add` joins, `cut` removes; each op is the exact STL the part script used). Three checks run per part: the recipe (the unstyled `skin_before` must rebuild the part, or the op list does not describe it), fit drift (points on each op that lie deeper than 1 mm inside the skin must stay within 0.05 mm of the styled part) and `keep` boxes (surfaces the styling may not touch, within 0.05 mm). The result is written to `<folder>/styled/`, so `check`, `printable` and `look` run on it unchanged. The folder itself is not changed. Exit 0 means every part passed, 1 a check failed (`styled/` is still written so you can look at it), 2 an input problem.

Use `print_engineer.style_moves` in a CAD script to prepare a styled skin. This example rounds only the top edges of a block with its bed at Z = 0.

```python
from build123d import Solid
from print_engineer.style_moves import crown_top, round_edges

skin = Solid.make_box(20, 16, 5)
top_edges = [edge for edge in skin.edges() if edge.bounding_box().min.Z == 5]
rounded = round_edges(skin, top_edges, radius_mm=1)
crowned = crown_top(skin, center_xy=(10, 8), half_spans_mm=(6, 4), rise_mm=2)
```

Tessellate the chosen result in the original part frame and put its STL path in the recipe's `skin` field. On a real part, choose edges away from mating surfaces and place the crown on a flat top with material under its footprint.

For separate trim, position the manifold3d body and trim in the same frame and call `split_trim(body, trim, material="PLA", down="-z")`. Model any key as part of the trim before calling the helper. The returned body has a slide pocket sized from the material's fit table, and the trim keeps its seated position. Check retention in the assembly.

In `look --target`, `target.json` can also hold `"views": {"left": 0}` (a weight per view; the total is the weighted mean) and `"register": "xyz"` (scale each axis to the parts, not only the height).

To score colours from a concept image, crop the foreground in your image editor. Make the background and any areas you want to exclude transparent. Keep the outermost pixels of the object opaque on all four sides: the opaque area is stretched to the outline of the target, so an excluded top, base or side moves every other colour. Save it with hard edges (no antialiasing): the blended pixels of a soft edge can score as a third palette colour. Save an RGBA PNG inside the target folder, up to 4096 pixels per axis. Add a `projections` entry to your existing `target.json` for the view the image shows. This example maps the front view.

```json
{
  "projections": {"front": "concept/front.png"}
}
```

The view names are `front`, `back`, `left`, `right`, `top`, and `iso`. The command fits the image's foreground bounds to the target silhouette's bounds in that view. It counts pixels with alpha of at least 128 that land on the target and matches their colours to the nearest palette entry.

```sh
print-engineer look <assembly> --target <target>
```

Open `<assembly>/look-target/scores.json` for the per-view scores and `<assembly>/look-target/<view>.png` for the overlays. `colour_coverage` is the fraction of target silhouette pixels with usable image colour. `colour_pixels` counts those pixels by palette label. `colour n/a` means you supplied no concept image for that view. Its score uses silhouette and edge measurements only. With `projections`, a colour boundary counts as an edge only where the image has usable colour.

### Compare prepared covers

Stage each candidate as a sibling copy of the baseline folder. Change only the skins, ops and trim, and add a `style.json`. Every baseline part (styled or not) must stay as it is, with its `print.json` entry and `supports` rows, its `mates.json` rows and everything `assembly.json` says about it (pose, stock, motion, fixed, cover, flex, glue, chains). The same holds for cut stock, bought parts and any loose STL in the baseline folder (the motion check treats it as an obstacle). New parts that are joined to each other count together and may connect to only one baseline body, whatever the joint: parts are one body when the baseline joins them with `glued` rows, snaps or screws. The `motion` and `flex` rows of `assembly.json` must stay exactly as in the baseline: new parts cannot move or flex, so glue them to a part instead. New parts may not fix a baseline part in place. Keep recipe files out of generated folders such as `styled/`. You may add trim parts with their own mates, glue and steps, but no new mate or glue between two baseline parts. A `supports` row for trim that prints joined to a baseline part counts as a change to that part. Part names must be top-level file names. Label every printed part, trim included, in `target.json` `parts`.

The baseline folder needs an `interfaces.json` for every part a candidate restyles. It uses the same interface shape as `style.json`, one object per part. `{}` means the part has no openings to protect.

```json
{"part.stl": {"Mounting socket": {"void": [[0, 0, 2.5]], "solid": [[-3, 0, 2.5]], "margin_mm": 0.2}}}
```

```sh
print-engineer cover baseline --target reference --candidate rounded --candidate two-piece
```

The baseline must pass its own interfaces. Cover copies the baseline interfaces into each candidate's scratch `style.json` (the baseline wins on a shared name) and replaces its scratch `interfaces.json`, so the winner keeps them. Your folders are never changed. Each candidate then runs style, assembly check, printability and look. Every candidate is scored. The highest score that beats the baseline by at least 0.0001 wins; on a tie the first named wins.

Open `baseline/cover-result/report.json`: `baseline`, `candidates` (`name`, `stage`, `status`, `exit_code`, `reason`, `total`, `improvement`, `views`, `overlays`) and `selected`. `status` is `scored`, `failed` or `error`. A candidate that changed a baseline part is `failed` at stage `source`, with a `reason`. A trim part, restyled part, cut stock or bought part that reaches into another part's required opening is `failed` at stage `check`, with a `reason`. `failed` also covers a check that could not judge the part; the stage's own output says why. If a candidate wins, its checked project is in `baseline/cover-result/winner/`. Copy that folder out before you export or check it again: the next run replaces it, and refuses if it holds files that cover did not write.

Exit 0: the run finished (`selected` may be null). Exit 2: an input problem stopped the run before any stage, or a candidate had a stage error, a file it could not copy, or a malformed file: a JSON file that does not parse, or a mate without its `a`, `b`, `kind` and `material` names, or an `assembly.json` with unknown top-level keys, a list or object of the wrong kind (such as `"hinges": []`), no `steps` list, an empty `add`, a step item or `flex` row that names no part, or `down` missing from a step that is not last (or present on the last). Anything else `check` rejects, in `assembly.json` (other step keys, item forms, roles, motion, stock, chains, flex) or elsewhere, and any part whose shape fails, makes the candidate `failed`, not `error`, with `check`'s reason, the same exit 1 `check` gives on its own. Either way a bad candidate never wins. The report is still published in the second case; the winner too, unless copying it failed. Move your own files out of `cover-result/` before a re-run.

A candidate must also keep `requirements.json`, `print-engineer.json`, and the order (within each step too), grouping and `down` of the steps that add baseline parts. Limit: `ops` and `keep` in `style.json` are not compared: put every hole and slot that must survive in the baseline `interfaces.json`. `check` turns only the parts that `hinges` in `assembly.json` names: without that entry, a trim part that gets in the way of a turning arm, with no mate to it, is not found.

## Examples

Each folder has a broken design (`before`), a fixed one (`after`) and the exact output (`expected.txt`).
`from-a-request` is different: one design the skill drew from a typed request, with its print projects ([its README](examples/from-a-request/README.md)). `shaped-pocket` and `screwed-lid` are one design each, drawn by their `design.py`. `fastener-strip` is a test print.
Red marks the part that fails.

### A drawer that rattles

| Before | After |
|---|---|
| ![drawer, failing](docs/images/drawer-rattle-before.png) | ![drawer, passing](docs/images/drawer-rattle-after.png) |

The click pocket is too long, so the closed drawer has 0.79 mm of play. The limit is 0.45 mm.

```
== before
FAIL torso.stl~drawer.stl slide/PLA gap=0.3 tight=0.2 loose=0.791 limits=[0.05, 0.45] (FDM design rules: free sliding fit 0.25-0.3 per side) loosest along y - it moves more along y (0.691) than along x (0.3)
FAIL: 6/7 checks passed, 0/12 hold rows failed, 0/8 entry rows failed, 0/0 chains failed, 0/1 sweep rows failed
exit 1
== after
PASS: 7/7 checks passed, 0/12 hold rows failed, 0/8 entry rows failed, 0/0 chains failed, 0/1 sweep rows failed
exit 0
```

<details><summary>Full output</summary>

```
== before
FAIL torso.stl~drawer.stl slide/PLA gap=0.3 tight=0.2 loose=0.791 limits=[0.05, 0.45] (FDM design rules: free sliding fit 0.25-0.3 per side) loosest along y - it moves more along y (0.691) than along x (0.3)
PASS torso.stl~foot_r.stl glue/PLA gap=0.0 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
PASS torso.stl~foot_l.stl glue/PLA gap=0.0 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
PASS foot_r.stl~lid_r0.stl glue/PLA gap=0.15 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
PASS foot_r.stl~lid_r1.stl glue/PLA gap=0.15 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
PASS foot_l.stl~lid_l0.stl glue/PLA gap=0.15 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
PASS foot_l.stl~lid_l1.stl glue/PLA gap=0.15 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
NOTE entry step=4 drawer.stl goes in past its own stop: not checked
PASS sweep drawer.stl worst_at=1.25 depth=0.2 strain=0.18% limit=1.0%
NOTE fits: published (unmeasured) rows used: glue/PLA, slide/PLA; print the calibration plate (print-engineer calibrate plate DIR)
FAIL: 6/7 checks passed, 0/12 hold rows failed, 0/8 entry rows failed, 0/0 chains failed, 0/1 sweep rows failed
exit 1
== after
PASS torso.stl~drawer.stl slide/PLA gap=0.07 tight=0.141 loose=0.4 limits=[0.05, 0.45] (FDM design rules: free sliding fit 0.25-0.3 per side)
PASS torso.stl~foot_r.stl glue/PLA gap=0.0 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
PASS torso.stl~foot_l.stl glue/PLA gap=0.0 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
PASS foot_r.stl~lid_r0.stl glue/PLA gap=0.15 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
PASS foot_r.stl~lid_r1.stl glue/PLA gap=0.15 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
PASS foot_l.stl~lid_l0.stl glue/PLA gap=0.15 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
PASS foot_l.stl~lid_l1.stl glue/PLA gap=0.15 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
NOTE entry step=4 drawer.stl goes in past its own stop: not checked
PASS sweep drawer.stl worst_at=0.25 depth=0.2 strain=0.18% limit=1.0%
NOTE fits: published (unmeasured) rows used: glue/PLA, slide/PLA; print the calibration plate (print-engineer calibrate plate DIR)
PASS: 7/7 checks passed, 0/12 hold rows failed, 0/8 entry rows failed, 0/0 chains failed, 0/1 sweep rows failed
exit 0
```

</details>

### A pin with nothing trapping it

| Before | After |
|---|---|
| ![pin that can lift out](docs/images/falls-apart-before.png) | ![pin trapped by the part above](docs/images/falls-apart-after.png) |

The pin sits in a blind hole. Without the part glued on top, it falls out.

```
== before
FAIL hold step=2 pin.stl +z travel=None held_by=[] free for at least 3 mm
FAIL hold step=covers_off pin.stl +z travel=None held_by=[] free for at least 3 mm
FAIL: 1/1 checks passed, 2/12 hold rows failed, 0/0 chains failed, 0/0 sweep rows failed
exit 1
== after
PASS: 2/2 checks passed, 0/13 hold rows failed, 0/0 chains failed, 0/0 sweep rows failed
exit 0
```

<details><summary>Full output</summary>

```
== before
PASS pin.stl~base.stl rotate/PETG-CF gap=0.275 tight=0.175 loose=0.375 limits=[0.05, 0.45] (maintainer test print 2026-12-03, Bambu Lab A1, 0.4 stainless, Generic PETG-CF @BBL A1: 2.3 hole turns on a 1.75 filament pin, 2.0 seized)
FAIL hold step=2 pin.stl +z travel=None held_by=[] free for at least 3 mm
FAIL hold step=covers_off pin.stl +z travel=None held_by=[] free for at least 3 mm
FAIL: 1/1 checks passed, 2/12 hold rows failed, 0/2 entry rows failed, 0/0 chains failed, 0/0 sweep rows failed
exit 1
== after
PASS pin.stl~base.stl rotate/PETG-CF gap=0.275 tight=0.175 loose=0.375 limits=[0.05, 0.45] (maintainer test print 2026-12-03, Bambu Lab A1, 0.4 stainless, Generic PETG-CF @BBL A1: 2.3 hole turns on a 1.75 filament pin, 2.0 seized)
PASS part.stl~base.stl glue/PLA gap=0.0 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
NOTE fits: published (unmeasured) rows used: glue/PLA; print the calibration plate (print-engineer calibrate plate DIR)
PASS: 2/2 checks passed, 0/13 hold rows failed, 0/3 entry rows failed, 0/0 chains failed, 0/0 sweep rows failed
exit 0
```

</details>

### A sliding-lid box made in OpenSCAD

| Before | After |
|---|---|
| ![lid too tight](docs/images/openscad-box-before.png) | ![lid with the gap from the fit table](docs/images/openscad-box-after.png) |

The broken lid is 0.28 mm too wide on each side. The fixed lid uses the 0.3 mm sliding gap from the fit table.

```
== before
FAIL box.stl~lid.stl slide/PLA gap=0.0 tight=-0.08 loose=0.25 limits=[0.05, 0.45] (FDM design rules: free sliding fit 0.25-0.3 per side)
FAIL: 0/1 checks passed, 0/12 hold rows failed, 0/2 entry rows failed, 0/0 chains failed, 0/1 sweep rows failed
exit 1
== after
PASS: 1/1 checks passed, 0/12 hold rows failed, 0/2 entry rows failed, 0/0 chains failed, 0/1 sweep rows failed
exit 0
```

<details><summary>Full output, and the slicer checks</summary>

```
== before
FAIL box.stl~lid.stl slide/PLA gap=0.0 tight=-0.08 loose=0.25 limits=[0.05, 0.45] (FDM design rules: free sliding fit 0.25-0.3 per side)
NOTE entry step=2 lid.stl goes in past its own stop: not checked
PASS sweep lid.stl worst_at=None depth=None strain=None% limit=None%
NOTE fits: published (unmeasured) rows used: slide/PLA; print the calibration plate (print-engineer calibrate plate DIR)
FAIL: 0/1 checks passed, 0/12 hold rows failed, 0/2 entry rows failed, 0/0 chains failed, 0/1 sweep rows failed
exit 1
== after
PASS box.stl~lid.stl slide/PLA gap=0.198 tight=0.19 loose=0.39 limits=[0.05, 0.45] (FDM design rules: free sliding fit 0.25-0.3 per side)
NOTE entry step=2 lid.stl goes in past its own stop: not checked
PASS sweep lid.stl worst_at=None depth=None strain=None% limit=None%
NOTE fits: published (unmeasured) rows used: slide/PLA; print the calibration plate (print-engineer calibrate plate DIR)
PASS: 1/1 checks passed, 0/12 hold rows failed, 0/2 entry rows failed, 0/0 chains failed, 0/1 sweep rows failed
exit 0
```

With OrcaSlicer installed:

```
.venv/bin/print-engineer printable examples/openscad-box/after
```

```
printer: Bambu Lab A1 0.4 nozzle / 0.20mm Standard @BBL A1 / Generic PLA @BBL A1
PASS box.stl support_blocks=0 bed_contact=2400 mm2
PASS lid.stl support_blocks=0 bed_contact=2064 mm2
PASS wall box.stl thin=0 min=1.5 at [20.0, -4.35, 20.27] counted=19104 no_hit=0
PASS wall lid.stl thin=0 min=2.4 at [-17.52, -2.8, 19.1] counted=20000 no_hit=0
PASS: 2/2 parts printable
```

```
.venv/bin/print-engineer orient examples/openscad-box/after/lid.stl
```

```
printer: Bambu Lab A1 0.4 nozzle / 0.20mm Standard @BBL A1 / Generic PLA @BBL A1
up  result  support_blocks  bed_contact_mm2  height_mm
-z  PASS    0               2064             3.4
+y  PASS    0               87               56.7
+z  FAIL    4               24               3.4  bed contact 24 mm2 < 25 (default, revised after real prints); needs supports (4 tree / 4 bridges-free blocks)
-y  FAIL    28              87               56.7  needs supports (28 tree / 21 bridges-free blocks)
+x  FAIL    70              136              36.4  needs supports (70 tree / 51 bridges-free blocks)
-x  FAIL    70              136              36.4  needs supports (70 tree / 51 bridges-free blocks)
print.json: {"lid.stl": {"up": [0, 0, -1]}}
```

</details>

`--printer "Prusa MK4"` (a name from OrcaSlicer's catalog) or `--printer my-project.3mf` slices for your printer.
Without it the slice is for a Bambu Lab A1 with generic PLA.

### From a request to a print

A user typed "a pin hinge box with a captive pin", then answered the skill's questions. The skill drew the box, lid and glued plug in build123d, used a cut piece of filament as the pin, and passed `finish` on its third draft. The folder holds the request, the design code, the print projects for a Bambu Lab A1 and the assembly guide ([its README](examples/from-a-request/README.md)).

```
bash examples/from-a-request/run.sh
```
```
PASS pin.stl~box.stl rotate/PLA gap=0.3 tight=0.2 loose=0.4 limits=[0.05, 0.45] (FDM mechanism rules: printed shaft in hole 0.25-0.3 per side)
PASS pin.stl~lid.stl rotate/PLA gap=0.3 tight=0.2 loose=0.4 limits=[0.05, 0.45] (FDM mechanism rules: printed shaft in hole 0.25-0.3 per side)
PASS box.stl~lid.stl rotate/PLA gap=0.3 tight=0.2 loose=0.4 limits=[0.05, 0.45] (FDM mechanism rules: printed shaft in hole 0.25-0.3 per side)
PASS plug.stl~box.stl glue/PLA gap=0.0 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
NOTE fits: published (unmeasured) rows used: glue/PLA, rotate/PLA; print the calibration plate (print-engineer calibrate plate DIR)
PASS: 4/4 checks passed, 0/27 hold rows failed, 0/4 entry rows failed, 0/0 chains failed, 0/0 sweep rows failed
exit 0
```

### A stepped insert in a shaped pocket

A motor-like insert (a wide body over a small boss) sits in a pocket of a printed holder, and a lid glued on with `glue_key` pegs keeps it in. `design.pocket` cuts the pocket: the insert grown by the slide gap and swept out along its way in ([design.py](examples/shaped-pocket/design.py)).

```
bash examples/shaped-pocket/run.sh
```
```
PASS insert.stl~holder.stl slide/PLA gap=0.3 tight=0.2 loose=0.4 limits=[0.05, 0.45] (FDM design rules: free sliding fit 0.25-0.3 per side)
PASS lid.stl~holder.stl glue/PLA gap=0.0 tight=0.05 loose=0.25 limits=[0.0, 0.3] (design value: glued joins 0.15 per side)
NOTE fits: published (unmeasured) rows used: glue/PLA, slide/PLA; print the calibration plate (print-engineer calibrate plate DIR)
PASS: 2/2 checks passed, 0/13 hold rows failed, 0/3 entry rows failed, 0/0 chains failed, 0/0 sweep rows failed
exit 0
```

### A lid held by four screws

A 60 x 40 x 25 mm PLA box with a flat lid. Four M3 x 8 screws go into melt-in inserts, each in its own boss. `screw_boss` draws the bosses and both holes ([design.py](examples/screwed-lid/design.py)). Each screw gives the same `PASS` line; the two `NOTE` lines say what was not proven.

```
bash examples/screwed-lid/run.sh
```
```
PASS lid.stl~box.stl screw/PLA gap=None tight=None loose=None limits=[None, None] (insert hole 4 mm (CNC Kitchen dimensions via Qidi guide (URL not recorded) [secondary relay]), clearance hole 3.4 mm)
PASS lid.stl~box.stl screw/PLA gap=None tight=None loose=None limits=[None, None] (insert hole 4 mm (CNC Kitchen dimensions via Qidi guide (URL not recorded) [secondary relay]), clearance hole 3.4 mm)
PASS lid.stl~box.stl screw/PLA gap=None tight=None loose=None limits=[None, None] (insert hole 4 mm (CNC Kitchen dimensions via Qidi guide (URL not recorded) [secondary relay]), clearance hole 3.4 mm)
PASS lid.stl~box.stl screw/PLA gap=None tight=None loose=None limits=[None, None] (insert hole 4 mm (CNC Kitchen dimensions via Qidi guide (URL not recorded) [secondary relay]), clearance hole 3.4 mm)
NOTE hole sizes are published, not measured on your printer: print examples/fastener-strip
NOTE screw lid.stl~box.stl pull-out not checked: no load given
PASS: 4/4 checks passed, 0/0 hold rows failed, 0/2 entry rows failed, 0/0 chains failed, 0/0 sweep rows failed
exit 0
```

### A test strip for screws, inserts and nuts

`examples/fastener-strip/strip.stl` is a plate with 24 numbered M3 holes. Print it flat, as it is, and try your own hardware. Numbers 1 to 5 are insert holes (4.0 to 4.4 mm), 6 to 8 are holes for a screw straight into plastic (1.8, 2.4 and 2.791 mm), 9 to 11 are clearance holes (3.2, 3.4 and 3.6 mm) and 12 to 24 are nut pockets (5.45 to 6.0 mm across the flats). `python design.py` prints the full list. Give Claude the sizes that fit. `bash examples/fastener-strip/run.sh` checks that it prints (needs OrcaSlicer).

## Install

### Minimum

```
python3 --version
git clone https://github.com/SignalEngine/print-engineer
cd print-engineer
./install.sh               # or PYTHON=python3.12 ./install.sh
```

To use it on your own design with Claude: [Claude Code](https://docs.claude.com/en/docs/claude-code/setup), installed
and logged in. Not needed for the examples or the by-hand path.

Python 3.12 or newer and git, then `./install.sh`. It makes `.venv`, installs the checks into it, and links the Claude
Code skill into `~/.claude/skills/`. It also installs embreex: a fast ray library for the wall-thickness check,
installed by `./install.sh`.

### Recommended: OrcaSlicer

Without OrcaSlicer you do not get: the support check, the wall-thickness check, the best way up and the best way to
slice (`printable`, `orient` and `slice-sweep`). `check` still works.

Get it from the [OrcaSlicer releases](https://github.com/SoftFever/OrcaSlicer/releases). print-engineer finds
`orca-slicer` on your PATH, else the macOS app in `/Applications`. Otherwise (a Linux AppImage, say)
`export ORCA_SLICER=/path/to/orca-slicer`. `print-engineer doctor` confirms it.

**OrcaSlicer 2.5.0 and newer** pack their printer profiles into `.opc` files, which print-engineer cannot read. Get the
open files of the same version once (about 120 MB; change `v2.5.4` to yours), and keep `ORCA_PROFILES` set:

```bash
git clone --depth 1 --branch v2.5.4 --filter=blob:none --sparse https://github.com/OrcaSlicer/OrcaSlicer.git ~/orca-profiles
git -C ~/orca-profiles sparse-checkout set resources/profiles
export ORCA_PROFILES=~/orca-profiles/resources/profiles
```

### Extras

- f3d and ffmpeg: the pictures and the animation of the assembly guide.
- The cad viewer from [text-to-cad](https://github.com/earthtojake/text-to-cad#-quickstart): optional; the checks do
  not need it. It opens in your browser; for a phone see
  [Running on a server with no screen](#running-on-a-server-with-no-screen).
- OpenSCAD: only to re-export the openscad-box example.

`./install.sh --check` and `print-engineer doctor` print one line per row.

<details><summary>Every tool, with the command for each system</summary>

| Tool | Needed? | For | Linux | macOS | Windows | If it is missing |
|---|---|---|---|---|---|---|
| Python 3.12 and packages | required | runs everything: trimesh, manifold3d, numpy, scipy, shapely, build123d, networkx, rtree, lxml, listed in `pyproject.toml`; Pillow (PIL, for `look --target` and docs/make_images.py) | `sudo apt install python3.12 python3.12-venv git`, then `./install.sh` | `brew install python@3.12`, then `./install.sh` | `winget install Python.Python.3.12`, then `./install.sh` in WSL | nothing runs |
| Claude Code | optional | using it on your own design with Claude | [setup](https://docs.claude.com/en/docs/claude-code/setup) | [setup](https://docs.claude.com/en/docs/claude-code/setup) | [setup](https://docs.claude.com/en/docs/claude-code/setup) | the examples and the by-hand commands still work |
| embreex | required | the wall thickness check | installed by `./install.sh` | installed by `./install.sh` | installed by `./install.sh` | every wall thickness row FAILs |
| OrcaSlicer | optional | `printable`, `orient` and `slice-sweep` | [releases](https://github.com/SoftFever/OrcaSlicer/releases) | [releases](https://github.com/SoftFever/OrcaSlicer/releases) (paths untested) | [releases](https://github.com/SoftFever/OrcaSlicer/releases) | slice-sweep, printable and orient exit 2; check still works |
| xvfb-run | optional | a hidden screen for slicing and pictures on a server | `sudo apt install xvfb` | not needed | not needed | on a Linux server without a screen, slicing and guide pictures fail |
| f3d | optional | pictures for the guide | `sudo apt install f3d` | `brew install f3d` | [f3d.app](https://f3d.app) | guide exits 2 |
| ffmpeg | optional | the guide animation | `sudo apt install ffmpeg` | `brew install ffmpeg` | `winget install Gyan.FFmpeg` | guide exits 2 |
| OpenSCAD | optional | re-exporting the openscad-box example | `sudo apt install openscad` | `brew install --cask openscad` | [openscad.org](https://openscad.org/downloads.html) | only the openscad-box example cannot be re-exported |
| cad viewer | optional | the animated viewer: the `cad` program of [text-to-cad](https://github.com/earthtojake/text-to-cad); `view` runs `cad server start` | follow the text-to-cad README | follow the text-to-cad README | follow the text-to-cad README | check prints VIEW skipped; view writes view.glb and exits 2 |
| remote viewing | optional | opening the viewer link on a phone | see [Running on a server with no screen](#running-on-a-server-with-no-screen) | see [Running on a server with no screen](#running-on-a-server-with-no-screen) | see [Running on a server with no screen](#running-on-a-server-with-no-screen) | the viewer link opens on this machine only |

</details>

### For contributors

The tests also validate the viewer file:

| Tool | Needed? | For | Linux | macOS | Windows | If it is missing |
|---|---|---|---|---|---|---|
| Node.js | tests only | runs the viewer file validator | `sudo apt install nodejs npm` | `brew install node` | `winget install OpenJS.NodeJS` | the viewer file validation tests are skipped |
| gltf-validator | tests only | validates `view.glb` | `npm i --prefix ~/.cache/gltf-validator gltf-validator` | `npm i --prefix ~/.cache/gltf-validator gltf-validator` | `npm i --prefix ~/.cache/gltf-validator gltf-validator` | the viewer file validation tests are skipped |

### Environment variables

| Variable | Default | What it does |
|---|---|---|
| `ORCA_SLICER` | `orca-slicer` on PATH, then the macOS app | the OrcaSlicer program (`--orca` sets it) |
| `ORCA_PROFILES` | `resources/profiles` next to the program | OrcaSlicer printer profiles |
| `CAD_BIN` | `cad` | the viewer program |
| `VIEWER_PUBLIC_URL` | unset | replaces the scheme, host and port of the viewer link |
| `ENG_VIEW` | on | `0` stops `check` from writing `view.glb` and printing a link |
| `GLTF_VALIDATOR_DIR` | `~/.cache/gltf-validator` | where the validator is installed |
| `DISPLAY` | set by your desktop | without it on Linux, pictures run under `xvfb-run` |
| `PE` | `.venv/bin/print-engineer` | the program the example `run.sh` scripts call |
| `PYTHON` | `python3` | the Python `install.sh` checks and makes `.venv` with |
| `XDG_CONFIG_HOME` | `~/.config` | the base config folder for the user bought-part registry |
| `PRINT_ENGINEER_FITS` | unset | overrides the user fit file path (default `$XDG_CONFIG_HOME/print-engineer/fits.json`); a wrong file stops every command that reads it with exit 2 |
| `PRINT_ENGINEER_BOUGHT` | unset | overrides the user bought-part registry file path, mainly for tests |

Flatpak OrcaSlicer is not supported.

## Assembly guide

`print-engineer guide <folder>` writes `guide/guide.md`, one picture per step, `assembly.gif` and `assembly.mp4`.
This is the drawer example ([its guide](examples/drawer-rattle/after/guide/guide.md)):

![The drawer being assembled](examples/drawer-rattle/after/guide/assembly.gif)

A part goes in the opposite way to a direction it can leave by. A part with a `motion` entry slides in along that axis,
from the end of its travel. A flexing tab is not animated: the drawer's click is not shown.
A step in `assembly.json` may add `"tools"`, `"consumables"` (lists of text) and `"note"` (text).

## Describing your own assembly

Make one folder with an STL per part. Export every part in the same, assembled position. Add four small files.

`mates.json`: the pairs that touch.

```json
[{"a": "box.stl", "b": "lid.stl", "kind": "slide", "material": "PLA"}]
```

`kind` is `glue`, `slide`, `rotate`, `pivot-hold`, `print-in-place`, `snap` or `screw`. `parts.screw_boss` and `parts.nut_trap` write the `screw` rows for you: one per screw, with its size, method, place and length.

`assembly.json`: the build order. Each step except the last says which way is down.

```json
{"steps": [{"add": ["box.stl"], "down": "-z"}, {"add": ["lid.stl"]}],
 "fixed": ["box.stl"],
 "motion": {"lid.stl": {"axis": "y", "travel": 45, "sign": -1}}}
```

`glued` lists pairs that are glued, `covers` lists parts that come off, `chains` limits stacked play.
`hinges` names the parts that turn:

```json
"hinges": {"lid.stl": {"on": "body.stl", "point": [0, 68, 7], "axis": "x", "sign": -1, "limit": 100}}
```

`on` is the part it turns on. `point` is a place on the hinge line and `axis` is its direction: `x`, `y` or `z`. `limit`
is the opening in degrees, from the closed position you exported. `sign` is 1 or -1 (default 1). It sets which way the
part opens. `check` turns the part, and everything glued or screwed to it, through that range.
The hinge itself must hold the lid: `check` gives a note when only a clip does (`step=lid_open`).
A pin pressed into both sides also gets a note. A clipped, pressed-on or print-in-place part is not turned with it and gets a note. A screw on the hinge line (within 0.1 mm) between the part and its `on` part, or
parts glued, screwed or clipped to them, is read as the pivot. A screw anywhere else between them holds the hinge shut, so `check` fails.
A bracket held only by a screw on the hinge line could turn too, so `check` refuses it: glue it, or add a screw off the line.
A part with a glue mate to the turning part also needs its `glued` row, or `check` fails.
It also fails when a sliding part is clipped to a part that turns. Do not give the ready-made `pivot` a `hinges` entry: its
clicks press into each other as it turns, and `check` reads that as a jam. A `flex` entry that a hinge
bends needs its `bend_axis`: `x`, `y` or `z`, the way it bends.

If your AI session has Claude's 3D Builds artifact type (not every account does), `print-engineer builds <folder>`
writes the design as a project for it. A mate that fails `check` gets a note, and joins nothing there unless `glued` lists the pair. A second run
replaces the project only if you have not changed its files.
A bought part is placed like this:

```json
{"add": [{"part": "bought:sg90", "pos": [0, 0, 10], "rot": [0, 0, 90]}], "down": "-z"}
```

`print.json`: which direction of each part points up on the printer bed.

```json
{"parts": {"box.stl": {"up": [0, 0, 1]}, "lid.stl": {"up": [0, 0, -1]}}}
```

`print-engineer.json`: how your parts join. The skill asks this once.

```json
{"join": "glue"}
```

`clip`, `insert`, `glue` or `screw`. One joint may differ: add `"join"` and `"why"` to its row in `mates.json`.

## Running on a server with no screen

On a Linux server without a screen, slicing and guide pictures run under `xvfb-run` (`sudo apt install xvfb`).
print-engineer uses it by itself when `DISPLAY` is not set.

### Viewing from your phone

`print-engineer view <folder>` prints a link that opens on the same machine. To open it elsewhere:

1. Run the relay. Use the host and port of the printed link for `--viewer`.
   `python3 tools/viewer_relay.py --listen 127.0.0.1:3246 --viewer 127.0.0.1:3245`
2. Share the relay on your private network with [Tailscale](https://tailscale.com/download):
   `tailscale serve --bg --https=8449 http://127.0.0.1:3246`
3. Set `VIEWER_PUBLIC_URL=https://<your-machine>.<your-tailnet>.ts.net:8449`.

Security: the viewer normally refuses other host names, and the relay removes that check. After that, the long code in
the link is the only lock. Keep it on a private network. Do not put it on the open internet.

## Known limits

- A part is put in along x, y or z only. A part that goes in by flexing a snap gets a note, not a check. A design can
  pass `check` and still need a twist or a tilt to assemble.
- The `"why"` of a joint that differs from the saved style is asked for, but not enforced.
- Screws: insert holes are published sizes for CNC Kitchen products only (M2 to M5), not measured on your printer. Nut pockets
  and screws straight into plastic need your own result from `examples/fastener-strip`.
- The pull-out numbers come from one set of M3 tests in PLA (two pulls each), divided by 4. Any other screw load gets a note:
  test piece required.
- A screw is not drawn as a solid, so nothing checks that it fits past other parts, and one screw counts as fully holding:
  no check stops a part turning about it.
- The fit table is small: mostly PLA. A missing joint and material pair is a FAIL, not a guess.
- Parts are pushed along x, y and z, not along diagonals.
- A part that only a closed lid stops, such as a drawer behind a door, is not judged with the lid open.
- A lid with no hinge whose clip is drawn with a real hook passes: the closed hook blocks the test push.
- One hinge turns at a time, with everything else closed. The friction of the hinge pin is not judged.
- The viewer does not show a hinge turning. A hinge cannot sit on another moving part.
- Load checks (snap, beam, pin, buckling, torsion, gear, bush, creep) are computed only against a sourced allowable or your own coupon result, else they name the test piece. Sweep flex boxes (`sweep.py`) still use a rule-of-thumb bending strain.
- `choose`: the ranking is research order plus matched needs, not an engineering optimum; it does no load maths; 19 mechanisms with no source are listed as NO-SOURCE, not ranked.
- The bought-part list holds seven parts, and only one has a plug keep-out.
- Slicer results can change with the OrcaSlicer version.
- `slice-sweep` rounds support material to 0.5 g before it ranks rows, so a row with 0.2 g of support can tie a row
  with none and win on time.
- `slice-sweep` slices some things twice (the winner's own infill, and a no-support slice for each supports row).
  That adds about 30 to 50 % to its run time.
- `slice-sweep` is tested on Linux only; on macOS it is untested.
- `slice-sweep` runs several slices at once. On machines with 64 or more cores a slice can rarely fail to get a
  virtual display, and that row FAILs. Re-run.
- Linux is tested. The macOS OrcaSlicer paths are written but untested. Windows is untested.
- The printer error is 0.1 mm per surface until you record measured hole pairs (`print-engineer calibrate record`).
- One user fit file is one printer setup. Point `PRINT_ENGINEER_FITS` at another file for another printer.
- Fit rows today: PLA (glue, slide, rotate, pivot-hold, print-in-place) and PETG-CF rotate. Of these, PLA pivot-hold,
  PLA print-in-place and PETG-CF rotate are measured; the others are from published guides. Other materials need a
  test piece first.

## Licence

[PolyForm Noncommercial 1.0.0](LICENSE). In plain words: you may use, change and share this for any
non-commercial purpose. You may not use it to make money. The licence file is what counts.

## Credits

Built on [OrcaSlicer](https://github.com/SoftFever/OrcaSlicer), [trimesh](https://github.com/mikedh/trimesh),
[manifold3d](https://github.com/elalish/manifold), [build123d](https://github.com/gumyr/build123d),
[f3d](https://f3d.app), [ffmpeg](https://ffmpeg.org) and the [text-to-cad](https://github.com/earthtojake/text-to-cad)
viewer.

## Your own fit rows

The shipped rows are in `print_engineer/references/fit-rows.json`. Your own rows live in a user file,
`~/.config/print-engineer/fits.json` (or `$XDG_CONFIG_HOME/print-engineer/fits.json`, or the path in
`PRINT_ENGINEER_FITS`). A user row replaces the shipped row with the same kind, material and size; a user row for a new
kind adds one. The file looks like:

```json
{"version": 1,
 "rows": [{"kind": "slide", "material": "PETG", "gap": 0.30, "loose_limit": 0.45, "tight_min": 0.10, "moving": true,
           "source": "my test piece 2026-12-10: 0.30 slides, 0.20 jams", "rank": "a1"}],
 "holes": [{"material": "PLA", "nominal_mm": 2, "measured_mm": 1.74, "source": "drill shanks"}],
 "slicer": []}
```

A wrong file (bad JSON, duplicate row, blank source, gap over 3 mm, unknown rank, a row whose own gap plus the hole
error is within 0.04 mm of its loose limit, a mate row without `loose_limit`, a row without `gap` or `size`) stops the command with exit 2 and one line naming the row.

To measure instead of guess: `print-engineer calibrate plate DIR --material PLA`, print `DIR/plate.stl`, answer one word
per gap in `DIR/results.json`, then `print-engineer calibrate record DIR/results.json`. `check` ends with a NOTE
naming every published (unmeasured) row it used until you have recorded your own.
