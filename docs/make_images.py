"""Remakes every picture in docs/images from the examples. Needs f3d, ffmpeg and Pillow. Run:  python docs/make_images.py"""
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import trimesh

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from print_engineer import check, render  # noqa: E402

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    Image = None

# the part each example is about, where the camera looks, and how far (mm) parts are shown pulled apart
EXAMPLES = {"drawer-rattle": ("drawer.stl", (-0.6, -1.0, -0.6), {"drawer.stl": (0, 20, 0)}),
            "falls-apart": ("pin.stl", (-0.7, 1.0, -0.5), {"pin.stl": (0, 0, 9), "part.stl": (0, 0, 18)}),
            "openscad-box": ("lid.stl", (-0.7, 1.0, -0.9), {"lid.stl": (0, -20, 0)})}
GIFS = ["opener.gif", "fit.gif", "hold.gif", "supports.gif"]
FPS = 12
SIZE = (720, 450)               # whole GIF frame; the bottom BAND pixels hold the label
BAND = 56
MAX_BYTES = 2_000_000


def failing(folder):
    """The parts the check names in a FAIL row."""
    result = check.run(str(folder))
    return ({c["name"].split("~")[1] for c in result["checks"] if c["status"] != "PASS"}
            | {r["part"] for r in result["hold"] if r["status"] != "PASS"})


def shot(folder, png, direction, apart, subject, red=(), size=(1200, 900)):
    parts = []
    for path in sorted(folder.glob("*.stl")):
        mesh = trimesh.load(path, force="mesh")
        mesh.apply_translation(apart.get(path.name, (0, 0, 0)))
        parts.append((mesh, render.RED if path.name in red else render.BLUE if path.name == subject else render.GREY))
    render.picture(parts, png, direction, size)


# ---- GIFs: every number on a label comes from check.run or the saved orient output, never typed

def label(row, quantity="tight"):
    """The GIF label for a check row: 'FAIL <part> <kind>: ...' with the tool's own values."""
    part, kind = row["name"].split("~")[1], row["kind"]
    if quantity == "play":                                  # the opener: play = loose
        text = f"{row['status']} {part} {kind}: play {row['loose']} mm"
        return text + (f", limit {row['limit_max']}" if row["status"] != "PASS" else "")
    text = f"{row['status']} {part} {kind}: tight {row['tight']} mm, loose {row['loose']} mm"
    return text + (f", limits {row['limit_min']}-{row['limit_max']}" if row["status"] != "PASS" else "")


def joint(folder, part):
    return next(c for c in check.run(str(folder))["checks"] if c["name"].split("~")[1] == part)


def camera(meshes, direction):
    """A fixed eye and focus that frame all `meshes` from `direction` (f3d's 30 degree view)."""
    bounds = np.vstack([m.bounds for m in meshes])
    low, high = bounds.min(axis=0), bounds.max(axis=0)
    focus = (low + high) / 2
    radius = np.linalg.norm(high - low) / 2
    d = np.asarray(direction, float) / np.linalg.norm(direction)
    eye = focus - d * radius / math.sin(math.radians(15)) * 0.8       # the sphere is loose around a box
    return eye.round(3).tolist(), focus.round(3).tolist()


def frame3d(parts, eye, focus, text, colour, work, name):
    png = Path(work) / f"{name}.png"
    render.picture_from(parts, png, eye, focus, (SIZE[0], SIZE[1] - BAND))
    return with_band(Image.open(png).convert("RGB"), text, colour)


