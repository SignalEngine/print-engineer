"""print-engineer look <folder>: writes look.png, one sheet to open and read before anything is said about the design.
Row 1: the closed assembly from four corners (-x -y above, +x +y above, -x -y below, +x +y below). Then each printed part
(print.json order) alone, from two sides: -x -y above and +x +y below. 4 columns, 500 x 375 px a tile, empty tiles white.
Parts are drawn in their assembled position; bought parts and cut stock only in the assembly. No text in the picture:
one line per tile is printed, `LOOK row R column C: <what>`. Any failed tile or ffmpeg error: exit 2, one line, no look.png."""
import contextlib
import os
import shutil
import subprocess
import sys
import tempfile

import trimesh

from print_engineer import check, guide, hold, jobs, owned, render

COLUMNS, TILE = 4, (500, 375)
CORNERS = (("-x -y above", (1, 1, -1)), ("+x +y above", (-1, -1, -1)),
           ("-x -y below", (1, 1, 1)), ("+x +y below", (-1, -1, 1)))      # camera side -> where the camera looks
PART_VIEWS = (CORNERS[0], CORNERS[3])


def tiles(folder):
    """[(what, parts [(mesh, rgba)], direction)] in sheet order. Raises on anything it cannot draw."""
    solids = hold._read(folder)[0]
    stock = set(jobs.stock(folder))
    meshes = {p: guide._mesh(folder, p, s) for p, s in solids.items()}
    assembly = [(m, render.GREY if p not in stock and not p.startswith("bought:") else render.BLUE)
                for p, m in meshes.items()]
    out = [(f"the assembly from {side}", assembly, look) for side, look in CORNERS]
    printed = [p for p in check._read_json(folder, "print.json")["parts"] if p in meshes]
    for part in printed:
        out += [(f"{part} from {side}", [(meshes[part], render.GREY)], look) for side, look in PART_VIEWS]
    return out


def run(folder):
    sheet = os.path.join(folder, "look.png")
    if os.path.lexists(sheet):
        os.remove(sheet)
    planned = tiles(folder)
    with tempfile.TemporaryDirectory() as work:
        for i, (_, parts, look) in enumerate(planned):
            render.picture(parts, os.path.join(work, f"t{i:03d}.png"), look, TILE)
        rows = -(-len(planned) // COLUMNS)
        command = ["ffmpeg", "-y", "-loglevel", "error", "-framerate", "1", "-i", os.path.join(work, "t%03d.png"),
                   "-vf", f"tile={COLUMNS}x{rows}:color=white", "-frames:v", "1", os.path.join(work, "sheet.png")]
        r = subprocess.run(command, capture_output=True, text=True, timeout=300)
        if r.returncode or not os.path.exists(os.path.join(work, "sheet.png")):
            raise RuntimeError(f"ffmpeg failed: {' '.join(r.stderr.split())[-200:]}")
        shutil.move(os.path.join(work, "sheet.png"), sheet)
    for i, (what, _, _) in enumerate(planned):
        print(f"LOOK row {i // COLUMNS + 1} column {i % COLUMNS + 1}: {what}")
    return sheet


def main(folder, target=None):
    if target is not None:
        from print_engineer import target as target_look

        report = os.path.join(folder, "look-target")
        try:
            owned.check(report, "look", "look-target")
        except owned.NotOwned as e:
            print(f"look target: {e}", file=sys.stderr)
            return 2
        try:
            if os.path.lexists(report):
                shutil.rmtree(report)
        except OSError as e:
            print(f"look target: cannot remove the old look-target/ ({type(e).__name__})", file=sys.stderr)
            return 2
        spec, spec_error = None, None
        try:
            spec = target_look.read_spec(target)
        except Exception as e:
            spec_error = e
    for program, found in (("f3d", shutil.which("f3d")), ("ffmpeg", shutil.which("ffmpeg"))):
        if not found:
            print(f"{program} not found: look needs f3d and ffmpeg", file=sys.stderr)
            return 2
    problem = check.input_error(folder)
    if problem:
        print(problem, file=sys.stderr)
        return 2
    state = None
    if target is not None:
        try:
            if spec_error is not None:
                raise spec_error
            state = target_look.prepare(folder, target, spec)
        except target_look.TargetError as e:
            print(f"look target: {e}", file=sys.stderr)
            return 2
        except Exception as e:
            print(f"look target: {type(e).__name__}: {e}".splitlines()[0], file=sys.stderr)
            return 2
    try:
        run(folder)
    except Exception as e:      # whatever it was, one line and exit 2
        with contextlib.suppress(OSError):
            os.remove(os.path.join(folder, "look.png"))
        print(f"look not drawn: {type(e).__name__}: {e}".splitlines()[0], file=sys.stderr)
        return 2
    return target_look.run(folder, state) if state else 0
