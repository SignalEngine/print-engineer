"""Writes strip.stl, a numbered plate of M3 holes to try on your printer, and prints what each number is.
Run: python design.py [out folder]"""
import json
import sys
from pathlib import Path

from print_engineer.test_pieces import fastener_strip


def draw(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    strip = fastener_strip()
    strip["solids"]["strip"].export(out / "strip.stl")
    (out / "print.json").write_text(json.dumps({"parts": {"strip.stl": {"up": [0, 0, 1]}}}, indent=1) + "\n")
    return strip["holes"]


if __name__ == "__main__":
    for number, (what, mm) in enumerate(draw(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parent), 1):
        print(f"{number:2} {what} {mm:g}")
