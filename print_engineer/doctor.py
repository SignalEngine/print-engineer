"""`print-engineer doctor`: one line per tool, found with its version, or missing with what stops working.
Standard library only, so it runs before anything is installed. The README table uses the same MISSING wording."""
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from importlib import metadata

from print_engineer import orca

PACKAGES = ("build123d", "embreex", "lxml", "manifold3d", "networkx", "numpy", "rtree", "scipy", "shapely", "trimesh")

MISSING = {
    "Python 3.12 and packages": "nothing runs",
    "embreex": "every wall thickness row FAILs",
    "OrcaSlicer": "printable and orient exit 2; check still works",
    "xvfb-run": "on a Linux server without a screen, slicing and guide pictures fail",
    "f3d": "guide exits 2",
    "ffmpeg": "guide exits 2",
    "OpenSCAD": "only the openscad-box example cannot be re-exported",
    "cad viewer": "check prints VIEW skipped; view writes view.glb and exits 2",
    "remote viewing": "the viewer link opens on this machine only",
    "Node.js": "the viewer file validation tests are skipped",
    "gltf-validator": "the viewer file validation tests are skipped",
}


def _version(command, pattern=r"(\d+(?:\.\d+)+)", cwd=None):
    try:
        r = subprocess.run(command, capture_output=True, text=True, timeout=30, cwd=cwd)
    except (OSError, subprocess.TimeoutExpired):
        return None
    found = re.search(pattern, r.stdout + r.stderr)
    return found.group(1) if found else None


def _program(name, flag="--version"):
    path = shutil.which(name)
    return None if not path else (_version([path, flag]) or "version unknown")


def _packages():
    found = {}
    for name in PACKAGES:
        try:
            found[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            pass
    return found


def _gltf_validator():
    places = [os.environ.get("GLTF_VALIDATOR_DIR"), os.path.expanduser("~/.cache/gltf-validator")]
    for folder in filter(None, places):
        try:
            with open(os.path.join(folder, "node_modules", "gltf-validator", "package.json"), encoding="utf-8") as f:
                return json.load(f)["version"]
        except (OSError, ValueError, KeyError):
            continue
    return None


def _orca():
    binary = orca.find()
    if not binary or orca.problem(binary, orca.profiles_root(binary)):
        return None
    command = [os.path.abspath(binary), "--help"]
    if shutil.which("xvfb-run"):
        command = ["xvfb-run", "-a", *command]
    with tempfile.TemporaryDirectory() as work:      # OrcaSlicer writes result.json where it runs, even for --help
        return _version(command, r"OrcaSlicer[- ]v?(\d+(?:\.\d+)+)", work) or "version unknown"


def rows():
    """[(name, version or None)] in the README table's order."""
    packages = _packages()
    python = platform.python_version()
    complete = sys.version_info >= (3, 12) and len(packages) == len(PACKAGES)
    cad = shutil.which(os.environ.get("CAD_BIN", "cad"))
    return [
        ("Python 3.12 and packages", f"{python}, {len(packages)} packages" if complete else None),
        ("embreex", packages.get("embreex")),
        ("OrcaSlicer", _orca()),
        ("xvfb-run", "present" if shutil.which("xvfb-run") else None),
        ("f3d", _program("f3d")),
        ("ffmpeg", _program("ffmpeg", "-version")),
        ("OpenSCAD", _program("openscad")),
        ("cad viewer", (_version([cad, "--version"]) or "version unknown") if cad else None),
        ("remote viewing", "VIEWER_PUBLIC_URL is set" if os.environ.get("VIEWER_PUBLIC_URL") else None),
        ("Node.js", _program("node")),
        ("gltf-validator", _gltf_validator()),
    ]


def main():
    for name, version in rows():
        print(f"found   {name}: {version}" if version else f"missing {name}: {MISSING[name]}")
    binary = orca.find()
    problem = binary and orca.problem(binary, orca.profiles_root(binary))
    if problem:
        print(problem, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
