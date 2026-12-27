---
name: print-engineer
description: Check fit, motion, retention, supports, and appearance before printing 3D assemblies. Use before printing an assembly; when printed parts rattle, jam, fall apart or need supports; when restyling an existing part's cover.
---

Written for print-engineer 0.7.4. Use before printing a 3D-printed assembly, or when printed parts rattle, jam, fall apart or need supports: checks fit at printed size, what holds each part, motion, and real slicer supports.

# print-engineer

The program is `.venv/bin/print-engineer` in the folder this skill is linked from:

    PE="$(dirname "$(dirname "$(readlink -f ~/.claude/skills/print-engineer)")")/.venv/bin/print-engineer"

Installed as a plugin instead? The folder is two levels above this file. If there is no `.venv`, run its `install.sh`.

## Draw it (when there are no parts yet)

The user has an idea, not STL files. Read `references/drawing.md` (next to this file) first: its rules and a worked
example.

1. Ask at most 3 questions with AskUserQuestion: what it does and what load it carries; what it must fit with, with
   measured sizes in mm; which material (default PLA) and how the parts join (clips, melt-in threaded inserts,
   glue or screws), asked together in one question. Save the join answer in `print-engineer.json` (Step 0 then
   skips its question). For inserts or screws, also find out the screw size and length and the insert product.
   Then do the Requirements section below (the risk question and `requirements.json`) before any drawing.
1a. Before drawing any moving or locking part (gear, belt, hinge, latch, slide, linkage, wheel, bearing seat, spring), run
   `"$PE" choose <folder> --problem KEY` with the numbers and `--need` words; show the user RANK 1-2 and the SECOND line;
   pick with them. Draw a NO-SOURCE mechanism only after the research step (`references/research.md`) and a test piece.
2. Draw it in build123d (installed with print-engineer). Every size is a named parameter at the top of the script.
   If the user explicitly chooses SolidCraft, use it when the optional `solidcraft` extra is installed; otherwise offer build123d or explain how to install `print-engineer[solidcraft]`.
   When a SolidCraft plugin could save modeling work, look for a project-specific match before drawing. Follow the
   community plugin guidance in `references/drawing.md`.
   New CAD scripts should use `print_engineer.design.Assembly` for `mates.json`, `assembly.json` and `print.json`;
   hand-written metadata remains supported for existing projects. Keep physical travel, removability, materials,
   print orientation and assembly order explicit in the design script.
3. Take joints with proven sizes from `print_engineer.parts` (pin, catch, glue_key, pivot, cradle, cable_channel,
   screw_boss, nut_trap) and
   gaps from the fit table (`fits.gap(kind, material)`). Never type a gap number. A joint with no row has no proven gap: raise it
   with the user and have them print the calibration plate (`print-engineer calibrate plate DIR`, then `calibrate record`),
   or add a row to their user fit file; do not guess or type a clearance.
4. Export each part as STL (STEP too, if wanted) in its assembled position, all into one folder, and write the four
   JSON files of Step 1.

You now have a folder of parts: go to Step 0.

## Step 0: ask how the parts join (once per project)

If the eng folder has no `print-engineer.json`, ask with AskUserQuestion:
"How should the parts join: clips, melt-in threaded inserts, glue or screws?"
Save the answer in `<eng folder>/print-engineer.json`:

    {"join": "clip"}

Values: `clip`, `insert`, `glue`, `screw`. One joint may differ: add `"join"` and `"why"` to its row in `mates.json`.
For `insert` and `screw`, draw each screw with `parts.screw_boss` or `parts.nut_trap` and copy its `screw` mate into
`mates.json`: one mate per screw. Inserts use published hole sizes, not sizes measured on this printer; `check` says so in a
NOTE. A screw driven straight into plastic (`self-tap`) and a nut pocket have no default size: they need the user's result
from `examples/fastener-strip`. A joint with no `screw` mate gets a NOTE: it was not checked. Say so to the user. Never type
or invent a hole size.

## Step 1: describe the assembly

One eng folder with an STL per part, all exported in the same assembled position, and:

- `mates.json`: each pair that touches, with its kind (`glue`, `slide`, `rotate`, `pivot-hold`, `print-in-place`,
  `snap`, `screw`) and material.
- `assembly.json`: the build order, what is fixed, what is glued, what moves. A part that turns gets a `hinges` entry:
  `"hinges": {"lid.stl": {"on": "body.stl", "point": [0, 68, 7], "axis": "x", "sign": -1, "limit": 100}}`. `point` is a
  place on the hinge line, `axis` its direction, `limit` the opening in degrees from the drawn, closed position. `sign`
  (1 or -1) sets which way it opens. `check` turns the part through that range with what is glued or screwed to it.
  Not for the ready-made `pivot`: its clicks press into each other as it turns, and `check` reads that as a jam.
