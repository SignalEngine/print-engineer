"""Remakes every picture in docs/images from the examples. Needs f3d, ffmpeg and Pillow. Run:  python docs/make_images.py"""
import html
import json
import math
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import textwrap
import types
from pathlib import Path

import numpy as np
import trimesh

from make_site_data import WORDS

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from print_engineer import check, guide, hold as holding, render, view  # noqa: E402
from print_engineer.parts import cable_channel, catch, glue_key, pivot  # noqa: E402

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    Image = None

# the part each example is about, where the camera looks, and how far (mm) parts are shown pulled apart
EXAMPLES = {"drawer-rattle": ("drawer.stl", (-0.6, -1.0, -0.6), {"drawer.stl": (0, 20, 0)}),
            "falls-apart": ("pin.stl", (-0.7, 1.0, -0.5), {"pin.stl": (0, 0, 9), "part.stl": (0, 0, 18)}),
            "openscad-box": ("lid.stl", (-0.7, 1.0, -0.9), {"lid.stl": (0, -20, 0)})}
GIFS = ["opener.gif", "fit.gif", "hold.gif", "supports.gif", "process.gif", "wayin.gif"]
FPS = 25                        # 40 ms a frame
SIZE = (720, 450)               # whole GIF frame; the bottom BAND pixels hold the label
BAND = 56
MAX_BYTES = 2_500_000
# style colours
BG = (0.97, 0.97, 0.96)         # #f7f7f5
BG_PIXEL = (247, 247, 245)
LIGHT = 2.2                     # f3d light intensity: at 1.0 the orange reads brown
GREY = (0.82, 0.83, 0.85, 1.0)  # parts not being checked
ORANGE = (1.0, 0.33, 0.10, 1.0)  # the part being checked, when it passes
RED = (0.84, 0.15, 0.12, 1.0)   # the part being checked, when it fails
INK = (20, 20, 20)
PILLS = {"PASS": ((20, 92, 52), (220, 239, 227)), "FAIL": ((138, 35, 0), (255, 228, 217))}   # text, fill
FONTS = ROOT / "docs" / "fonts"
REQUEST = ROOT / "examples" / "from-a-request"


def mono(size):
    return ImageFont.truetype(str(FONTS / "IBMPlexMono-Medium.ttf"), size)


def heading(size):
    font = ImageFont.truetype(str(FONTS / "SpaceGrotesk.ttf"), size)
    font.set_variation_by_name("Bold")
    return font


def secs(seconds):
    return round(seconds * FPS)


def eased(seconds):
    """Progress through a move, one value a frame, up to 1: cubic ease-in-out."""
    n = secs(seconds)
    steps = ((k + 1) / n for k in range(n))
    return [4 * t ** 3 if t < 0.5 else 1 - (2 - 2 * t) ** 3 / 2 for t in steps]


def failing(folder):
    """The parts the check names in a FAIL row."""
    result = check.run(str(folder))
    return ({c["name"].split("~")[1] for c in result["checks"] if c["status"] != "PASS"}
            | {r["part"] for r in result["hold"] if r["status"] == "FAIL"})


def shot(folder, png, direction, apart, subject, red=(), size=(1200, 900)):
    parts = []
    for path in sorted(folder.glob("*.stl")):
        mesh = trimesh.load(path, force="mesh")
        mesh.apply_translation(apart.get(path.name, (0, 0, 0)))
        parts.append((mesh, RED if path.name in red else ORANGE if path.name == subject else GREY))
    render.picture(parts, png, direction, size, BG, LIGHT)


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


def camera(meshes, direction, back=0.8):
    """A fixed eye and focus that frame all `meshes` from `direction` (f3d's 30 degree view)."""
    bounds = np.vstack([m.bounds for m in meshes])
    low, high = bounds.min(axis=0), bounds.max(axis=0)
    focus = (low + high) / 2
    radius = np.linalg.norm(high - low) / 2
    d = np.asarray(direction, float) / np.linalg.norm(direction)
    eye = focus - d * radius / math.sin(math.radians(15)) * back      # the sphere is loose around a box
    return eye.round(3).tolist(), focus.round(3).tolist()


