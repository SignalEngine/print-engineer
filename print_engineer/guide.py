"""print-engineer guide <folder>: writes <folder>/guide/ with guide.md, one picture per step and an animation.

How each part goes in: a part with a "motion" entry slides in along that axis, from the end of its travel. Any other
part is moved the opposite way to a direction it can leave by, among the parts placed before it; the direction along the
step's "down" is preferred, then +z, -z, +x, -x, +y, -y. With no such direction the guide says "no way in at step N",
and the part just appears in the pictures. Parts of one step go in one at a time, in list order. A flexing tab is never
treated as a way through.
Optional per step in assembly.json: "tools" and "consumables" (lists of text) and "note" (text)."""
import glob
import os
import shutil
import subprocess
import sys
import tempfile
from collections import Counter

import numpy
import trimesh

from print_engineer import check, fits, hold, jobs, render, report, screws, slop

FPS = 8
SLIDE_FRAMES = 12                                        # 1.5 s per part
HOLD_S, END_S = 0.5, 1.5
LEAD = 0.25                                              # of the assembly's longest side: how far outside a part starts


def _flip(direction):
    return ("-" if direction[0] == "+" else "+") + direction[1]


def _path(part, solid, others, down, motion, lead):
    """(direction the part moves as it goes in, or None; where it starts, as an offset from its place)."""
    if part in motion:
        m = motion[part]
        sign = m.get("sign", 1)
        start = [0, 0, 0]
        start["xyz".index(m["axis"])] = sign * m["travel"]
        return ("-" if sign > 0 else "+") + m["axis"], tuple(start)
    exits = hold.exits(solid, others)
    if not exits:
        return None, (0, 0, 0)
    out = _flip(down) if down and _flip(down) in exits else next(iter(exits))
    return _flip(out), tuple(c * (exits[out] + lead) for c in hold.DIRS[out])


def _written(step, key):
    value = step.get(key, "" if key == "note" else [])
    return [value] * bool(value) if key == "note" else list(value)


def _lead(solids):
    boxes = numpy.array([s.bounding_box() for s in solids.values()])
    return LEAD * float(max(boxes[:, 3:].max(axis=0) - boxes[:, :3].min(axis=0)))


def plan(folder):
    """One dict per step: number, down, parts [{part, move, start}], tools, consumables, notes."""
    solids, steps, a, _ = hold._read(folder)
    mates = check._read_json(folder, "mates.json") or []
    style = check._read_json(folder, "print-engineer.json") or {}
    written = check._read_json(folder, "assembly.json")["steps"]
    error = fits.printer_error()
    printed = {p: s if p.startswith("bought:") else slop.shrink(s, error) for p, s in solids.items()}     # as hold.py
    lead = _lead(solids)
    out, placed = [], {}
    for number, (added, down) in enumerate(steps, 1):
        before = set(placed)
        parts = []
        for part in added:
            move, start = _path(part, printed[part], placed, down, a["motion"], lead)
            parts.append(dict(part=part, move=move, start=start))
            placed[part] = printed[part]
        entry = dict(number=number, down=down, parts=parts, tools=_written(written[number - 1], "tools"),
                     consumables=_written(written[number - 1], "consumables"), notes=_written(written[number - 1], "note"))

        def completes(x, y):
            return x in placed and y in placed and not (x in before and y in before)

        entry["consumables"] += [jobs.note(a["stock"][p]) for p in added if p in a["stock"]]
        entry["consumables"] += [f"glue: {x} to {y}" for x, y in a["glued"] if completes(x, y)]
        hardware = []
        for m in mates:
            if not completes(m["a"], m["b"]):
                continue
            if m["kind"] == "screw":    # the mate's own method names the hardware, whatever the join style says
                error = screws.validate(m)
                if error:               # check.py FAILs this mate; the guide lists only what a checked mate names
                    entry["notes"].append(f"screw mate {m.get('a')}~{m.get('b')} left out of the hardware list: {error}")
                    continue
                entry["tools"] += ["screwdriver"] + ["soldering iron + insert tip"] * (m["method"] == "insert")
                hardware += [f"{m['size']} x {m['screw_length']:g} screw"]
                hardware += {"insert": [f"{m.get('product')} insert"], "nut": [f"{m['size']} nut"]}.get(m["method"], [])
                continue
            if m.get("join", style.get("join")) == "insert" and ("join" in m or m["kind"] not in fits.MOVING_FITS):
                entry["tools"].append("soldering iron + insert tip")
            if m["kind"] == "snap":
                entry["notes"].append("press until it clicks")
        entry["consumables"] += [f"{n} x {text}" for text, n in Counter(hardware).items()]    # one line per kind, with its count
        for key in ("tools", "consumables", "notes"):
            entry[key] = list(dict.fromkeys(entry[key]))
        out.append(entry)
    return out


def markdown(steps):
    lines = ["# Assembly guide", "", "![All steps](assembly.gif)"]
    for step in steps:
        lines += ["", f"## Step {step['number']}", "", f"![Step {step['number']}](step-{step['number']}.png)", ""]
        if step["down"] and step["down"] != "-z":
            lines += [f"Turn the assembly so that its {step['down']} side faces down.", ""]
        for p in step["parts"]:
            lines.append(f"- {p['part']}: " + (f"move it in toward {p['move']}" if p["move"]
                                               else f"no way in at step {step['number']}"))
        lines += ["", f"Tools: {', '.join(step['tools']) or 'none'}"]
        if step["consumables"]:
            lines += ["", f"Consumables: {', '.join(step['consumables'])}"]
        for note in step["notes"]:
            lines += ["", f"Note: {note}"]
    return "\n".join(lines) + "\n"


