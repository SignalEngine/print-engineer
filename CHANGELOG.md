# Changelog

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
