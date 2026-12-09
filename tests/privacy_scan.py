"""Fails when a private name, host path or key-like word is in any file that git would ship.

The patterns are joined from pieces so that this file does not match itself."""
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ["/ro" "ot", "Ja" "mes", "pow" "leads", r"178\.10" "4"]  # the repo owner, SignalEngine, is public since release
KEYS = ["sk_" "live", "sk_" "test", "pk_" "live", "api[_-]?" "key", "sec" "ret", "pass" "word", "to" "ken", "bear" "er",
        "PROVI" "SION", "CONV" "EX_", "CLE" "RK_", r"178\.10" r"4\.", "user" "_[A-Za-z0-9]{20}"]
PATTERN = re.compile("|".join(PRIVATE + KEYS).encode())
PLANTED = ["/ro" "ot/x", "Ja" "mes", "pow" "leads", "178.10" "4.1.1", "sk_" "live_x", "sk_" "test_x",
           "pk_" "live_x", "api_" "key", "sec" "ret", "pass" "word", "to" "ken", "bear" "er", "PROVI" "SION",
           "CONV" "EX_URL", "CLE" "RK_ID", "user" "_" + "a1" * 10]


def hits(root, names):
    out = []
    for name in names:
        for number, line in enumerate((root / name).read_bytes().split(b"\n"), 1):
            if PATTERN.search(line) or PATTERN.search(name.encode()):
                out.append(f"{name}:{number}")      # the place only: never print what matched
    return out


def main():
    with tempfile.TemporaryDirectory() as folder:
        for i, text in enumerate(PLANTED):
            (Path(folder) / f"{i}.txt").write_text(text)
            if not hits(Path(folder), [f"{i}.txt"]):
                print(f"the scan missed planted case {i}")
                return 1
    listed = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT,
                            capture_output=True, text=True, check=True).stdout
    names = [n for n in listed.split("\0") if n and (ROOT / n).is_file()]
    found = hits(ROOT, names)
    for place in found:
        print(place)
    if found or not names:
        print(f"scan FAILED: {len(found)} hits in {len(names)} files")
        return 1
    print(f"scan clean: {len(names)} files, {len(PLANTED)} planted cases found")
    return 0


if __name__ == "__main__":
    sys.exit(main())