def with_band(picture, text, colour):
    out = Image.new("RGB", SIZE, "white")
    out.paste(picture, (0, 0))
    if text:
        font = ImageFont.load_default(size=22)
        ImageDraw.Draw(out).text((SIZE[0] // 2, SIZE[1] - BAND // 2), text, fill=colour, font=font, anchor="mm")
    return out


def ink(status):
    return tuple(round(c * 255) for c in (render.RED if status == "FAIL" else render.BLUE)[:3])


def load(folder):
    return {p.name: trimesh.load(p, force="mesh") for p in sorted(Path(folder).glob("*.stl"))}


def opener(work):
    """Drawer: before (red, FAIL) 2 s; slides out 1 s; the fixed drawer slides in 1 s; PASS held 2.5 s."""
    name = "drawer-rattle"
    subject, direction, _ = EXAMPLES[name]
    before, after = (ROOT / "examples" / name / d for d in ("before", "after"))
    rows = joint(before, subject), joint(after, subject)
    motion = json.loads((before / "assembly.json").read_text())["motion"][subject]
    axis = np.eye(3)["xyz".index(motion["axis"])] * motion["travel"] * motion.get("sign", 1)
    meshes = load(before), load(after)
    out_pos = meshes[0][subject].copy().apply_translation(axis)
    eye, focus = camera([*meshes[0].values(), out_pos], direction)

    def scene(i, t, colour):
        return [(m.copy().apply_translation(axis * t) if n == subject else m, colour if n == subject else render.GREY)
                for n, m in meshes[i].items()]

    fail, ok = label(rows[0], "play"), label(rows[1], "play")
    frames = [frame3d(scene(0, 0, render.RED), eye, focus, fail, ink("FAIL"), work, "o0")] * 24
    frames += [frame3d(scene(0, (k + 1) / 12, render.RED), eye, focus, fail, ink("FAIL"), work, f"out{k}") for k in range(12)]
    frames += [frame3d(scene(1, 1 - (k + 1) / 12, render.RED), eye, focus, "", None, work, f"in{k}") for k in range(11)]
    frames += [frame3d(scene(1, 0, render.BLUE), eye, focus, ok, ink("PASS"), work, "o1")] * 31
    return frames


def section(mesh, y):
    """The (x, z) outline of `mesh` cut across y, as shapely polygons."""
    flip = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1.0]])
    planar, _ = mesh.section(plane_origin=[0, y, 0], plane_normal=[0, 1, 0]).to_2D(to_2D=flip)
    return planar.polygons_full


def fit(work):
    """Box and lid end-on, cut at mid-length of the slide. Only the +x side gap is drawn 10x: the box's +x wall
    moves so that gap equals 10 x the tool's printed `tight` (an overlap when it is below 0).
    Before 2 s, change 1 s, after 3.5 s."""
    import shapely
    from shapely.ops import unary_union
    name = "openscad-box"
    subject = EXAMPLES[name][0]
    before, after = (ROOT / "examples" / name / d for d in ("before", "after"))
    rows = joint(before, subject), joint(after, subject)
    meshes = load(after)
    lid_mesh = meshes[subject]
    y = (lid_mesh.bounds[0, 1] + lid_mesh.bounds[1, 1]) / 2
    lid = unary_union(section(lid_mesh, y))
    box = unary_union(section(meshes[rows[1]["a"]], y))

    def moved(shift):
        """The box with every corner right of the middle moved sideways: its +x wall shifts, the floor stretches."""
        return shapely.transform(box, lambda c: np.column_stack([np.where(c[:, 0] > 0, c[:, 0] + shift, c[:, 0]), c[:, 1]]))

    right = shapely.box(0, -1e3, 1e3, 1e3)                 # the gap is measured on the +x side only

    def gap(shifted):
        return lid.intersection(right).distance(shifted.intersection(right))

    real = gap(box)
    rate = (gap(moved(0.01)) - real) / 0.01                 # gap change per mm of wall move
    left, bottom, right, top = box.bounds
    scale = (SIZE[0] - 120) / (right - left + 4)
    origin = (SIZE[0] / 2 - (left + right) / 2 * scale, (SIZE[1] - BAND) / 2 + (bottom + top) / 2 * scale)

    def draw(polygon, canvas, fill):
        for p in getattr(polygon, "geoms", [polygon]):
            if p.is_empty or p.geom_type != "Polygon":
                continue
            canvas.polygon([(origin[0] + x * scale, origin[1] - z * scale) for x, z in p.exterior.coords], fill=fill)

    def picture(tight, text, status):
        shown = moved((10 * tight - real) / rate)
        image = Image.new("RGB", (SIZE[0], SIZE[1] - BAND), "white")
        canvas = ImageDraw.Draw(image)
        draw(shown, canvas, tuple(round(c * 255) for c in render.GREY[:3]))
        draw(lid, canvas, ink("FAIL" if tight < 0 else "PASS"))
        draw(lid.intersection(shown), canvas, (120, 10, 10))
        font = ImageFont.load_default(size=18)
        canvas.text((SIZE[0] - 12, 12), "+x side gap drawn 10x wide", fill=(90, 90, 90), font=font, anchor="ra")
        return with_band(image, text, ink(status) if status else None)

    t0, t1 = rows[0]["tight"], rows[1]["tight"]
    frames = [picture(t0, label(rows[0]), rows[0]["status"])] * 24
    frames += [picture(t0 + (t1 - t0) * (k + 1) / 12, "", None) for k in range(11)]
    frames += [picture(t1, label(rows[1]), rows[1]["status"])] * 43
    return frames


