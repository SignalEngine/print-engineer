"""Writes docs/site/data/ and every <!--k:NAME-->...<!--/k--> slot of docs/index.html from files under examples/.
Run:  python docs/make_site_data.py        (--check: nothing is written; fails on any text or number with no source)"""
import ast
import html
import importlib
import json
import re
import sys
from pathlib import Path

import numpy as np
import trimesh

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "docs" / "site" / "data"
PAGE = ROOT / "docs" / "index.html"
REPO = "https://github.com/SignalEngine/print-engineer"
# folder sets per example; the last set is the one the gallery shows
EXAMPLES = {"from-a-request": ["design"], "drawer-rattle": ["before", "after"], "falls-apart": ["before", "after"],
            "openscad-box": ["after"], "screwed-lid": ["design"], "shaped-pocket": ["design"], "fastener-strip": ["."]}
ORANGE = {"drawer.stl", "pin.stl", "plug.stl", "lid.stl", "insert.stl", "strip.stl"}
# the one-line request of a gallery card; an example with no description of its own gets none
REQUESTS = {"from-a-request": "request.txt"}
README_SAY = {"screwed-lid"}      # its README section opens with a sentence about the part
# the ready-made parts shown as models: folder name under print_engineer/parts
LIBRARY = ("catch", "cable_channel", "glue_key", "pivot")


def text(path):
    return (ROOT / path).read_text(encoding="utf-8")


def read(path):
    return json.loads(text(path))


def line_with(path, *needles):
    """The one line of `path` holding every needle, verbatim."""
    found = [line for line in text(path).splitlines() if all(n in line for n in needles)]
    if not found:
        raise SystemExit(f"{path}: no line with {needles}")
    return {"v": found[0], "src": path, "kind": "line"}


def word(value, path, *needles):
    """A value that stands on a line of `path`."""
    return {"v": str(value), "src": path, "kind": "word", "at": line_with(path, *needles)["v"]}


def count(pattern):
    return {"v": str(len(list(ROOT.glob(pattern)))), "src": pattern, "kind": "count"}


def first_sentence(path):
    if path.endswith(".py"):
        doc = ast.get_docstring(ast.parse(text(path))).split("\n")[0]
        value = re.split(r"(?<=\.)\s", doc)[0]
    else:
        value = text(path).split("\n")[0]
    return {"v": value, "src": path, "kind": "part"}


