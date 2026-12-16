# From a request to a print

`request.txt` is what a user typed: the first message and the answer to the skill's questions.
`design.py` is the code the skill wrote (build123d), with two edits: it makes the output folder first, and the STL mesh accuracy is a named value. `design/` is what it made:

- `box.stl`, `lid.stl`, `plug.stl`: the printed parts. `pin.stl` is a 74 mm piece of 1.75 mm filament, not printed.
- `mates.json`, `assembly.json`, `print.json`, `print-engineer.json`: the joins, the build order and how each part lies on the bed.
- `sweep.json`, `sweep.md`: the slicer settings that passed.
- `print-projects/plate-00N.3mf`: one OrcaSlicer project per part (Bambu Lab A1, 0.4 mm nozzle, Generic PLA).
- `guide/guide.md`: the assembly steps.

Re-draw it: `../../.venv/bin/python design.py <folder>`. Re-check it: `bash run.sh` (its output is `expected.txt`).

The first two drafts failed the lid hinge fit: 0.633 mm loose against a 0.45 limit, with 0.533 of play along y and 0.3 along x.
The third draft passed.