def arrows(image, direction, status):
    """Six small arrows, one per pushed direction, seen from the camera: red where the part is free."""
    d = np.asarray(direction, float) / np.linalg.norm(direction)
    right = np.cross(d, [0, 0, 1])
    right /= np.linalg.norm(right)
    up = np.cross(right, d)
    canvas, font = ImageDraw.Draw(image), ImageFont.load_default(size=16)
    centre = np.array([80.0, 90.0])
    for name, ok in status.items():
        axis = np.eye(3)["xyz".index(name[1])] * (1 if name[0] == "+" else -1)
        tip = centre + 46 * np.array([axis @ right, -(axis @ up)])
        colour = ink("PASS" if ok else "FAIL")
        canvas.line([tuple(centre), tuple(tip)], fill=colour, width=4)
        side = (tip - centre) / (np.linalg.norm(tip - centre) or 1)
        normal = np.array([-side[1], side[0]])
        canvas.polygon([tuple(tip + side * 8), tuple(tip + normal * 6), tuple(tip - normal * 6)], fill=colour)
        canvas.text(tuple(tip + side * 20), name, fill=colour, font=font, anchor="mm")
    return image


def hold(work):
    """Pin: before 2 s it lifts out along its free direction; 1 s swap to the after assembly (the part above comes
    down); after 3.5 s it does not move. Base and part are drawn see-through so the pin shows."""
    name = "falls-apart"
    subject, direction, _ = EXAMPLES[name]
    before, after = (ROOT / "examples" / name / d for d in ("before", "after"))
    rows = [[r for r in check.run(str(f))["hold"] if r["part"] == subject and r["step"] == "covers_off"]
            for f in (before, after)]
    free = [r for r in rows[0] if r["status"] == "FAIL"]
    if len(free) != 1 or any(r["status"] != "PASS" for r in rows[1]):
        raise SystemExit(f"hold.gif shows one free direction before and none after; the check says {free}")
    way = free[0]["direction"]
    held_by = ", ".join(rows[1][0]["held_by"])
    meshes = load(before), load(after)
    pin = meshes[0][subject]
    lift = np.eye(3)["xyz".index(way[1])] * (1 if way[0] == "+" else -1) * (pin.extents.max() + 4)
    drop = np.array([0, 0, meshes[1]["part.stl"].extents[2] + 4])
    eye, focus = camera([*meshes[1].values(), pin.copy().apply_translation(lift),
                         meshes[1]["part.stl"].copy().apply_translation(drop)], direction)
    see_through = render.GREY[:3] + (0.35,)

    def scene(i, pin_move, part_move=0.0):
        out = []
        for n, m in meshes[i].items():
            if n == subject:
                out.append((m.copy().apply_translation(lift * pin_move), render.RED if i == 0 else render.BLUE))
            else:
                out.append((m.copy().apply_translation(drop * part_move) if n == "part.stl" else m, see_through))
        return out

    fail_text = f"FAIL hold: {subject} free along {way}"
    ok_text = f"PASS hold: {subject} held by {held_by}"
    status = [{r["direction"]: r["status"] == "PASS" for r in rs} for rs in rows]

    def frame(parts, text, state, key):
        image = frame3d(parts, eye, focus, text, ink(state) if text else None, work, key)
        return arrows(image, direction, status[0 if state == "FAIL" else 1]) if text else image

    frames = [frame(scene(0, min(1, k / 12)), fail_text, "FAIL", f"h{k}") for k in range(13)]
    frames += [frames[-1]] * 11
    frames += [frame(scene(1, 0, 1 - (k + 1) / 12), "", None, f"s{k}") for k in range(11)]
    frames += [frame(scene(1, 0), ok_text, "PASS", "held")] * 43
    return frames