def plain(markdown):
    """Markdown as it reads: links keep their words, code keeps its text."""
    return re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", markdown).replace("`", "")


def readme_sentence(name):
    """First sentence of the README paragraph, right under a heading, that links this example."""
    for block in re.findall(r"^#+ [^\n]*\n\n((?:[^\n]+\n)+)", text("README.md"), flags=re.M):
        if f"](examples/{name}/" in block:
            return {"v": re.split(r"(?<=\.)\s", plain(block).replace("\n", " "))[0], "src": "README.md", "kind": "md"}
    raise SystemExit(f"README.md has no paragraph for {name}")


def hold_total(path):
    """The total of the "0/27 hold rows failed" text; the page says "all pass", so any failure stops the build."""
    failed, total = re.search(r"(\d+)/(\d+) hold rows failed", line_with(path, "hold rows")["v"]).groups()
    if failed != "0":
        raise SystemExit(f"{path}: {failed} hold rows failed, the page cannot say all pass")
    return total


def orient_rows():
    """The saved orient table: [(up, result, supports, verbatim line)]."""
    lines = text("examples/openscad-box/expected-orient.txt").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("up "))
    return [(*line.split()[:3], line) for line in lines[start + 1:] if line[:1] in "+-"]


def content():
    """Every text and number the page takes from the examples, each with where it came from."""
    a, d = "examples/from-a-request", "examples/from-a-request/design"
    out = f"{a}/expected.txt"
    holds = read(f"{d}/check.json")["hold"]
    up = read(f"{d}/print.json")["parts"]["lid.stl"]["up"]
    axis = next(i for i, v in enumerate(up) if v)
    c = {
        "gap": word(read(f"{d}/check.json")["checks"][0]["gap"], f"{d}/check.json", '"gap"'),
        "parts_n": count(f"{d}/*.stl"),
        "dirs_n": {"v": str(len({r["direction"] for r in holds})), "src": f"{d}/check.json", "kind": "directions"},
        "plates_n": count(f"{d}/print-projects/*.3mf"),
        "lid_up": {"v": ("-" if up[axis] < 0 else "+") + "xyz"[axis], "src": f"{d}/print.json", "kind": "up"},
        "hold_n": word(hold_total(out), out, "hold rows"),
        "quote": {"v": "a pin hinge box with a captive pin", "src": f"{a}/request.txt", "kind": "part"},
        "request": first_sentence(f"{a}/request.txt"),
    }
    request = [line for line in text(f"{a}/request.txt").splitlines() if line and not line.endswith(":")]
    for i, line in enumerate(request):
        c[f"req{i}"] = {"v": line, "src": f"{a}/request.txt", "kind": "line"}
    c.update({
        "fit_pin_box": line_with(out, "pin.stl~box.stl"),
        "fit_pin_lid": line_with(out, "pin.stl~lid.stl"),
        "fit_plug": line_with(out, "plug.stl~box.stl"),
        "fit_box_lid": line_with(out, "box.stl~lid.stl"),
        "run_summary": line_with(out, "checks passed"),
    })
    drawer, falls = "examples/drawer-rattle/expected.txt", "examples/falls-apart/expected.txt"
    c.update({
        "drawer_fail": line_with(drawer, "FAIL torso.stl~drawer.stl"),
        "drawer_pass": line_with(drawer, "PASS torso.stl~drawer.stl"),
        "drawer_play": word(re.search(r"loose=([\d.]+)", line_with(drawer, "FAIL torso.stl~drawer.stl")["v"])[1],
                             drawer, "FAIL torso.stl~drawer.stl"),
        "falls_fail": line_with(falls, "FAIL hold", "covers_off"),
        "falls_pass": line_with(falls, "PASS: 2/2"),
        "pocket_summary": line_with("examples/shaped-pocket/expected.txt", "checks passed"),
    })
    rows = orient_rows()
    best = min((r for r in rows if r[1] == "PASS"), key=lambda r: int(r[2]))
    table = "examples/openscad-box/expected-orient.txt"
    c["best_line"] = {"v": best[3], "src": table, "kind": "line"}
    c["best_up"] = word(best[0], table, best[3])
    c["best_n"] = word(best[2], table, best[3])
    for i, (up_name, result, n, line) in enumerate(rows):
        c[f"row{i}_up"] = word(up_name, table, line)
        c[f"row{i}_n"] = word(n, table, line)
    guide = f"{d}/guide/guide.md"
    for i, line in enumerate(line for line in text(guide).splitlines() if "move it in" in line):
        c[f"guide{i}"] = {"v": line.lstrip("- "), "src": guide, "kind": "part"}
    for name, sets in EXAMPLES.items():
        folder = f"examples/{name}" + ("" if sets[-1] == "." else f"/{sets[-1]}")
        c[f"n_{name}"] = count(f"{folder}/*.stl")
        if name in README_SAY:
            c[f"say_{name}"] = readme_sentence(name)
        elif name in REQUESTS:
            c[f"say_{name}"] = first_sentence(f"examples/{name}/{REQUESTS[name]}")
    versus = "docs/tests/3d-builds/README.md"
    for key, row in (("dock", "| Raspberry Pi dock: "), ("g", "plastic used"), ("t", "Change to that stand: time")):
        ours, theirs = (re.match(r"[\d.]+", cell.strip())[0] for cell in line_with(versus, row)["v"].split("|")[3:1:-1])
        c[f"vs_{key}_3db"], c[f"vs_{key}_pe"] = word(theirs, versus, row), word(ours, versus, row)
    return c


# the name people read for each example; the slug stays only in the GitHub link
TITLES = {"from-a-request": "Hinged box", "drawer-rattle": "Body with a sliding drawer", "falls-apart": "Part held by a pin",
          "openscad-box": "Sliding-lid box", "screwed-lid": "Box with a screwed lid", "shaped-pocket": "Motor holder",
          "fastener-strip": "Screw test strip"}


# cards whose files have no plain sentence
CARD_SAY = {"drawer-rattle": "The check caught a rattling drawer. The fixed one slides without rattling.",
            "falls-apart": "The check caught a pin that could lift out, before anything was printed.",
            "shaped-pocket": "A motor-like insert sits in a shaped pocket. A glued lid keeps it in.",
            "fastener-strip": "Numbered holes. Print it once to see which size fits your screws.",
            "openscad-box": "Drawn in OpenSCAD. The checks read STL files, so your own CAD works too."}


# what the check caught, said in the hero caption after the title
CAUGHT = {"drawer-rattle": "loose drawer caught", "falls-apart": "loose pin caught"}


def caught(name):
    return f' data-caught="{CAUGHT[name]}"' if name in CAUGHT else ""


# the plain line under each result: brain-approved patterns; a line with none shows none. [..] is the large figure
CAPTIONS = {
    "fit_pin_box": "{gap} mm gap: turns freely, no wobble",
    "fit_pin_lid": "{gap} mm gap: turns freely, no wobble",
    "fit_box_lid": "{gap} mm gap: turns freely, no wobble",
    "run_summary": "nothing slides or falls out, also with the lid off. Each part has a straight way in, in build order",
    "drawer_fail": "[{play} mm] loose: it rattles",
    "drawer_pass": "[{play} mm] loose at most: it slides",
    "falls_fail": "the pin lifts out",
    "falls_pass": "nothing slides or falls out, also with the lid off",
    "pocket_summary": "each part has a straight way in, in build order",
    "fit_plug": "",
}
JOINT = {"rotate": "turning fit", "slide": "sliding fit", "glue": "glued joint"}
PART = {"torso": "body"}                                    # the name the page uses; other parts keep their own
OPEN = {"+z": "above", "-z": "below"}                       # the side with nothing to hold the part
WORDS = {"+z": "top up", "-z": "upside down", "+x": "on its right side", "-x": "on its left side",
         "+y": "on its back", "-y": "on its front"}


def short(line):
    """(status, short form, {gap, play}) of one check line; every number is cut from the line itself."""
    summary = re.match(r"(PASS|FAIL|WARN|NOTE|SKIP): (\d+/\d+ checks passed)", line)
    if summary:
        return summary[1], summary[2], {}
    loose = re.match(r"(FAIL) hold \S+ (\S+?)\.stl ([+-][xyz]) ", line)
    if loose:
        return loose[1], f"{loose[2]} · nothing holds it from {OPEN[loose[3]]}", {}
    m = re.match(r"(PASS|FAIL|WARN|NOTE|SKIP) (\S+?)\.stl~(\S+?)\.stl (\w+)(/\w+)? ", line)
    if not m:
        raise SystemExit(f"no short form for: {line}")
    status, a, b, kind, _ = m.groups()
    a, b = PART.get(a, a), PART.get(b, b)
    found = {k: v[1] for k, p in (("gap", r" gap=([\d.]+)"), ("play", r" loose=([\d.]+)")) if (v := re.search(p, line))}
    number = next((f" · {found[k]} mm {'gap' if k == 'gap' else 'loose'}" for k in (("gap",) if kind == "rotate" else ("play", "gap")) if k in found), "")
    if kind == "glue" and "gap" in found:                   # a glued joint does not move, so it has no play
        number = f" · {found['gap']} mm gap"
    return status, f"{a} and {b} · {JOINT[kind]}{number}", found


def result(c, key):
    raw = c[key]["v"]
    status, form, found = short(raw)
    glued = " glued" in form                                 # a glued joint does not move, so it needs no gap
    caption = "glued joint, no gap needed" if glued else html.escape(CAPTIONS[key].format(**found), quote=False)
    caption = re.sub(r"\[(.+?)\]", r'<b class="big">\1</b>', caption)
    if "{play}" in CAPTIONS[key]:                           # the caption says the number, so the short form does not
        form = form.rsplit(" · ", 1)[0]
    return (f'<li class="{status.lower()}" title="{html.escape(raw)}"><code><b class="badge">{status}</b>'
            f'<span class="short">{html.escape(form, quote=False)}</span></code>'
            + (f"<small>{caption}</small>" if caption else "")
            + f'<details><summary>full check line</summary><code>{html.escape(raw, quote=False)}</code></details></li>')


def unsourced(c):
    """The entries whose value is not in the file they name."""
    bad = []
    for key, e in c.items():
        v, src, kind = e["v"], e["src"], e["kind"]
        if kind == "line":
            ok = v in text(src).splitlines()
        elif kind == "md":
            ok = bool(v) and v in " ".join(plain(text(src)).split())
        elif kind == "part":
            ok = bool(v) and v in text(src)
        elif kind == "word":
            ok = e["at"] in text(src).splitlines() and re.search(rf"(?<![\w.]){re.escape(v)}(?![\w]|\.\d)", e["at"])
        elif kind == "count":
            ok = v == str(len(list(ROOT.glob(src))))
        elif kind == "directions":
            ok = v == str(len({r["direction"] for r in read(src)["hold"]}))
        elif kind == "up":
            ok = any(("-" if x < 0 else "+") + "xyz"[i] == v
                     for i, x in enumerate(read(src)["parts"]["lid.stl"]["up"]) if x)
        else:
            ok = False
        if not ok:
            bad.append(f"{key}: {v!r} is not in {src}")
    return bad


def packed(sets):
    """(bin, manifest) of {set name: ([(part name, colour, mesh)], extra keys)}: all positions, then all indices."""
    positions, indices, manifest = [], [], {"sets": {}}
    for name, (meshes_, extra) in sets.items():
        parts = []
        for part, colour, mesh in meshes_:
            mesh.merge_vertices()
            if len(mesh.vertices) > 65535:
                raise SystemExit(f"{name}/{part}: {len(mesh.vertices)} vertices need 32-bit indices")
            positions.append(np.asarray(mesh.vertices, "<f4").tobytes())
            indices.append(np.asarray(mesh.faces, "<u2").tobytes())
            parts.append({"name": part, "bounds": mesh.bounds.round(3).tolist(), "colour": colour,
                          "v": len(mesh.vertices), "t": len(mesh.faces)})
        manifest["sets"][name] = {"parts": parts, **extra}
    offset, at, every = 0, iter(positions), [p for s in manifest["sets"].values() for p in s["parts"]]
    for part in every:
        part["p"] = offset
        offset += len(next(at))
    at = iter(indices)
    for part in every:
        part["i"] = offset
        offset += len(next(at))
    return b"".join(positions + indices), json.dumps(manifest, separators=(",", ":")).encode()


def example_sets(name, sets):
    out = {}
    for s in sets:
        folder = ROOT / "examples" / name / s
        parts = [(p.name, "orange" if p.name in ORANGE else "grey", trimesh.load(p, force="mesh"))
                 for p in sorted(folder.glob("*.stl"))]
        extra = {}
        for key in ("assembly", "print", "mates"):
            if (folder / f"{key}.json").exists():
                extra[key] = json.loads((folder / f"{key}.json").read_text(encoding="utf-8"))
        if (folder / "check.json").exists():
            extra["entry"] = json.loads((folder / "check.json").read_text(encoding="utf-8"))["entry"]
        out["design" if s == "." else s] = (parts, extra)
    return out


def library_sets():
    """The ready-made parts as make_images.library() draws them: the first solid orange, the next 8 mm along +x, grey."""
    sys.path.insert(0, str(ROOT))
    out = {}
    for name in LIBRARY:
        solids = importlib.import_module(f"print_engineer.parts.{name}").build({})["solids"]
        out[name] = ([(f"{key}.stl", "orange" if k == 0 else "grey", solid.copy().apply_translation((8 * k, 0, 0)))
                      for k, (key, solid) in enumerate(solids.items())], {})
    return out


def meshes():
    """{file name: bytes}: per example, and for the library, a .bin and its .json manifest."""
    files = {}
    sets = {name: example_sets(name, s) for name, s in EXAMPLES.items()} | {"library": library_sets()}
    for name, each in sets.items():
        files[f"{name}.bin"], files[f"{name}.json"] = packed(each)
    return files


# which side a part comes from, by the direction it moves in
FROM = {"-z": "goes in from above", "+z": "goes in from below", "-x": "slides in from the side", "+x": "slides in from the side",
        "-y": "slides in from the front or back", "+y": "slides in from the front or back"}


def step_caption(line):
    m = re.fullmatch(r"(\S+?)\.stl: move it in toward ([+-][xyz])", line)
    if not m:
        raise SystemExit(f"no plain words for the guide step: {line}")
    return f"{m[1].capitalize()}: {FROM[m[2]]}"


def still(name):
    """The card's picture for pages without 3D: site/card-<example>.png, taken from the gallery's own canvas."""
    return (f'<img class="still" src="site/card-{name}.png" alt="3D parts of the {TITLES[name]} example" '
            f'loading="lazy" width="680" height="440">')


def blocks(c):
    """The HTML lists that repeat per example, table row or guide step."""
    cards = []
    for name in EXAMPLES:
        words = CARD_SAY.get(name) or c.get(f"say_{name}", {}).get("v")
        say = f'<p class="say">{html.escape(words)}</p>' if words else ""
        n = c[f"n_{name}"]["v"]
        cards.append(
            f'<li class="part-card"><div class="slot" data-slot="gallery" data-example="{name}"{caught(name)}>{still(name)}'
            f'<canvas role="img" aria-label="3D parts of the {TITLES[name]} example"></canvas></div>'
            f'<h3>{TITLES[name]}</h3>{say}<p class="count">{n} {"part" if n == "1" else "parts"}</p>'
            f'<p><a href="{REPO}/tree/main/examples/{name}">See the files on GitHub</a>'
            f'<small>request, parts, check results</small></p></li>')
    rows = orient_rows()
    most = max(int(r[2]) for r in rows)
    unknown = [r[0] for r in rows if r[0] not in WORDS]
    if unknown:
        raise SystemExit(f"no plain words for {unknown}")
    bars = [f'<li data-up="{r[0]}" data-result="{r[1]}"><span>{WORDS[r[0]]}</span>'
            f'<i style="--w:{int(r[2]) / most:.3f}"></i><b>{r[2]}</b></li>' for r in rows]
    steps = [f'<figure class="step"><img src="site/step-{i + 1}.png" alt="Build guide step {i + 1}" loading="lazy">'
             f'<figcaption title="{html.escape(c[f"guide{i}"]["v"])}">{step_caption(c[f"guide{i}"]["v"])}</figcaption></figure>'
             for i in range(sum(k.startswith("guide") for k in c))]
    results = {f"li_{key}": result(c, key) for key in CAPTIONS}
    first = next(iter(EXAMPLES))
    words = {"lid_way": WORDS[c["lid_up"]["v"]], "best_words": WORDS[c["best_up"]["v"]],
             "best_unit": "support" if c["best_n"]["v"] == "1" else "supports"}
    return {"hero_caption": f"fig. 1 · {TITLES[first]}", "cards": "".join(cards), "bars": "".join(bars),
            "steps": "".join(steps)} | words | results


def filled(page, c):
    values = {k: html.escape(e["v"], quote=False) for k, e in c.items()} | blocks(c)
    seen = []

    def put(m):
        if m[1] not in values:
            raise SystemExit(f"docs/index.html asks for {m[1]!r}, which no file gives")
        seen.append(m[1])
        return f"<!--k:{m[1]}-->{values[m[1]]}<!--/k-->"

    return re.sub(r"<!--k:([\w-]+)-->.*?<!--/k-->", put, page, flags=re.S)


def build():
    c = content()
    files = meshes()
    files["content.json"] = (json.dumps(c, indent=1) + "\n").encode()
    return c, files


def check():
    bad = unsourced(json.loads((DATA / "content.json").read_text(encoding="utf-8")))
    c, files = build()
    bad += unsourced(c)
    bad += [f"docs/site/data/{n} differs from a fresh build" for n, b in files.items()
            if not (DATA / n).exists() or (DATA / n).read_bytes() != b]
    page = PAGE.read_text(encoding="utf-8")
    if filled(page, c) != page:
        bad.append("docs/index.html differs from a fresh build")
    for line in bad:
        print(line)
    print(f"{len(c)} entries, {len(bad)} problems")
    return 1 if bad else 0


def main(argv):
    if "--check" in argv:
        return check()
    c, files = build()
    bad = unsourced(c)
    if bad:
        raise SystemExit("\n".join(bad))
    DATA.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (DATA / name).write_bytes(data)
    PAGE.write_text(filled(PAGE.read_text(encoding="utf-8"), c), encoding="utf-8")
    print(f"wrote {len(files)} data files, {sum(map(len, files.values()))} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
