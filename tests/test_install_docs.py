"""Every outside thing the shipped code uses has a row in the README: programs, packages and environment variables."""
import ast
import re
import subprocess
import sys
from pathlib import Path

import pytest

from print_engineer import doctor

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
CODE = sorted(p for d in ("print_engineer", "tools", "docs") for p in (ROOT / d).rglob("*.py"))
SHELL = [ROOT / "install.sh", *sorted((ROOT / "examples").glob("*/run.sh"))]

# every place the code starts a program, and the table rows it needs; a new place fails until it is listed here
STARTS = {
    ("docs/make_images.py", "command"): ["ffmpeg"],      # the README GIFs
    ("print_engineer/cover.py", "[sys.executable, '-I', '-B', '-c', script, PACKAGE_ROOT, stage, *options, '--', str(folder)]"): ["Python 3.12 and packages"],
    ("print_engineer/doctor.py", "command"): [],          # runs --version of the programs found by which()
    ("print_engineer/guide.py", "command"): ["ffmpeg"],   # the gif and the mp4
    ("print_engineer/look.py", "command"): ["ffmpeg"],     # tiles the pictures into look.png
    ("print_engineer/printable.py", "[sys.executable, '-B', script, *args]"): ["Python 3.12 and packages"],
    ("print_engineer/render.py", "command"): ["f3d", "xvfb-run"],
    ("print_engineer/slice_gate.py", "cmd"): ["OrcaSlicer", "xvfb-run"],
    ("print_engineer/slice_gate.py", "base_cmd"): ["OrcaSlicer", "xvfb-run"],
    ("print_engineer/export.py", "cmd"): ["OrcaSlicer", "xvfb-run"],
    ("print_engineer/finish.py", "command"): ["Python 3.12 and packages"],
    ("print_engineer/view.py", "command"): ["cad viewer"],
}
PROGRAMS = {"orca-slicer": "OrcaSlicer", "xvfb-run": "xvfb-run", "f3d": "f3d", "ffmpeg": "ffmpeg", "openscad": "OpenSCAD",
            "node": "Node.js"}
WHICH_BY_VARIABLE = {"name", "os.environ.get('CAD_BIN', 'cad')"}      # doctor: _program(name) and the viewer


def uses():
    """(table rows, packages, environment variables) the code needs, and anything this file cannot place."""
    rows, packages, variables, unknown = set(), set(), set(), []
    for path in CODE:
        name = path.relative_to(ROOT).as_posix()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                packages |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and not node.level:
                packages.add(node.module.split(".")[0])
            elif isinstance(node, ast.Subscript) and ast.unparse(node.value) == "os.environ" and isinstance(node.ctx, ast.Load):
                variables.add(ast.literal_eval(node.slice))
            if not isinstance(node, ast.Call):
                continue
            called = ast.unparse(node.func)
            first = node.args[0] if node.args else None
            if called in ("os.environ.get", "os.getenv"):
                variables.add(ast.literal_eval(first))
            elif called in ("shutil.which", "_program"):
                if isinstance(first, ast.Constant):
                    rows.add(PROGRAMS[first.value]) if first.value in PROGRAMS else unknown.append((name, first.value))
                elif ast.unparse(first) not in WHICH_BY_VARIABLE:
                    unknown.append((name, ast.unparse(first)))
            elif called in ("subprocess.run", "subprocess.Popen", "os.system", "subprocess.check_output",
                            "subprocess.check_call", "subprocess.call"):
                key = (name, ast.unparse(first))
                rows.update(STARTS[key]) if key in STARTS else unknown.append(key)
    for path in SHELL:
        variables |= set(re.findall(r"\$\{([A-Z_]+):-", path.read_text(encoding="utf-8")))
    local = {"print_engineer", "viewer_relay", "make_site_data"}
    return rows, packages - set(sys.stdlib_module_names) - local, variables, unknown


def problems(readme):
    section = readme.split("\n## Install\n", 1)[1].split("\n## ", 1)[0]
    tools, env = section.split("### Environment variables")
    table = {line.split("|")[1].strip(): line for line in tools.splitlines() if line.startswith("| ")}
    listed = set(re.findall(r"^\| `([A-Z_]+)` \|", env, re.M))
    rows, packages, variables, unknown = uses()
    out = [f"not placed: {u}" for u in unknown]
    out += [f"no row: {r}" for r in sorted((rows | set(doctor.MISSING)) - set(table))]
    python = table.get("Python 3.12 and packages", "")
    out += [f"no row for package: {p}" for p in sorted(packages) if p not in table and p not in python]
    out += [f"no variable row: {v}" for v in sorted(variables - listed)]
    out += [f"wrong wording: {n}" for n, line in table.items() if n in doctor.MISSING and doctor.MISSING[n] not in line]
    return out


def test_readme_covers_what_the_code_uses():
    assert problems(README) == []


def test_the_scan_sees_the_known_uses():
    rows, packages, variables, _ = uses()
    assert {"f3d", "OrcaSlicer", "xvfb-run", "cad viewer"} <= rows
    assert {"trimesh", "manifold3d", "build123d"} <= packages
    assert {"ORCA_SLICER", "ORCA_PROFILES", "CAD_BIN", "VIEWER_PUBLIC_URL", "ENG_VIEW", "GLTF_VALIDATOR_DIR", "PE"} <= variables


@pytest.mark.parametrize("start", [f"| {n} |" for n in doctor.MISSING] + ["| `ORCA_SLICER` |", "| `ENG_VIEW` |", "| `PE` |"])
def test_a_deleted_row_is_found(start):
    lines = README.splitlines(keepends=True)
    kept = [line for line in lines if not line.startswith(start)]
    assert len(kept) < len(lines) and problems("".join(kept))


def test_install_check_prints_one_line_per_row(capsys):
    assert doctor.main() == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == len(doctor.MISSING)
    for line, name in zip(lines, doctor.MISSING):
        assert line.startswith(f"found   {name}: ") or line == f"missing {name}: {doctor.MISSING[name]}"


def test_doctor_leaves_no_file_in_the_current_folder(tmp_path, monkeypatch):
    stub = tmp_path / "orca-stub"
    stub.write_text("#!/bin/sh\ntouch result.json\necho OrcaSlicer-2.3.0\n")     # the real one writes this on --help
    stub.chmod(0o755)
    here = tmp_path / "here"
    here.mkdir()
    monkeypatch.chdir(here)
    monkeypatch.setattr(doctor.orca, "find", lambda: str(stub))
    monkeypatch.setattr(doctor.orca, "problem", lambda *a: None)
    monkeypatch.setattr(doctor.orca, "profiles_root", lambda *a: "")
    assert doctor._orca() == "2.3.0"
    assert list(here.iterdir()) == []


@pytest.mark.skipif(not (ROOT / ".git").exists(), reason="the scan reads the list of files from git")
def test_the_privacy_scan_is_clean():
    run = subprocess.run([sys.executable, str(ROOT / "tests" / "privacy_scan.py")], capture_output=True, text=True)
    assert run.returncode == 0, run.stdout