- `print.json`: which direction is up for each part.
- `print-engineer.json`: the join style from step 0, and `"around"`: `[]` if the design stands alone, else
  `"bought:<name>"` for each registered part placed in `assembly.json`, or `{"what": "desk edge", "size_from": "user: 25 mm"}`
  for an object the user gave a size for (a size from the web goes in `bought add`, not here). `finish` stops with exit 2
  without a valid `around`; `check` alone does not need it. A sized object only gets a NOTE: its fit is not checked.

`"$PE" probe <folder>` reports what is already there and what each part can still move.

`down` in `assembly.json` is which way gravity pulls during that step (`+x`, `-x`, `+y`, `-y`, `+z`, `-z`). Every step but
the last needs it; the last step has none. A FAIL row now says why. Read it before you change the part: `free for at least 3 mm` means
nothing stops the part within 3 mm in that direction; `stops only after N mm at <part>` means it moves up to N mm first;
`held in: ...` lists the directions that do hold it. A `no straight way in` row lists each direction with how far the
part gets and which parts stop it. A mate row ending `loosest along z` names the axis with the most play. Do not change
`down` to make a row pass: it is a fact about how the user assembles the parts.

## Step 2: finish the design

After the drawing and its four metadata files are ready, start the workflow once:

    "$PE" finish <folder> [--printer "Prusa MK4"] [--orca /path/to/orca-slicer]

It runs `check`, `look`, `printable`, `slice-sweep`, `export`, `guide`, and `view` in that order. It stops at the first
failed stage and returns that stage's exit status (1 for a failed check, 2 for setup/input errors). The `finish:` stage
markers describe this run; files left by an earlier run can still be present. `--printer` and `--orca` are passed to
`printable`, `slice-sweep`, and `export` only. `check` does not open a second viewer.

`look` writes `<folder>/look.png`: the assembly from four corners, then each printed part from two sides, one
`LOOK row R column C` line per tile. On success, open `look.png` before you write the reply, and name only features you
can see in it. Then show the user the `USE THIS` lines from `<folder>/sweep.md`, the selected support style for each part,
the editable projects in `<folder>/print-projects/`, the generated guide, and the viewer link. A manual `finish`
invocation approves each supported sweep winner for its editable project, as `export` does. These projects contain
no G-code and do not submit a print job. Inspect them in OrcaSlicer before printing. If the mesh, print settings, or
custom preset changes, run `slice-sweep` again before exporting (printer labels match exactly; profile fingerprints
are not checked). Re-export keeps the previous project set in a numbered `print-projects-previous-NNN` folder.

`look <folder> --target <dir>` also compares the parts to a target look: `<dir>/target.json` names a GLB, OBJ or PLY, the
palette, an optional `rotate_deg`, and a palette name for each printed part. It writes `<folder>/look-target/` (one overlay
PNG per view: green target only, red parts only, yellow both, magenta both but another colour) and `scores.json`, and
prints one `LOOK TARGET <view>:` line per view and a total. Registration is by bounding box only: read the `registered`
line and the overlays before you trust a score.

`style <folder>` restyles parts' outer skins from `<folder>/style.json` and checks that every fit feature (each op STL) stayed within 0.05 mm; it writes `<folder>/styled/` and exits 1 when a check fails.

### Claude 3D Builds (only when this session has it)

1. Test what the session can do, not which AI you are. Use this only if the session has the Artifact tool AND its list of
   artifact types shows "3D Builds". If not, skip this section. Everything else works the same on any AI.
2. To show a design: `"$PE" builds <folder> --out <a folder the Artifact tool may publish from>`. Make or update a
   private artifact of that type with every file under `project/` except `.pe-owned.json`. Follow the type's own instructions. Give the user its
   link and ask them to ask for changes there. Never paste our viewer link into it.
3. For parts that turn or slide, you may draw in 3D Builds first. The way back: with the type's own checker, export each
   body assembled (`--body NAME --stl <folder>/NAME.stl`). Write `mates.json`, `assembly.json` (with hinges and motion)
   and `print.json`, then run `finish`. An imported STL cannot be edited as a shape, so make later changes where the part
   was drawn.
4. Our checks decide on both paths. The overlap check in 3D Builds does not replace them.

## Existing-part cover designs