def frame3d(parts, eye, focus, text, work, name):
    png = Path(work) / f"{name}.png"
    render.picture_from(parts, png, eye, focus, (SIZE[0], SIZE[1] - BAND), BG, LIGHT)
    return with_band(Image.open(png).convert("RGB"), text)


def with_band(picture, text):
    """The picture with its label below. A first word of PASS or FAIL is drawn as a coloured pill."""
    out = Image.new("RGB", SIZE, BG_PIXEL)
    out.paste(picture, (0, 0))
    if not text:
        return out
    draw = ImageDraw.Draw(out)
    status, _, rest = text.partition(" ")
    if status not in PILLS:
        status, rest = "", text
    for size in range(22, 9, -1):               # the largest size at which the whole label fits
        bold, plain = heading(size), mono(size)
        pill = draw.textlength(status, font=bold) + 20 if status else 0
        gap = 10 if status else 0
        width = pill + gap + draw.textlength(rest, font=plain)
        if width <= SIZE[0] - 16:
            break
    x, y = (SIZE[0] - width) / 2, SIZE[1] - BAND // 2
    if status:
        colour, fill = PILLS[status]
        draw.rounded_rectangle([x, y - 17, x + pill, y + 17], radius=10, fill=fill)
        draw.text((x + pill / 2, y), status, fill=colour, font=bold, anchor="mm")
    draw.text((x + pill + gap, y), rest, fill=INK, font=plain, anchor="lm")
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
        return [(m.copy().apply_translation(axis * t) if n == subject else m, colour if n == subject else GREY)
                for n, m in meshes[i].items()]

    fail, ok = label(rows[0], "play"), label(rows[1], "play")
    frames = [frame3d(scene(0, 0, RED), eye, focus, fail, work, "o0")] * secs(2)
    frames += [frame3d(scene(0, t, RED), eye, focus, fail, work, f"out{k}") for k, t in enumerate(eased(1))]
    frames += [frame3d(scene(1, 1 - t, ORANGE), eye, focus, "", work, f"in{k}") for k, t in enumerate(eased(1)[:-1])]
    frames += [frame3d(scene(1, 0, ORANGE), eye, focus, ok, work, "o1")] * secs(31 / 12)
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

    def picture(tight, text):
        shown = moved((10 * tight - real) / rate)
        image = Image.new("RGB", (SIZE[0], SIZE[1] - BAND), BG_PIXEL)
        canvas = ImageDraw.Draw(image)
        draw(shown, canvas, tuple(round(c * 255) for c in GREY[:3]))
        draw(lid, canvas, tuple(round(c * 255) for c in (RED if tight < 0 else ORANGE)[:3]))
        draw(lid.intersection(shown), canvas, (120, 10, 10))
        font = mono(16)
        canvas.text((SIZE[0] - 12, 12), "+x side gap drawn 10x wide", fill=(90, 90, 90), font=font, anchor="ra")
        return with_band(image, text)

    t0, t1 = rows[0]["tight"], rows[1]["tight"]
    frames = [picture(t0, label(rows[0]))] * secs(2)
    frames += [picture(t0 + (t1 - t0) * t, "") for t in eased(1)[:-1]]
    frames += [picture(t1, label(rows[1]))] * secs(43 / 12)
    return frames


