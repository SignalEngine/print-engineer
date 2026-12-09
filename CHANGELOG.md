# Changelog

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