def orient_rows():
    """The saved orient run (OrcaSlicer is not needed to rebuild the GIF): [(up, result, support blocks)], best first."""
    lines = (ROOT / "examples" / "openscad-box" / "expected-orient.txt").read_text().splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("up "))
    return [tuple(line.split()[:3]) for line in lines[start + 1:] if line[:1] in "+-"]


def supports(work):
    """The lid in each of its six ways up, best last: 0.8 s each, the best held 1.5 s more."""
    name = "openscad-box"
    subject, direction, _ = EXAMPLES[name]
    lid = trimesh.load(ROOT / "examples" / name / "after" / subject, force="mesh")
    rows = orient_rows()[::-1]
    poses = []
    for up, _, _ in rows:
        vector = np.eye(3)["xyz".index(up[1])] * (1 if up[0] == "+" else -1)
        mesh = lid.copy().apply_transform(trimesh.geometry.align_vectors(vector, [0, 0, 1]))
        centre = (mesh.bounds[0] + mesh.bounds[1]) / 2
        mesh.apply_translation([-centre[0], -centre[1], -mesh.bounds[0, 2]])
        poses.append(mesh)
    reach = max(np.abs(m.bounds[:, :2]).max() for m in poses) + 6
    bed = trimesh.creation.box([2 * reach, 2 * reach, 1.0]).apply_translation([0, 0, -0.5])
    eye, focus = camera([*poses, bed], direction)
    frames, shown = [], 0
    for k, ((up, result, blocks), mesh) in enumerate(zip(rows, poses)):
        last = k == len(rows) - 1
        text = f"{up} {result} {blocks} support blocks" + (": best way up" if last else "")
        image = frame3d([(bed, render.GREY), (mesh, render.RED if result == "FAIL" else render.BLUE)],
                        eye, focus, text, ink(result), work, f"up{k}")
        count = round((k + 1) * 0.8 * FPS) - shown + (round(1.5 * FPS) if last else 0)
        frames += [image] * count
        shown += round((k + 1) * 0.8 * FPS) - shown
    return frames


def gif(frames, path, ffmpeg):
    """Frames at FPS into a looping GIF; over MAX_BYTES: 128 colours, then 64, then 600 px wide. Never cuts time."""
    with tempfile.TemporaryDirectory() as work:
        for i, image in enumerate(frames):
            image.save(Path(work) / f"{i:04d}.png")
        for colours, width in ((256, SIZE[0]), (128, SIZE[0]), (64, SIZE[0]), (64, 600)):
            scale = "" if width == SIZE[0] else f"scale={width}:-1:flags=lanczos,"
            command = [ffmpeg, "-v", "error", "-y", "-framerate", str(FPS), "-i", str(Path(work) / "%04d.png"),
                       "-vf", f"{scale}split[a][b];[a]palettegen=max_colors={colours}:stats_mode=full[p];"
                              "[b][p]paletteuse=dither=bayer:bayer_scale=5", "-loop", "0", str(path)]
            r = subprocess.run(command, capture_output=True, text=True)
            if r.returncode:
                raise RuntimeError(f"ffmpeg failed: {r.stderr[-300:]}")
            if path.stat().st_size <= MAX_BYTES:
                return
    raise SystemExit(f"{path.name} is still over {MAX_BYTES} bytes at 64 colours and 600 px")


def main():
    for program, found in (("f3d", shutil.which("f3d")), ("ffmpeg", shutil.which("ffmpeg"))):
        if not found:
            print(f"{program} not found", file=sys.stderr)
            return 2
    if Image is None:
        print("Pillow not found: pip install -e '.[test]'", file=sys.stderr)
        return 2
    out = ROOT / "docs" / "images"
    for name, (subject, direction, apart) in EXAMPLES.items():
        for design in ("before", "after"):
            folder = ROOT / "examples" / name / design
            shot(folder, out / f"{name}-{design}.png", direction, apart, subject, failing(folder))
    with tempfile.TemporaryDirectory() as work:
        for name, make in zip(GIFS, (opener, fit, hold, supports)):
            gif(make(work), out / name, shutil.which("ffmpeg"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
