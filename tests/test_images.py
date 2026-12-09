"""Item 7: the pictures exist, are small enough, are linked from the README, and red means failing."""
import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "docs"))
import make_images  # noqa: E402

NAMES = ["hero.png"] + [f"{e}-{d}.png" for e in make_images.EXAMPLES for d in ("before", "after")]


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
