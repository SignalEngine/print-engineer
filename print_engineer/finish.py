"""Run the post-drawing checks and outputs in their required order."""
import os
import stat
import subprocess
import sys
from pathlib import Path

from print_engineer import around


# Use the parent's package even when the design folder also contains Python files.
PACKAGE_ROOT = str(Path(__file__).resolve().parents[1])
CHILD = ("import sys; sys.path.insert(0, sys.argv[1]); "
         "from print_engineer.cli import main; raise SystemExit(main(sys.argv[2:]))")

STAGES = ("check", "look", "printable", "slice-sweep", "export", "guide", "view")


def _preflight(stage, folder):
    if stage == "printable" and not (folder / "assembly.json").is_file():
        return "assembly.json is required for finish to make a guide and viewer"
    if stage == "guide":
        guide = folder / "guide"
        outputs = (guide, *(guide / name for name in ("guide.md", "assembly.gif", "assembly.mp4")))
    else:
        names = {
            "check": ("check.json",),
            "printable": ("printable.json",),
            "slice-sweep": ("sweep.json", "sweep.md"),
            "look": ("look.png",),
            "view": ("view.glb",),
        }
        outputs = (folder / name for name in names.get(stage, ()))
    for path in outputs:
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode):
            return f"finish will not write through a symlink: {path}"
        if stat.S_ISREG(info.st_mode) and info.st_nlink > 1:
            return f"finish will not overwrite a hard-linked output: {path}"
    return None


def run(folder, printer=None, orca=None, time_limit=None):
    problem = around.error(folder)
    if problem:
        print(f"finish stopped (exit 2): {problem}", file=sys.stderr, flush=True)
        return 2
    for stage in STAGES:
        print(f"finish: {stage}", flush=True)
        command = [sys.executable, "-I", "-B", "-c", CHILD, PACKAGE_ROOT, stage]
        if stage in ("printable", "slice-sweep", "export"):
            if printer:
                command.append(f"--printer={printer}")
            if orca:
                command.append(f"--orca={orca}")
            if time_limit:
                command.append(f"--time-limit={time_limit}")

        command.extend(("--", folder))
        kwargs = {}
        if stage == "check":
            child_env = os.environ.copy()
            child_env["ENG_VIEW"] = "0"
            kwargs["env"] = child_env

        try:
            problem = _preflight(stage, Path(folder))
            if problem:
                print(f"finish: {stage} stopped (exit 2): {problem}", file=sys.stderr, flush=True)
                return 2
            result = subprocess.run(command, **kwargs)
        except KeyboardInterrupt:
            print(f"finish: {stage} stopped (exit 130)", file=sys.stderr, flush=True)
            return 130
        except OSError as error:
            print(f"finish: {stage} stopped (exit 2): {error}", file=sys.stderr, flush=True)
            return 2

        code = result.returncode
        if code:
            mapped = code if code in (1, 2, 3) else (1 if code < 0 else 2)
            print(f"finish: {stage} stopped (exit {code})" + (": out of time, no fault found" if code == 3 else ""),
                  file=sys.stderr, flush=True)
            return mapped

    print("finish: done", flush=True)
    print(f"LOOK: open {Path(folder) / 'look.png'}\nName only features you can see in it.", flush=True)
    return 0
