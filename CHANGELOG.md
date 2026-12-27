# Changelog

## 0.7.4 (2026-12-27)

- Running out of time is no longer a FAIL. `printable`, `orient`, `slice-sweep`, `export` and `finish` say `TIMEOUT` and exit 3 when the time limit is the only problem. A real fault beside a timeout is still a FAIL.
- `--time-limit SECONDS` (1 to 1200, default 300) on those commands and on `cover`.
- `slice-sweep` with a winner gives a note when other rows ran out of time.
- `slice-sweep` makes each slice once. It made some of them two or three times. The rows and the winner are the same.
- `check` and `guide` are much faster. They made each part smaller by the printer error up to three times, and also when it was the only part. On a vase with 10,000 triangles `check` went from 40 seconds to 1.
- `check` gives a note for a mesh far finer than its shape needs, because that makes every stage slow.

## 0.7.3 (2026-12-25)

- OrcaSlicer 2.5.0 and newer pack their printer profiles. `doctor` said it was found, and slicing then stopped with "no profile for that printer". Now both say what is wrong, and the README has the three commands that make it work.
- `slice_gate` with full paths to your own three profiles does not need OrcaSlicer's profile folder.
- The install now asks for manifold3d 4.0.0 or newer. It accepted 3.5, but one example and the drawing guide need 4.0.

## 0.7.2 (2026-12-24)

- `check` gives a note when only its clip holds a hinged lid (`hold step=lid_open`): right for a snap-in hinge, wrong when the clip is a latch. Limit: a clip drawn with a real hook can still hide it.
- `check` gives a note when press fits join both sides of a hinge: a pin pressed into both cannot turn, a bearing can.
- `check` fails when a sliding part has a glue mate to the fixed body, also without a `glued` row.
- `check` prints the range each hinge is asked to turn through (`range=0-100deg`).
- `view` and `finish` exit 0 when only the optional 3D viewer is missing: `view.glb` is still written.
- `look` and `guide` ask f3d for its version once per run, not once per picture.
- `assembly.json` may not name a part by an absolute path or with `..`. Before, `../` could take a mesh from another folder into a 3D Builds project.

## 0.7.1 (2026-12-24)

- `look`, `guide` and `finish` work with f3d 3 (Debian 13, Ubuntu 26.04). f3d 3 renamed two options and refused the old names, so no picture was drawn and `finish` stopped at `look`. On a computer without a screen, f3d 3 also crashed about 1 time in 10: its virtual screen now stays up.

## 0.7.0 (2026-12-24)

- `assembly.json` takes `hinges`: a part turns on another part, about an x, y or z line, up to a limit in degrees.
- `check` turns each hinged part, with what is glued or screwed to it, through its range and reports a jam or an over-strained clip (`worst_at=...deg`). A clip that a hinge bends needs its `bend_axis`. A screw on the hinge line (within 0.1 mm) is the pivot; one off it fails. Known limits: one hinge at a time, everything else closed; hinge pin friction is not judged.
- `print-engineer builds <folder> [--out DIR]`: writes a Claude 3D Builds project with the parts in place and the hinges, slides and glue as joints. It checks nothing and opens no link. A second run keeps a project you have edited and stops.
- The skill says when to use 3D Builds and how to bring a design drawn there back to our checks.
- `style` and `cover` copy every top-level STL. One with a name like `.styled-stop.stl` was left out, so `check` could miss that obstacle.
- `cover` compares the shape of a `.gltf` baseline part, not only the file: its geometry can be in separate buffer files.
- `style` and `cover` merge the doubled corners of a mesh before they ask if it is closed, as `check` does.
- `check` finds a hinge's pivot screw through a post or an ear that is clipped on. Before, it turned the post with the lid and missed a jam.
- `check` fails when a part has a glue mate to a hinged part and no `glued` row. Before, that part was not turned and nothing said so.
- `check` gives a note for a part that is pressed onto or printed in place on a hinged part: it is not turned. The pivot screw of one hinge no longer hides that it holds a second hinge shut.
- `builds` gives a note for every part of a chain of clips on a sliding part, not only the first.
- `cover` stops with a `baseline:` message when a joint of the baseline is wrong, instead of failing every candidate.
- `cover` names a step item or `flex` row that has no part name, instead of printing a Python error.

## 0.6.0 (2026-12-21)

