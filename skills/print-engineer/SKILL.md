Written for print-engineer 0.3.0. Use before printing a 3D-printed assembly, or when printed parts rattle, jam, fall apart or need supports: checks fit at printed size, what holds each part, motion, and real slicer supports.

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
   skips its question).
2. Draw it in build123d (installed with print-engineer). Every size is a named parameter at the top of the script.
   If the user explicitly chooses SolidCraft, use it when the optional `solidcraft` extra is installed; otherwise offer build123d or explain how to install `print-engineer[solidcraft]`.
   When a SolidCraft plugin could save modeling work, look for a project-specific match before drawing. Follow the
   community plugin guidance in `references/drawing.md`.
   New CAD scripts should use `print_engineer.design.Assembly` for `mates.json`, `assembly.json` and `print.json`;
   hand-written metadata remains supported for existing projects. Keep physical travel, removability, materials,
   print orientation and assembly order explicit in the design script.
3. Take joints with proven sizes from `print_engineer.parts` (pin, catch, glue_key, pivot, cradle, cable_channel) and
   gaps from the fit table (`fits.gap(kind, material)`). Never type a gap number. A dovetail has no proven gap: raise it
   with the user and require a gap established by a test print before using one; do not guess or type a clearance.
4. Export each part as STL (STEP too, if wanted) in its assembled position, all into one folder, and write the four
   JSON files of Step 1.

You now have a folder of parts: go to Step 0.

## Step 0: ask how the parts join (once per project)

If the eng folder has no `print-engineer.json`, ask with AskUserQuestion:
"How should the parts join: clips, melt-in threaded inserts, glue or screws?"
Save the answer in `<eng folder>/print-engineer.json`:

    {"join": "clip"}

Values: `clip`, `insert`, `glue`, `screw`. One joint may differ: add `"join"` and `"why"` to its row in `mates.json`.
Only clips and glue have proven sizes in this version. For `insert` and `screw`, `check` prints a NOTE: it did not check
those joints. Say so to the user. Never invent a hole size.

## Step 1: describe the assembly

One eng folder with an STL per part, all exported in the same assembled position, and:

- `mates.json`: each pair that touches, with its kind (`glue`, `slide`, `rotate`, `pivot-hold`, `print-in-place`,
  `snap`) and material.
- `assembly.json`: the build order, what is fixed, what is glued, what moves.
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

## Step 3: bounded geometry repair

When `finish` stops with exit 1 at `check` or `printable`, inspect that stage's report (`check.json` or
`printable.json`) and confirm it was rewritten during the current `finish` run. Repair only the named geometry behind
the FAIL rows. Read the `SUPPORT` lines first: they say where in the part (design frame) the slicer needs support, so
reshape that place (or change the print direction) and say which spot the repair removes. For bed-contact or support failures at `printable`, try `orient <part.stl> --write` with the same
printer and Orca options before changing the mesh. Keep print.json as a regular file for this write. If it finds a viable orientation, count that setting change as
one repair and rerun `finish`. If the report is missing/stale, the failure is about metadata or setup, or Orca reports a slicing/tool
error, stop and report the cause instead of changing geometry. Any setup error (exit 2) or failure at `slice-sweep`,
`export`, `guide`, or `view` also stops the workflow.

After each geometry repair, rerun `finish` from the beginning. Allow the initial attempt and at most three repairs.
If the third repair's rerun still fails, report its remaining FAIL rows and stop. Never edit fit-table values or
weaken limits to make a row pass. Do not treat an old report as current.

## Step 4: assembly instructions

    "$PE" guide <folder>                 # guide/guide.md and an animation (needs f3d and ffmpeg)

## Research first (for big or unfamiliar requests)

Before drawing a new mechanism, a design with a bought part missing from the registry, or anything that moves under power, follow `references/research.md`: research at least five proven designs, present 2-3 approaches and let the user choose, source or measure bought-part sizes, record sourced sums in the design folder's `research.md`, then print one test piece first. Small, simple requests skip this step. Keep a bought part with the design: `print-engineer bought add <name> ... --folder <eng folder>`; a re-check anywhere then finds it.