1. Confirm the complete CAD assembly. Write `<assembly>/interfaces.json` for every part a candidate restyles: `{"part.stl": {"Mounting socket": {"void": [[0, 0, 2.5]], "solid": [[-3, 0, 2.5]], "margin_mm": 0.2}}}`. Use `{}` for a part with no openings to protect. The baseline must pass its own interfaces.
2. Run `print-engineer look <assembly> --target <target>`. Open the target and overlays as images. Cite the view, region and measured score for each proposed correction. For photos, trust colours only in the supplied view. Label every printed part, trim included, in `target.json` `parts`.
3. Stage a candidate: copy the baseline folder to a sibling folder and change only the skins, ops and trim. Add a `style.json`. Copy every baseline part unchanged, styled or not. Keep every baseline `mates.json` row, `print.json` entry and `assembly.json` item (pose, stock, motion, glue). Leave the `motion` and `flex` rows exactly as they are: new trim cannot move or flex, so glue it to a part. Round an edge, add a crown or make separate trim, one move per round.
4. Run `print-engineer cover <assembly> --target <target> --candidate <folder>` (one to three). Every candidate is scored; a candidate that changes a baseline part, entry or mate is a `source` failure. The best score that beats the baseline by 0.0001 wins. Results land in `<assembly>/cover-result/` (`report.json`, `winner/`). Exit 0 means the run finished; exit 2 means an input problem, or a candidate stage errored (the report is still published). Copy `winner/` out of `cover-result/` before you export it. Export only a winner that passed every gate.

Read the images as part of this workflow. The CLI requires no remote model or credentials. Keep private geometry out of public examples.

## Step 3: bounded geometry repair

When `finish` stops with exit 1 at `check` or `printable`, inspect that stage's report (`check.json` or
`printable.json`) and confirm it was rewritten during the current `finish` run. Repair only the named geometry behind
the FAIL rows. Read the `SUPPORT` lines first: they say where in the part (design frame) the slicer needs support, so
reshape that place (or change the print direction) and say which spot the repair removes. For bed-contact or support failures at `printable`, try `orient <part.stl> --write` with the same
printer and Orca options before changing the mesh. Keep print.json as a regular file for this write. If it finds a viable orientation, count that setting change as
one repair and rerun `finish`. If the report is missing/stale, the failure is about metadata or setup, or Orca reports a slicing/tool
error, stop and report the cause instead of changing geometry. Any setup error (exit 2) or failure at `slice-sweep`,
`export`, `guide`, or `view` also stops the workflow.

Exit 3 means out of time, not a fault: never change the design's shape for it. If `check` gave a note that a mesh is too fine,
export that part coarser; else rerun `finish` with `--time-limit 900`. If it stops with exit 3 again, report that and stop.

After each geometry repair, rerun `finish` from the beginning. Allow the initial attempt and at most three repairs.
If the third repair's rerun still fails, report its remaining FAIL rows and stop. Never edit fit-table values or
weaken limits to make a row pass. Do not treat an old report as current.

## Step 4: assembly instructions

    "$PE" guide <folder>                 # guide/guide.md and an animation (needs f3d and ffmpeg)

## Research first (for big or unfamiliar requests)

Before drawing a new mechanism, a design with a bought part missing from the registry, or anything that moves under power, follow `references/research.md`: research at least five proven designs, present 2-3 approaches and let the user choose, source or measure bought-part sizes, record sourced sums in the design folder's `research.md`, then print one test piece first. Small, simple requests skip this step. Keep a bought part with the design: `print-engineer bought add <name> ... --folder <eng folder>`; a re-check anywhere then finds it.

## Requirements (before drawing, every design)

- Before ANY drawing, every new design gets a `<eng folder>/requirements.json` (as `references/materials.md` says).
  It needs all 8 keys: `consequence`, `if_it_breaks`, `risks`, `material`, `part_materials`, `environment`, `motion`, `loads`.
- Ask the user the risk question every time, even when there is no load and no heat: "Does it touch food, work as
  medical equipment, go near a child, a vehicle, mains power, pressure or fire, or carry a load over a person?" (the
  risk words are `injury`, `fire`, `road`, `pressure`, `mains`, `child`, `food`). Put the answer in `risks`; set
  `consequence` to `high` when a failure could hurt someone.
- A "yes" to any item in that question stops the design. Record medical use or a load over a person as `injury`, and a
  vehicle as `road`.
- If the user names any risk word, or `consequence` is `high`, stop before CAD and say why. If the user does not
  answer, treat the risk as unknown: do not draw, and say why.
- With question 1 of "Draw it", also ask: load, torque, speed, travel, cycles, the hottest temperature, and what happens if it breaks.
- Run `"$PE" requirements <folder>` before drawing and show the user the `CHOOSE` lines.
- On a `refused` line, stop and tell the user. Do not draw.
- `check` repeats the `req` lines.
- Load checks (`references/loads.md`):
  - Add a `check` row to `loads` for each loaded feature.
  - A `test piece required` line means: print that coupon, then give the row `allowable` + `allowable_source` (units: `references/loads.md`). Creep, torsion d-flat and torsion rect outside a/b 1, 1.5, 2 take no coupon: they are refused.
  - Creep is always a hang test.
  - A PLA snap needs the snap strip, or a proven part (`parts.catch`, `parts.cable_channel`).
- `choose` refuses like `requirements`: a `REFUSED` line means stop, do not draw.
