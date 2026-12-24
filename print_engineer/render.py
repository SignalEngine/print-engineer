"""Still pictures of parts with f3d (through xvfb-run on a Linux machine without a screen)."""
import functools
import os
import re
import shutil
import subprocess
import sys
import tempfile

import trimesh

GREY = (0.62, 0.65, 0.70, 1.0)
BLUE = (0.16, 0.45, 0.85, 1.0)
RED = (0.88, 0.14, 0.12, 1.0)


def picture(parts, png, direction=(-0.7, 1.0, -0.8), size=(1200, 900), bg=(1, 1, 1), light=1.0):
    """`parts` is [(mesh in assembly coordinates, rgba)]; `direction` is where the camera looks. Z is up.
    The camera frames all the meshes."""
    _f3d(parts, png, size, ["--camera-direction=" + ",".join(str(c) for c in direction)], bg, light)


def picture_from(parts, png, eye, focus, size=(1200, 900), bg=(1, 1, 1), light=1.0):
    """Like picture, but the camera sits at `eye` and looks at `focus`, so frames of a moving part do not jump."""
    _f3d(parts, png, size, ["--camera-position=" + ",".join(str(c) for c in eye),
                            "--camera-focal-point=" + ",".join(str(c) for c in focus), "--camera-view-up=0,0,1",
                            "--camera-view-angle=30"], bg, light)


@functools.lru_cache(maxsize=None)      # asking takes about a second, once per run is enough
def _names(f3d):
    """f3d 3 renamed two options and refuses the old names: (skip the user's config, background colour)."""
    command = [f3d, "--version"]
    r = subprocess.run(command, capture_output=True, text=True, timeout=30)
    found = re.search(r"F3D (\d+)\.", r.stdout + r.stderr)
    return ("--no-config", "--background-color") if found and int(found[1]) >= 3 else ("--dry-run", "--bg-color")


def _f3d(parts, png, size, camera, bg=(1, 1, 1), light=1.0):
    f3d = shutil.which("f3d")
    if not f3d:
        raise FileNotFoundError("f3d not found")
    no_config, background = _names(f3d)
    scene = trimesh.Scene()
    for i, (mesh, rgba) in enumerate(parts):
        mesh = mesh.copy()
        material = trimesh.visual.material.PBRMaterial(
            baseColorFactor=[round(c * 255) for c in rgba], metallicFactor=0.0, roughnessFactor=0.6,
            emissiveFactor=[c * 0.22 for c in rgba[:3]], doubleSided=True,
            alphaMode="BLEND" if rgba[3] < 1 else None)          # see-through parts only when asked for
        mesh.visual = trimesh.visual.TextureVisuals(material=material)
        mesh.unmerge_vertices()                         # flat faces: smooth shading blurs printed edges
        scene.add_geometry(mesh, node_name=f"p{i}", geom_name=f"p{i}")
    with tempfile.TemporaryDirectory() as work:
        model = os.path.join(work, "scene.glb")
        scene.export(model)
        command = [f3d, model, no_config, f"--output={os.path.join(os.path.realpath(os.path.dirname(png) or "."), os.path.basename(png))}", f"--resolution={size[0]},{size[1]}",
                   "--up=+Z", *camera, f"{background}=" + ",".join(f"{c:g}" for c in bg), "--anti-aliasing"]
        if light != 1.0:
            command.append(f"--light-intensity={light:g}")
        if sys.platform.startswith("linux") and not os.environ.get("DISPLAY") and shutil.which("xvfb-run"):
            # f3d 3 opens the screen twice. Without -noreset Xvfb resets in between, and f3d crashes about 1 time in 10.
            command = ["xvfb-run", "-a", "-s", "-screen 0 1280x1024x24 -noreset", *command]
        r = subprocess.run(command, capture_output=True, text=True, timeout=120)
    if r.returncode or not os.path.exists(png):
        raise RuntimeError(f"f3d failed: {' '.join((r.stderr or r.stdout).split())[-200:]}")
