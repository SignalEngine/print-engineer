Written for print-engineer 0.2.0. Use before printing a 3D-printed assembly, or when printed parts rattle, jam, fall apart or need supports: checks fit at printed size, what holds each part, motion, and real slicer supports.

# print-engineer

The program is `.venv/bin/print-engineer` in the folder this skill is linked from:

    PE="$(dirname "$(dirname "$(readlink -f ~/.claude/skills/print-engineer)")")/.venv/bin/print-engineer"

Installed as a plugin instead? The folder is two levels above this file. If there is no `.venv`, run its `install.sh`.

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
- `print-engineer.json`: the join style from step 0.

`"$PE" probe <folder>` reports what is already there and what each part can still move.

## Step 2: check, then print-check

    "$PE" check <folder>                 # fit, hold, covers off, stack-up, motion
    "$PE" printable <folder>             # slices every part (needs OrcaSlicer); --printer "Prusa MK4" or a project .3mf
    "$PE" orient <part.stl> --write      # best way up for one part
    "$PE" slice-sweep <folder>           # after printable passes: best way up, supports and infill per part

Exit 0 passed, 1 a check failed, 2 setup or input problem.
If the user names a printer, pass `--printer "<name>"`.
After `printable` passes, run `slice-sweep` and show the user each part's `USE THIS` line from `<folder>/sweep.md`.
A winner with supports is a proposal: the user approves the support before printing.

## Step 3: when a row FAILs

Fix the model and export again. Never change a limit or a gap to make a row pass. Take gaps from the fit table
(`from print_engineer import fits; fits.gap("slide", "PLA")`).

## Step 4: assembly instructions

    "$PE" guide <folder>                 # guide/guide.md and an animation (needs f3d and ffmpeg)
