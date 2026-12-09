"""Remakes every picture in docs/images from the examples. Needs f3d. Run:  python docs/make_images.py"""
import sys
from pathlib import Path

import trimesh

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from print_engineer import check, render  # noqa: E402

# the part each example is about, where the camera looks, and how far (mm) parts are shown pulled apart
EXAMPLES = {"drawer-rattle": ("drawer.stl", (-0.6, -1.0, -0.6), {"drawer.stl": (0, 20, 0)}),
            "falls-apart": ("pin.stl", (-0.7, 1.0, -0.5), {"pin.stl": (0, 0, 9), "part.stl": (0, 0, 18)}),
            "openscad-box": ("lid.stl", (-0.7, 1.0, -0.9), {"lid.stl": (0, -20, 0)})}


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


def main():
    out = ROOT / "docs" / "images"
    for name, (subject, direction, apart) in EXAMPLES.items():
        for design in ("before", "after"):
            folder = ROOT / "examples" / name / design
            shot(folder, out / f"{name}-{design}.png", direction, apart, subject, failing(folder))
    subject, direction, apart = EXAMPLES["drawer-rattle"]      # hero: the whole drawer assembly
    shot(ROOT / "examples" / "drawer-rattle" / "after", out / "hero.png", direction, apart, subject, size=(1600, 1000))


if __name__ == "__main__":
    main()