def _mesh(folder, part, solid):
    if not part.startswith("bought:"):
        return trimesh.load(os.path.join(folder, part), force="mesh")
    m = solid.to_mesh()
    return trimesh.Trimesh(numpy.array(m.vert_properties)[:, :3], numpy.array(m.tri_verts))


def _view(step):
    """(rotation that puts the step's "down" at the bottom, camera direction that faces the side parts come from)."""
    down = numpy.array(hold.DIRS[step["down"] or "-z"], float)
    turn = trimesh.geometry.align_vectors(down, (0, 0, -1))
    camera = numpy.array((-0.7, 1.0, -0.8))
    came_from = sum((turn[:3, :3] @ numpy.array(p["start"], float) for p in step["parts"]), numpy.zeros(3))
    for axis in (0, 1):
        if abs(came_from[axis]) > 1e-6:
            camera[axis] = -numpy.sign(came_from[axis]) * abs(camera[axis])
    return turn, tuple(float(round(c, 3)) for c in camera)


def _shot(meshes, step, offsets, shown, corners, png, size):
    """`offsets` {part: (x, y, z)} for the parts not in place; `corners` keeps the framing still between frames."""
    turn, camera = _view(step)
    new = {p["part"] for p in step["parts"]}
    parts = []
    for name in shown:
        mesh = meshes[name].copy()
        mesh.apply_translation(offsets.get(name, (0, 0, 0)))
        parts.append((mesh, render.BLUE if name in new else render.GREY))
    for corner in corners:      # a speck too small to see
        parts.append((trimesh.Trimesh([corner, corner + (0.01, 0, 0), corner + (0, 0.01, 0)], [[0, 1, 2]]), (1, 1, 1, 1)))
    for mesh, _ in parts:
        mesh.apply_transform(turn)
    render.picture(parts, png, camera, size)


def _draw(folder, steps, out):
    solids = hold._read(folder)[0]
    meshes = {p: _mesh(folder, p, s) for p, s in solids.items()}
    starts = {p["part"]: numpy.array(p["start"], float) for step in steps for p in step["parts"]}
    low = numpy.min([m.bounds[0] + numpy.minimum(starts[n], 0) for n, m in meshes.items()], axis=0)
    high = numpy.max([m.bounds[1] + numpy.maximum(starts[n], 0) for n, m in meshes.items()], axis=0)
    corners = [low, high]
    with tempfile.TemporaryDirectory() as work:
        frames, shown = [], []      # frames = [(png, seconds)]
        for step in steps:
            names = [p["part"] for p in step["parts"]]
            # the still picture: the new parts part way out, so that each one is seen
            with report.replacing(os.path.join(out, f"step-{step['number']}.png")) as png:
                _shot(meshes, step, {n: starts[n] * 0.6 for n in names}, shown + names, corners, png, (1000, 750))
            for name in names:
                shown.append(name)
                for i in range(SLIDE_FRAMES + 1):
                    png = os.path.join(work, f"{len(frames):05d}.png")
                    _shot(meshes, step, {name: starts[name] * (1 - i / SLIDE_FRAMES)}, shown, corners, png, (640, 480))
                    frames.append((png, 1 / FPS))
                frames[-1] = (frames[-1][0], HOLD_S)
        frames[-1] = (frames[-1][0], END_S)
        listing = os.path.join(work, "frames.txt")
        with open(listing, "w", encoding="utf-8") as f:     # report: temp dir, made by this run
            for png, seconds in frames:
                f.write(f"file '{png}'\nduration {seconds}\n")
            f.write(f"file '{frames[-1][0]}'\n")      # the concat reader drops the last duration without this
        read = ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", listing]
        gif = [*read, "-vf", f"fps={FPS},split[a][b];[a]palettegen=max_colors=64[p];[b][p]paletteuse=dither=none",
               "-loop", "0"]
        mp4 = [*read, "-vf", f"fps={FPS},format=yuv420p", "-movflags", "+faststart"]
        for command, name in ((gif, "assembly.gif"), (mp4, "assembly.mp4")):
            with report.replacing(os.path.join(out, name)) as video:
                command.append(video)       # each list runs once
                r = subprocess.run(command, capture_output=True, text=True, timeout=600)
                if r.returncode:
                    raise RuntimeError(f"ffmpeg failed: {' '.join(r.stderr.split())[-200:]}")


def main(folder):
    for program, found in (("f3d", shutil.which("f3d")), ("ffmpeg", shutil.which("ffmpeg"))):
        if not found:
            print(f"{program} not found: guide needs f3d and ffmpeg", file=sys.stderr)
            return 2
    problem = check.input_error(folder)
    if not problem:
        try:
            steps = plan(folder)
        except Exception as e:      # whatever the input was, one line and exit 2
            problem = f"{type(e).__name__}: {e}"
    if problem:
        print(problem, file=sys.stderr)
        return 2
    out = os.path.join(folder, "guide")
    try:
        report.folder(out)
    except OSError as e:
        print(f"guide not drawn: {e}", file=sys.stderr)
        return 2
    for old in glob.glob(os.path.join(glob.escape(out), "step-*.png")):
        os.remove(old)
    try:
        _draw(folder, steps, out)
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as e:
        print(f"guide not drawn: {e}", file=sys.stderr)
        return 2
    report.write_text(os.path.join(out, "guide.md"), markdown(steps))
    print(f"guide written: {os.path.join(out, 'guide.md')} ({len(steps)} steps)")
    return 0
