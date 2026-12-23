"""Item 7: the pictures exist, are small enough, are linked from the README, and red means failing."""
import json
import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "docs"))
import make_images  # noqa: E402

NAMES = [f"{e}-{d}.png" for e in make_images.EXAMPLES for d in ("before", "after")] + ["library.png", "sweep.png"]


@pytest.mark.parametrize("name", NAMES)
def test_picture_size_and_link(name):
    data = (ROOT / "docs" / "images" / name).read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", data[16:24])
    assert max(width, height) <= 1600 and len(data) <= 400_000
    assert f"docs/images/{name}" in (ROOT / "README.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("example", sorted(make_images.EXAMPLES))
def test_only_the_broken_design_has_a_red_part(example):
    subject = make_images.EXAMPLES[example][0]
    assert make_images.failing(ROOT / "examples" / example / "before") == {subject}
    assert make_images.failing(ROOT / "examples" / example / "after") == set()


@pytest.mark.parametrize("path", sorted(str(p.relative_to(ROOT)) for p in (ROOT / "examples").glob("*/expected*.txt")))
def test_readme_shows_the_captured_output(path):
    assert (ROOT / path).read_text(encoding="utf-8").rstrip("\n") in (ROOT / "README.md").read_text(encoding="utf-8")


def gif_problems(path):
    """What breaks the README GIF limits: <= 2.5 MB, <= 720 px wide, >= 25 fps, <= 8 s, loops forever."""
    from PIL import Image
    out = []
    if path.stat().st_size > make_images.MAX_BYTES:
        out.append(f"{path.stat().st_size} bytes")
    with Image.open(path) as gif:
        if gif.width > 720:
            out.append(f"{gif.width} px wide")
        if gif.info.get("loop") != 0:
            out.append("does not loop forever")
        duration, slowest = 0, 0
        for i in range(gif.n_frames):
            gif.seek(i)
            duration += gif.info["duration"]
            slowest = max(slowest, gif.info["duration"])
    if slowest > 40:
        out.append(f"a frame shows for {slowest} ms")
    if duration > 8000:
        out.append(f"{duration} ms long")
    return out


@pytest.mark.parametrize("name", make_images.GIFS)
def test_gif_limits_and_link(name):
    path = ROOT / "docs" / "images" / name
    assert gif_problems(path) == []
    assert f"docs/images/{name}" in (ROOT / "README.md").read_text(encoding="utf-8")


def test_a_gif_over_the_limits_is_found(tmp_path):
    from PIL import Image
    frames = [Image.effect_noise((800, 600), 100 + i).convert("P") for i in range(100)]
    big = tmp_path / "big.gif"
    frames[0].save(big, save_all=True, append_images=frames[1:], duration=100, loop=1)
    problems = gif_problems(big)
    assert big.stat().st_size > 3_000_000
    assert any("bytes" in p for p in problems) and any("px wide" in p for p in problems)
    assert any("loop" in p for p in problems) and any("ms long" in p for p in problems)


@pytest.mark.parametrize("path", [f"images/{n[:-4]}-still.png" for n in make_images.GIFS] + ["site/guide-still.png"])
def test_still(path):
    data = (ROOT / "docs" / path).read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) <= 400_000


def test_site_model_and_guide():
    glb = (ROOT / "docs" / "site" / "drawer.glb").read_bytes()
    assert glb[:4] == b"glTF" and len(glb) < 3_000_000
    doc = json.loads(glb[20:20 + int.from_bytes(glb[12:16], "little")])
    assert {m["name"]: m["primitives"][0]["material"] for m in doc["meshes"]}["drawer.stl"] == 1   # orange
    problems = gif_problems(ROOT / "docs" / "site" / "guide.gif")          # its own render, so only the length may pass 8 s
    assert [p for p in problems if "ms long" not in p] == []


def test_new_gifs_are_listed():
    assert {"process.gif", "wayin.gif"} <= set(make_images.GIFS)