- Interfaces: a part's `style.json` entry may carry `interfaces` (`void` points that must be empty, `solid` points that must be in material, `margin_mm`). `style` checks them on the original and the styled mesh and names the failed interface.
- A failed interface check leaves `styled/` with the report and the unstyled part, never a half-written styled part.
- `look --target` takes `projections` (an RGBA concept PNG per view) and scores its colours against the palette. A failed targeted `look` now removes the old `look-target/` report, so no old scores remain. With `projections`, a colour boundary counts as an edge only where the image has usable colour.
- Every check drops zero-area triangles (and the vertices only they used) from an STL that is not watertight (CAD exporters leave them at crowns and rounded corners). `style` no longer copies an old `cover-result/`. `style` and `cover` copies keep each file's and folder's access bits, never setuid, setgid or sticky. Interface distances treat an STL of overlapping shells as solid where the shells overlap or nest.
- `print_engineer.style_moves`: `round_edges`, `crown_top` and `split_trim` prepare a styled skin or separate trim in CAD.
- `print-engineer cover <assembly> --target <target> --candidate <folder>`: runs style, check, printable and look on one to three prepared covers and saves the best passing one to `<assembly>/cover-result/` (`report.json`, `winner/`).
- Cover guard: every candidate is judged against the original design. The baseline needs `interfaces.json` for each part a candidate restyles (`{}` = none) and must pass it; its interfaces are merged into each candidate's scratch `style.json`. A candidate must keep every baseline part and cut stock byte for byte, its `print.json` entry and `supports` rows, its `mates.json` rows, its bought parts and what `assembly.json` says about each of them (`source` failure otherwise). An added or restyled part, stock or bought part may not reach into another part's required opening, and new parts may connect to only one baseline body (glued rows, snaps and screws), whatever the joint. The `motion` and `flex` rows must equal the baseline's: new parts cannot move or flex. A loose STL in the baseline folder (an obstacle for the motion check) must stay too. Every printed part must be labelled in `target.json`. Every candidate is scored; a JSON file that does not parse, a mate without its names, an `assembly.json` with bad top-level keys, steps, `add` or `down`, a candidate folder that cannot be copied, a part name outside the folder or a stage error is an `error` row, the report is still published, and the command exits 2. A field that a check rejects, or a part whose shape fails, is a `failed` row. The input check reads no geometry. A candidate must keep `requirements.json`, `print-engineer.json`, and the order (within each step too), grouping and `down` of the steps that add baseline parts. Known limit: `ops` and `keep` in `style.json` are not compared with anything, and no check turns a hinge.

## 0.5.0 (2026-12-18)