def arrows(image, direction, status):
    """Six small arrows, one per pushed direction, seen from the camera: red where the part is free."""
    d = np.asarray(direction, float) / np.linalg.norm(direction)
    right = np.cross(d, [0, 0, 1])
    right /= np.linalg.norm(right)
    up = np.cross(right, d)
    canvas, font = ImageDraw.Draw(image), mono(14)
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
                         meshes[1]["part.stl"].copy().apply_translation(drop)], direction, 1.1)
    see_through = GREY[:3] + (0.35,)

    def scene(i, pin_move, part_move=0.0):
        out = []
        for n, m in meshes[i].items():
            if n == subject:
                out.append((m.copy().apply_translation(lift * pin_move), RED if i == 0 else ORANGE))
            else:
                out.append((m.copy().apply_translation(drop * part_move) if n == "part.stl" else m, see_through))
        return out

    fail_text = f"FAIL hold: {subject} free along {way}"
    ok_text = f"PASS hold: {subject} held by {held_by}"
    status = [{r["direction"]: r["status"] == "PASS" for r in rs} for rs in rows]

    def frame(parts, text, state, key):
        image = frame3d(parts, eye, focus, text, work, key)
        return arrows(image, direction, status[0 if state == "FAIL" else 1]) if text else image

    frames = [frame(scene(0, t), fail_text, "FAIL", f"h{k}") for k, t in enumerate([0.0, *eased(1)])]
    frames += [frames[-1]] * secs(11 / 12)
    frames += [frame(scene(1, 0, 1 - t), "", None, f"s{k}") for k, t in enumerate(eased(1)[:-1])]
    frames += [frame(scene(1, 0), ok_text, "PASS", "held")] * secs(43 / 12)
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
        text = f"{result} {up} {blocks} support blocks" + (": best way up" if last else "")
        image = frame3d([(bed, GREY), (mesh, RED if result == "FAIL" else ORANGE)],
                        eye, focus, text, work, f"up{k}")
        count = round((k + 1) * 0.8 * FPS) - shown + (round(1.5 * FPS) if last else 0)
        frames += [image] * count
        shown += round((k + 1) * 0.8 * FPS) - shown
    return frames


def on_bed(mesh, up):
    """`mesh` turned so the vector `up` points to +z, centred, resting on z = 0."""
    mesh = mesh.copy().apply_transform(trimesh.geometry.align_vectors(up, [0, 0, 1]))
    centre = (mesh.bounds[0] + mesh.bounds[1]) / 2
    return mesh.apply_translation([-centre[0], -centre[1], -mesh.bounds[0, 2]])


def bed_for(meshes):
    reach = max(np.abs(m.bounds[:, :2]).max() for m in meshes) + 6
    return trimesh.creation.box([2 * reach, 2 * reach, 1.0]).apply_translation([0, 0, -0.5])