- Load checks: a `loads` row in `requirements.json` may carry `check` (snap, beam, pin, buckling, torsion, gear, bush, creep). `print_engineer/loads.py` computes it from a published formula (each reproduces a published worked example in `tests/test_loads.py`) and judges it against a row of `references/load-rows.json` or your own coupon result (`allowable` + `allowable_source`); with no sourced number it prints `test piece required: <coupon>`. `references/loads.md` has the keys of each check.
- Snap mates are now judged by `loads.py` (closes the 0.4.0 limit "snap rows in check still use strength.py's own numbers and a safety factor of 2"; the 0.4.0 text is not edited). A snap with a sourced yield strain row (PETG, ASA, along the layers) is computed; any other snap keeps its old verdict and adds a test-piece NOTE; a snap mate may give `allowable_pct` + `allowable_source` from your strip. A snap mate's force path needs a `requirements.json` (its consequence sets the safety factor).
- Known limits: PLA and every across-layer snap need the snap strip; buckling is only PETG along the layers, rect sections; torsion needs your coupon (3 Roark rows); gear always needs your coupon and Lewis Y; a printed bush has no PV limit; sweep flex boxes still use strength.py's rule-of-thumb strain (`strength.STRAIN_LIMIT`).
- `print-engineer choose [DIR] --problem KEY [--ratio N --torque-nm N --speed-rpm N --travel-mm N --cycles N --rotation-deg N --load-n N --max-temp-c N] [--need WORD]...`: ranks the mechanisms that fit a problem and your numbers. A number outside a row's range, a missing required need, or an avoided need puts the row `OUT` with the reason; a missing number gives an `ASK` line. A `SECOND` line says what would make the runner-up win. With a folder it reads `requirements.json` and refuses like `requirements` (`REFUSED`, exit 1); without one give `--consequence` and `--risk`.
- `print_engineer/references/mechanisms.json`: 89 rows (88 with a link, 1 cites a named igus data sheet), 18 problem groups, 19 no-source mechanisms that are listed and never ranked; each row has a failure mode, a test piece and a label (KNOW, KNOW-src, KNOW snippet, VENDOR, INFER, anecdote).
- Known limits: the ranking is research order plus matched needs, not an engineering optimum; no load maths here; torque and speed are echoed, not scored.
- Known limit: a snap judged as proven shows the strain from the row's shape, not the proven part's own shape (the PASS itself is right).
- Known limit: the `choose` ASK line says the pick "changes with" a number when it may only change.
- `print-engineer style DIR`: restyle a part's outer skin and prove every fit stayed put. `DIR/style.json` names, per part, the skin before and after styling, an optional `bed_z` flat cut, an ordered `ops` list (`add` = union, `cut` = difference of a fit feature's own STL) and optional `keep` boxes. It rebuilds each part (skin, bed trim, ops) and checks: (1) the recipe: the UNstyled skin must rebuild the part (volume within 0.1 %, distance <= 0.05 mm both ways); (2) fit drift: points on each op, deeper than 1 mm inside the skin, stay within 0.05 mm of the styled part; (3) keep zones within 0.05 mm. Writes `DIR/styled/` (top-level files copied, styled parts written over them, `style-report.json`) so `check`, `printable` and `look` run unchanged on it. Exit 0 pass, 1 a check failed, 2 input problem. Booleans are exact (manifold3d).
- `look --target`: `target.json` takes `"views"` (view name -> weight, missing = 1; changes only the total; `scores.json` gains `weights`) and `"register": "xyz"` (scale each axis to the parts' extent, not only the height; default `"z"` is unchanged).
- `print-engineer look DIR --target TARGETDIR`: compares the printed assembly to a target look (a coloured GLB, OBJ or PLY described by `target.json`: mesh, `rotate_deg`, palette, part -> palette name). The target is rotated, scaled to the assembly height and moved onto it (bbox only, no ICP), both are drawn flat from six fixed views, and `DIR/look-target/` gets one overlay PNG per view plus `scores.json` (silhouette, colour, edge distance, score; `LOOK TARGET` lines on stdout). `look` without `--target` is unchanged. Pillow is now a runtime dependency.

## 0.4.0 (2026-12-17)

- User fit file (`~/.config/print-engineer/fits.json`, or `PRINT_ENGINEER_FITS`): fit rows are data (`print_engineer/references/fit-rows.json` is the shipped table), your rows replace the shipped row with the same kind, material and size, and a new kind is a row, not a code edit. A wrong file stops `check`, `printable`, `guide`, `probe`, `finish`, `export`, `look` and `view` with exit 2 and one line naming the row.
- Every judged mate uses one printer error: the row's own `error_basis_mm`, else the printer-error row (0.1 mm; your own printer-error row replaces it). `calibrate record` computes `error_basis_mm` for each row it writes from your measured hole pairs, read at that coupon's pin size. `check` ends with `NOTE fits: published (unmeasured) rows used: ...` when it used a published row.
- `print-engineer calibrate plate DIR [--material PLA]` writes a calibration plate (frame, slider, peg and pivots folders, `plate.stl` within 236 x 236 mm, a `results.json` to fill in); `print-engineer calibrate record DIR/results.json` writes your rows, hole pairs and slicer advice (shrink, elephant foot, hole compensation; advice only) and keeps the old file as `fits.json.previous`. It never reads `check.json`.
- Known limits: measured hole sizes set the error of the rows a calibration plate writes; shipped and hand-written rows keep the printer-error value; `hold` uses one printer error per run; the F29 facet check on `export` is not part of this build; `MOVING_FITS` comes from the shipped rows only; a new print-joined kind needs an entry in `jobs.LINKS`; one user file is one printer setup (point `PRINT_ENGINEER_FITS` at another file for another printer); the teardrop ladder, the print-in-place ring coupon and the snap and transition coupons are not on the plate yet.

- `print.json` `"walls": N` (1 to 20) per part: `export` writes it as Orca `wall_loops` and checks it in the project; `slice_gate --walls N`; `slice-sweep` slices the part at its walls (it does not vary them) and names them on the `sweep.md` USE THIS line; `printable` and `orient` slice at the part's walls and infill too. Parts that print as one job need the same walls (absent and 2 are different values): `... need the same up, infill and walls`.
- `design.pocket(body, solid, kind=, material=, down=, keep=)`: cuts a pocket that `solid` slides into along `down`, grown by the fit table's gap on every side (the opening side too) and swept until the whole solid has left the body, so a foot wider than the opening is cut through. `design.pocket_cutter(solid, gap, down, length)` builds that cutter (one Minkowski sum with a box).
- Report files (`probe`, `check`, `view.glb`, `printable`, `slice-sweep`, `orient --write`, `guide`) are written to a temp file and swapped in: a symlink or hard link at the output path is replaced, and its target is not touched. A `guide/` folder that is a symlink is refused (exit 2).
- An omitted `infill` is the process preset's own value everywhere (`printable`, `orient`, `slice-sweep`, `export`); nothing stands in 15 %. `sweep.md` shows it as `infill preset`. Joined parts where one sets an infill and the other omits it are a job problem, in either order.
- `walls` and `infill` must be whole numbers in range everywhere: `3.0`, `"3"` and `null` give the same one-line input error in `export`, `jobs`, `slice-sweep` and `printable`.
- `check` FAILs a part that `mates.json` or `print.json` names but no `assembly.json` step adds: `FAIL assembly lid.stl is in mates.json and print.json but in no assembly.json step`.
- `references/drawing.md`: design tactics (a linkage as points first, a brace against a gap opening, more walls only on load parts), with a runnable 4-bar snippet.
- `print-engineer requirements DIR`: judges `requirements.json` (exit 2 when it is missing or a number is left out) and lists the materials as `CHOOSE` lines. A design that can injure someone, or involves fire, a road vehicle, pressure, mains power, a child or food, is refused.
- `requirements.json`: what breaks if the part fails, the materials, the hottest temperature, the motion and the loads, each with its source. `references/materials.md` describes it.
- `print_engineer/references/materials.json`: strength along and across the layers and the heat limit of 7 materials, each with its source.
- `check` prints `req` lines for a folder with a `requirements.json` (heat, the allowed stress of each load, always the across-layer value, mate materials) and a `req` FAIL fails the check; `check.json` gains `"requirements"`. Without the file the printed output and the verdict do not change.

Known limit: snap rows in `check` still use `strength.py`'s own numbers and a safety factor of 2 (step 4 replaces them).

Known limit: the slicer filament still comes from `--printer`.

Known limit: `export` and `check` do not refuse a design whose `requirements.json` is missing; the skill asks the risk question first, before any drawing.

Known limit: a `requirements.json` load row always uses the across-layer strength, because `slice-sweep`/`export` may turn the part and `print.json` has no fixed-orientation key. A `layers` value declared on a snap or flex mate is not checked against the exported orientation.

- Screw joins: a `screw` mate in `mates.json`, one per screw. `check` probes the clearance hole in the head part and the insert hole, pilot hole or nut pocket in the thread part at CAD size, and a passing screw holds its parts in the hold and sweep checks. With `load_n` it compares the load with a quarter of a pull-test result, or says `test piece required`. `guide` lists the screwdriver, iron, screws, inserts and nuts.
- `parts.screw_boss` (melt-in insert, or a screw straight into plastic) and `parts.nut_trap` draw the holes and write the mate. Sizes come from `references/screw-rows.json`, each with its source.
- `examples/fastener-strip`: a numbered M3 test plate. `examples/screwed-lid`: a box with four screws.
- The insert/screw NOTE now fires only for a pair with no `screw` mate: `insert/screw joins with no screw mate: not checked (use parts.screw_boss or nut_trap)`.

Known limits of screw joins: the pull-out data is one M3 PLA anecdote (two pulls per method); insert rows are CNC Kitchen products only; nut pockets and self-tap holes need the user's own strip result; the screw is not a solid, so it is not swept or pushed itself; one screw counts as fully holding, with no check that a single screw stops the part turning about it. `nut_trap` always draws the pocket of a flat-lying screw with a corner up; there is no flat-up option.
Known limit: nut pocket width is checked against the clearance hole (more than 0.5 mm wider) and probed as a hex, not against a sourced nut width (no row holds one). A self-tap hole must be 0.5 to 0.95 x the screw size (unsourced bounds).
Known limit: a nut pocket must open along the screw; a side-entry nut slot reads as closed. A screw hole is read in 12 sectors that must each be 90% plastic, so a bore up to about 0.11 mm over its declared size can pass; an insert hole may be at most the insert's outside size less 0.2 mm, and a self-tap hole plus 0.1 mm must stay 0.02 mm under the screw size. A flat screw's teardrop point and flanks (the four sectors within 60 degrees of world up) are not read, so a thin wall there is not caught. The way in for a screw head is probed at the ISO 4762 socket-head size; a bigger head (button, pan) needs a wider path than the check asks for. The way in for a nut must be as wide as its declared pocket.

Known limit (review-gate round 4, 2026-12-17): report writing is safe against links already in the folder, but not against someone swapping a folder link or the temporary file while a command runs (probe/check/printable/sweep/orient/view/guide), and export re-reads mates.json after building meshes, so editing it mid-export gives an export error. All need a concurrent writer in the user's own design folder.

Known limit: shaped pockets work for parts the design contains; a bought part is still judged as its box.

## 0.3.0 (2026-12-16)

- `printable`: a part that needs supports now says where (`SUPPORT` lines, `"support_spots"` in `printable.json`, design frame).
- `check`: a hold FAIL of a part without declared motion, a failed way in, an overlap and a loose mate now say why: where a push stops and which directions hold, each direction of a failed way in, every overlapping pair with its place, the loosest axis of a loose mate (`"loose_axis"` in `check.json`). These reasons change no status.
- `check` entry rows: parts that print joined go in as one body, and each member keeps its own excuse (snap, own stop), so such a member can now be a NOTE where it was a FAIL. The excuse only counts for a member that cannot get in alone; the rest must get in as one body, and a unit where every member is excused FAILs.
- `hold`: all `down` errors in `assembly.json` come in one message; `design.Assembly.write` raises it before it writes, and also when a name is both part and stock.
- `design.cut(body, *tools)`: cuts one tool at a time and raises `cut N removed nothing` when a cut misses.
- `print-engineer.json` `"around"`: `finish` needs it; `bought add --keepout` registers a plug's room; a placed part with no keep-out gets a NOTE.
- Fit table: `slide` and `rotate` loose limits 0.40 -> 0.45 mm. At 0.40 the table's own gap (0.3 + 0.1 printer error) sat on the limit, so a sloped or faceted face (0.406 on a hinge box) failed the table's own value. `fits.table_errors` now needs every row's gap + printer error at least `HEADROOM_MM` (0.04) under its loose limit. Mates that read more than 0.40 and up to 0.45 change from FAIL to PASS.
- The insert/screw NOTE no longer counts moving fits (`slide`, `rotate`, `print-in-place`) that only inherit the default join style; a mate that names `insert` or `screw` itself still gets it.
- `check`: a loose mate with more play one way than the other (by more than 0.03 mm) now says so: `- it moves more along z (0.362) than along y (0.293)`, and for `rotate` that a teardrop or flat roof on a pin hole adds play there (`"uneven_play"` in `check.json`). No status changes.
- `bought add --folder DIR` writes the part to `DIR/bought-parts.json`. Every tool that reads a design folder (`check`, `probe`, `hold`, the `around` NOTE, `cradle` with `"folder"`) reads that file after the user registry, so a design re-checks on any machine. A name in both files with different entries is an error naming both files.
- `look`: writes `look.png`, the assembly and each printed part from several sides; `finish` runs it after `check`.

Known limit (review-gate 2026-12-15, older than 0.3): a part that only rests in a pocket is declared as `slide`, so a
seat drawn looser than about 0.35 mm per side fails the fit even when the hold check passes. Draw seats at the table gap
(0.3). A seat kind without a loose limit was tried and dropped: a loose slide renamed to it would pass.

Known limit (review-gate 2026-12-15): `bought add --folder` locks only the folder file. If a user-registry add of the
same part name with a different size finishes at the same moment, both succeed and the next `check` of that folder
refuses the clash by name. Fix: remove one of the two entries.

## 0.2.0 (2026-12-09)

- `slice-sweep`: slices every part in several ways up with no, tree and normal supports, picks the one with least support material then shortest print, and shows the winner at 15, 25 and 40 % infill. Uses the printer you choose.
- `slice_gate`: `--infill` and a support grams line.
- `printable`: no bridge span measure while supports are still needed (a badly turned large part used about 12 GB).
- Fit: play is measured at first contact (the drawer example's play reads 0.791 mm, was 0.797 mm). No PASS/FAIL changed.
- `install.sh`: `PYTHON=python3.12 ./install.sh` picks the Python.
- README rewritten for first users, with four animations made from the tool's own output.

## 0.1.0 (2026-12-09)

- `check`: fit at printed size, hold with covers off, stack-up and motion.
- `printable` and `orient`: slice with OrcaSlicer, for a Bambu Lab A1 or the printer you name.
- `guide`: assembly steps, a picture per step and an animation.
- `probe`, `view`, `doctor`, three examples and a Claude Code skill.