def process(work):
    """The five steps, about 1.5 s a card, each a hard cut so step titles never overlap."""
    design = REQUEST / "design"
    steps = sorted((design / "guide").glob("step-*.png"), key=lambda p: int(p.stem.split("-")[1]))
    if not steps:
        raise SystemExit(f"process.gif: no step-*.png in {design / 'guide'}")
    top, height = 70, SIZE[1] - BAND - 70        # under the title, above the label

    def card(title, body=None, text=""):
        image = Image.new("RGB", (SIZE[0], SIZE[1] - BAND), BG_PIXEL)
        if body:
            image.paste(body, ((SIZE[0] - body.width) // 2, top + (height - body.height) // 2))
        ImageDraw.Draw(image).text((24, 24), title, fill=INK, font=heading(30), anchor="la")
        return with_band(image, text)

    def scene(name, parts, eye, focus):
        png = Path(work) / f"{name}.png"
        render.picture_from(parts, png, eye, focus, (SIZE[0], height), BG, LIGHT)
        return Image.open(png).convert("RGB")

    lines = (REQUEST / "request.txt").read_text(encoding="utf-8").split("\n\n")[0].splitlines()
    wrapped = "\n".join("\n".join(textwrap.wrap(line, 52)) for line in lines)
    words = Image.new("RGB", (SIZE[0] - 48, height), BG_PIXEL)
    ImageDraw.Draw(words).multiline_text((0, 8), wrapped, fill=INK, font=mono(20), spacing=10)

    meshes = load(design)
    eye, focus = camera(list(meshes.values()), (-0.7, 1.0, -0.5), 1.1)
    assembled = scene("assembled", [(m, GREY) for m in meshes.values()], eye, focus)

    result = check.run(str(design))
    bad = ([c["name"].split("~")[1] for c in result["checks"] if c["status"] != "PASS"]
           + [r["part"] for r in result["hold"] if r["status"] != "PASS"])
    verdict = f"FAIL {bad[0]}" if bad else "PASS fit, hold, way in"

    saved = json.loads((design / "sweep.json").read_text(encoding="utf-8"))["parts"]["box.stl"]
    best = saved["rows"][saved["winner"]]
    way = next(o["name"] for o in saved["orientations"] if o["up"] == best["up"])
    box = on_bed(meshes["box.stl"], best["up"])
    bed = bed_for([box])
    printed = scene("printed", [(bed, GREY), (box, ORANGE)], *camera([box, bed], (-0.7, 1.0, -0.8), 1.1))
    print_text = f"best way up: {way} · supports {best['supports']} · {best['hours']} h · {best['grams']} g"

    def fitted(path):
        image = Image.open(path).convert("RGBA")
        image.thumbnail((SIZE[0] - 48, height))
        white = Image.alpha_composite(Image.new("RGBA", image.size, "white"), image)
        mask = Image.new("L", image.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, image.width - 1, image.height - 1], radius=12, fill=255)
        flat = Image.new("RGB", image.size, BG_PIXEL)
        flat.paste(white, (0, 0), mask)
        return flat

    cards = [[card("1 Describe it", words)] * secs(1.5),
             [card("2 Draw it", assembled)] * secs(1.5),
             [card("3 Check it", assembled, verdict)] * secs(1.5),
             [card("4 Print it", printed, print_text)] * secs(1.5),
             [image for path in steps for image in [card("5 Build it", fitted(path))] * secs(0.5)]]
    frames = []
    for shown in cards:
        frames += shown
    return frames


def wayin(work):
    """The fixed drawer unit goes together: each step's parts slide in (orange), then stay (grey)."""
    folder = ROOT / "examples" / "drawer-rattle" / "after"
    assembly = json.loads((folder / "assembly.json").read_text(encoding="utf-8"))
    meshes = load(folder)
    steps = [[a if isinstance(a, str) else a["part"] for a in step["add"]] for step in assembly["steps"]]

    downs = {(a if isinstance(a, str) else a["part"]): step.get("down") for step in assembly["steps"] for a in step["add"]}

    def start(name):
        """Where the part comes from, relative to its place: back along its step's `down`, else out along its motion."""
        down = downs.get(name)
        if down:
            return -np.eye(3)["xyz".index(down[1])] * (1 if down[0] == "+" else -1) * 40.0
        motion = assembly.get("motion", {}).get(name)
        if motion:
            return np.eye(3)["xyz".index(motion["axis"])] * motion["travel"] * motion.get("sign", 1)
        return np.array([0.0, 0.0, 40.0])

    away = [meshes[n].copy().apply_translation(start(n)) for names in steps for n in names]
    eye, focus = camera([*meshes.values(), *away], (-0.6, -1.0, -0.6), 1.1)
    frames, placed_parts = [], []
    for i, names in enumerate(steps):
        text = f"step {i + 1}: {', '.join(names)}"
        for k, t in enumerate(eased(10 / 12)):
            left = 1 - t
            parts = [(meshes[n], GREY) for n in placed_parts]
            parts += [(meshes[n].copy().apply_translation(start(n) * left), ORANGE) for n in names]
            frames.append(frame3d(parts, eye, focus, text, work, f"w{i}-{k}"))
        placed_parts += names
    bad = [r["part"] for r in check.run(str(folder))["hold"] if r["status"] != "PASS"]
    verdict = f"FAIL {bad[0]}" if bad else "PASS nothing falls out"
    return frames + [frame3d([(meshes[n], GREY) for n in placed_parts], eye, focus, verdict, work, "w-end")] * secs(1)


# the name people read; `catch` is the code name of the clip
LABELS = {"catch": "clip", "cable_channel": "cable channel", "glue_key": "glue key", "pivot": "pivot"}


def library(out, work, page=BG_PIXEL, ink=INK):
    """Four ready-made parts, two by two: first solid orange, the others pulled 8 mm along +x.
    page=None: a clear background, for the dark site."""
    size = (1200, 800)
    image = Image.new("RGB", size, page) if page else Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    for i, part in enumerate((catch, cable_channel, glue_key, pivot)):
        name = part.__name__.rsplit(".", 1)[1]
        parts = []
        for k, solid in enumerate(part.build({})["solids"].values()):
            parts.append((solid.copy().apply_translation((8 * k, 0, 0)), ORANGE if k == 0 else GREY))
        png = Path(work) / f"{name}.png"
        render.picture(parts, png, size=(600, 336), bg=BG, light=LIGHT)
        x, y = 600 * (i % 2), 400 * (i // 2)
        image.paste(Image.open(png).convert(image.mode), (x, y))
        draw.text((x + 300, y + 370), LABELS[name], fill=ink, font=mono(44), anchor="mm")
    image.save(out / "library.png")


def sweep_rows():
    """The saved slice sweep, fastest first: at most 8 ways that passed, always with the winner. Gives (rows, winner)."""
    saved = json.loads((REQUEST / "design" / "sweep.json").read_text(encoding="utf-8"))["parts"]["box.stl"]

    def key(row):
        return json.dumps(row["up"]), row["supports"], row["infill"]

    best = key(saved["rows"][saved["winner"]])
    rows = {key(r): r for r in saved["rows"] + saved["infill_rows"] if r["status"] == "PASS"}
    shown = sorted(rows.values(), key=lambda r: r["hours"])[:8]
    if best not in map(key, shown):
        shown = sorted([*shown[:7], rows[best]], key=lambda r: r["hours"])
    ways = {json.dumps(o["up"]): o["name"] for o in saved["orientations"]}
    return [dict(r, way=ways[json.dumps(r["up"])], best=key(r) == best) for r in shown]


SUPPORTS = {"none": "No supports", "normal": "Normal supports", "tree": "Tree supports"}


def sweep_page():
    """The page's own sweep list, between its markers: one group per side, each fastest first."""
    page = ROOT / "docs" / "index.html"
    rows = sweep_rows()
    longest = max(r["hours"] for r in rows)
    items = ""
    for up in dict.fromkeys(tuple(r["up"]) for r in rows):
        group = [r for r in rows if tuple(r["up"]) == up]
        k = next(k for k in range(3) if up[k])
        heading_ = "Best side down" if any(r["best"] for r in group) else f"Turned {WORDS['+-'[up[k] < 0] + 'xyz'[k]]}"
        items += f"<h3>{heading_}</h3>" + '<ol class="sweep">' + "".join(
            f'<li{" class=best" if r["best"] else ""}><span>{SUPPORTS[r["supports"]]} · {r["infill"]}% infill</span>'
            f'<b>{r["hours"]} h, {r["grams"]} g</b><i style="width:{100 * r["hours"] / longest:.0f}%"></i></li>'
            for r in group) + "</ol>"
    best = next(r for r in rows if r["best"])
    pick = (f'<p class="winner"><b>{best["hours"]} h, {best["grams"]} g</b>'
            f'The pick for this box: best side down, {SUPPORTS[best["supports"]].lower()}.</p>')
    text = page.read_text(encoding="utf-8")
    for start, end, new in (("<!-- sweep rows: written by make_images.py -->", "<!-- /sweep rows -->", items),
                            ("<!-- sweep pick -->", "<!-- /sweep pick -->", pick)):
        if start not in text or end not in text:
            raise SystemExit(f"docs/index.html has no {start} marker")
        head, rest = text.split(start, 1)
        text = head + start + new + end + rest.split(end, 1)[1]
    page.write_text(text, encoding="utf-8")


def sweep(out):
    """The saved slice sweep as bars, fastest first: only the ways that passed, the winner orange."""
    shown = sweep_rows()
    image = Image.new("RGB", (1200, 700), BG_PIXEL)
    draw = ImageDraw.Draw(image)
    draw.text((40, 36), "Best way to slice: box.stl", fill=INK, font=heading(38), anchor="la")
    longest = max(r["hours"] for r in shown)
    for i, row in enumerate(shown):
        y = 108 + 72 * i
        text = f"{row['way']} · supports {row['supports']} · infill {row['infill']}% · {row['hours']} h · {row['grams']} g"
        draw.text((40, y), text, fill=INK, font=mono(20), anchor="la")
        colour = ORANGE if row["best"] else GREY
        draw.rounded_rectangle([40, y + 30, 40 + 1120 * row["hours"] / longest, y + 52], radius=6,
                               fill=tuple(round(c * 255) for c in colour[:3]))
    image.save(out / "sweep.png")


def first_frame(source, target):
    with Image.open(source) as animation:
        animation.convert("RGB").save(target, optimize=True)


def colour(glb, subject):
    """Gives each mesh of a `view` model a page colour (`view` writes none): `subject` orange, the rest grey.
    Only the JSON chunk changes, so the animations stay as they are."""
    data = glb.read_bytes()
    size = struct.unpack_from("<I", data, 12)[0]
    doc = json.loads(data[20:20 + size])

    def linear(c):                                      # glTF colours are linear, the page colours are sRGB
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    doc["materials"] = [{"pbrMetallicRoughness": {"baseColorFactor": [*map(linear, colour[:3]), 1.0],
                                                  "metallicFactor": 0.0, "roughnessFactor": 0.6}}
                        for colour in (GREY, ORANGE)]
    if subject not in [m["name"] for m in doc["meshes"]]:
        raise SystemExit(f"{glb.name}: no mesh named {subject}")
    for mesh in doc["meshes"]:
        for primitive in mesh["primitives"]:
            primitive["material"] = int(mesh["name"] == subject)
    text = json.dumps(doc, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    rest = data[20 + size:]
    glb.write_bytes(struct.pack("<4sII", b"glTF", 2, 20 + len(text) + len(rest))
                    + struct.pack("<I4s", len(text), b"JSON") + text + rest)


def clear(draw):
    """Runs `draw` with f3d leaving the background out."""
    run = render.subprocess
    render.subprocess = types.SimpleNamespace(run=lambda command, **kw: run.run([*command, "--no-background"], **kw))
    try:
        draw()
    finally:
        render.subprocess = run


def guide_frames(folder, work):
    """The drawer guide at FPS with eased moves: the same parts, views and pauses as `print-engineer guide`."""
    solids = holding._read(str(folder))[0]
    steps = guide.plan(str(folder))
    meshes = {p: guide._mesh(str(folder), p, s) for p, s in solids.items()}
    starts = {p["part"]: np.array(p["start"], float) for step in steps for p in step["parts"]}
    corners = [np.min([m.bounds[0] + np.minimum(starts[n], 0) for n, m in meshes.items()], axis=0),
               np.max([m.bounds[1] + np.maximum(starts[n], 0) for n, m in meshes.items()], axis=0)]
    frames, shown = [], []
    for step in steps:
        for name in (p["part"] for p in step["parts"]):
            shown.append(name)
            for t in [0.0, *eased(guide.SLIDE_FRAMES / guide.FPS)]:
                png = Path(work) / f"g{len(frames):05d}.png"
                guide._shot(meshes, step, {name: starts[name] * (1 - t)}, shown, corners, str(png), (640, 480))
                frames.append(Image.open(png).convert("RGB"))
            frames += [frames[-1]] * secs(guide.HOLD_S)
    return frames + [frames[-1]] * secs(guide.END_S - guide.HOLD_S)


def guide_steps(folder, out):
    """The guide's step pictures of the from-a-request design, with a clear background."""
    solids = holding._read(str(folder))[0]
    steps = guide.plan(str(folder))
    meshes = {p: guide._mesh(str(folder), p, s) for p, s in solids.items()}
    starts = {p["part"]: np.array(p["start"], float) for step in steps for p in step["parts"]}
    corners = [np.min([m.bounds[0] + np.minimum(starts[n], 0) for n, m in meshes.items()], axis=0),
               np.max([m.bounds[1] + np.maximum(starts[n], 0) for n, m in meshes.items()], axis=0)]
    shown, pictures = [], []
    for step in steps:
        names = [p["part"] for p in step["parts"]]
        shown += names
        pictures.append(out / f"step-{step['number']}.png")
        guide._shot(meshes, step, {n: starts[n] * 0.6 for n in names}, shown, corners, str(pictures[-1]), (1000, 750))
    crop_alike(pictures)


def crop_alike(pictures, margin=24):
    """Cuts every picture to the same box: the union of what is drawn in any of them, plus `margin` px."""
    images = [Image.open(p).convert("RGBA") for p in pictures]
    boxes = [i.getchannel("A").getbbox() for i in images]
    box = (min(b[0] for b in boxes) - margin, min(b[1] for b in boxes) - margin,
           max(b[2] for b in boxes) + margin, max(b[3] for b in boxes) + margin)
    for image, path in zip(images, pictures):
        image.crop(box).save(path, optimize=True)


def versus():
    """The dock each tool made in its first run of docs/tests/3d-builds: lid open, drawer out, from the drawer's side."""
    turn = trimesh.transformations.rotation_matrix
    pictures = []
    for tool, side in (("3d-builds", -0.75), ("print-engineer", 0.75)):     # the side from which the lid hides nothing
        folder = ROOT / "docs" / "tests" / "3d-builds" / f"{tool}-1"
        pose = json.loads((folder / "pose.json").read_text(encoding="utf-8"))
        hinge, slide = pose["hinge"], np.array(pose["slide"]["direction"], float)
        front = turn(np.radians(-90) - np.arctan2(slide[1], slide[0]), [0, 0, 1])
        parts = []
        for name in pose["assembly_order"]:
            mesh = trimesh.load(folder / f"{name}.stl")
            if name == pose["lid"]:
                mesh.apply_transform(turn(np.radians(100), hinge["axis"], hinge["point"]))
            elif name == pose["drawer"]:
                mesh.apply_translation(slide * 40)
            mesh.apply_transform(front)
            parts.append((mesh, ORANGE if name in (pose["lid"], pose["drawer"]) else GREY))
        pictures.append(ROOT / "docs" / "site" / f"dock-{tool}.png")
        clear(lambda: render.picture(parts, str(pictures[-1]), (side, 1, -0.75), (1000, 800), light=LIGHT))
    crop_alike(pictures)


def site_pictures():
    """The pictures only the site shows: the guide animation, and clear-background steps and library."""
    folder = ROOT / "docs" / "site"
    with tempfile.TemporaryDirectory() as work:
        gif(guide_frames(ROOT / "examples" / "drawer-rattle" / "after", work), folder / "guide.gif", shutil.which("ffmpeg"))
        first_frame(folder / "guide.gif", folder / "guide-still.png")
        clear(lambda: guide_steps(REQUEST / "design", folder))
        clear(lambda: library(folder, work, None, (232, 234, 238)))
    versus()


def site(out):
    """What docs/index.html shows: the 3D model, the guide animation and a still for every GIF."""
    folder = ROOT / "docs" / "site"
    folder.mkdir(exist_ok=True)
    example = ROOT / "examples" / "drawer-rattle" / "after"
    with tempfile.TemporaryDirectory() as work:
        copy = Path(work) / "after"
        shutil.copytree(example, copy)
        code = view.main(str(copy))           # 2 can mean only "no viewer link", with view.glb written
        if not (copy / "view.glb").exists():
            raise SystemExit(f"print-engineer view wrote no view.glb (exit {code})")
        shutil.copyfile(copy / "view.glb", folder / "drawer.glb")
    colour(folder / "drawer.glb", EXAMPLES["drawer-rattle"][0])
    site_pictures()
    for name in GIFS:
        first_frame(out / name, out / f"{name[:-4]}-still.png")
    sweep_page()


def gif(frames, path, ffmpeg):
    """Frames at FPS into a looping GIF; over MAX_BYTES: 128 colours, then 64, then 600 px wide. Never cuts time."""
    with tempfile.TemporaryDirectory() as work:
        for i, image in enumerate(frames):
            image.save(Path(work) / f"{i:04d}.png")
        for colours, width in ((256, SIZE[0]), (128, SIZE[0]), (64, SIZE[0]), (64, 600)):
            scale = "" if width == SIZE[0] else f"scale={width}:-1:flags=lanczos,"
            command = [ffmpeg, "-v", "error", "-y", "-framerate", str(FPS), "-i", str(Path(work) / "%04d.png"),
                       "-vf", f"{scale}split[a][b];[a]palettegen=max_colors={colours}:stats_mode=diff[p];"
                              "[b][p]paletteuse=dither=sierra2_4a", "-loop", "0", str(path)]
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
        for name, make in zip(GIFS, (opener, fit, hold, supports, process, wayin), strict=True):
            gif(make(work), out / name, shutil.which("ffmpeg"))
        library(out, work)
    sweep(out)
    site(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
