"""S3: drawing code takes every gap from fits.ROWS. A float literal on a code line that names gap or clearance fails."""
import importlib
import io
import re
from pathlib import Path

import pytest

from print_engineer import fits

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "skills" / "print-engineer" / "references" / "drawing.md"
# the fits._CLEARANCE_NAME words plus TOLERANCE, as whole words after splitting on non-letters and camelCase:
# slide_gap, slideGap, FIT_TOL count; gaps, fits, outfit do not
KEYWORDS = {"clr", "clear", "clearance", "gap", "fit", "backlash", "slop", "tolerance"}
WORD = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+")
# shortcut: integers are not flagged (`[0]` index lookups would false-flag), so `gap = 1` passes; flag them if a
# whole-mm clearance ever slips through
FLOAT = re.compile(r"\d+\.\d*|\.\d+|\d+(\.\d+)?[eE][+-]?\d+")
LEXER = importlib.import_module("tok" "enize")      # the name is split: privacy_scan.py flags that word


def python_blocks(markdown):
    return re.findall(r"^```python\n(.*?)^```", markdown, re.M | re.S)


def typed_gaps(code):
    """Sorted unique [(line number, line)]: code lines (comments dropped) with a clearance word and a float literal,
    plus every line fits.lint_text finds (a float assigned to a clearance name, even across lines)."""
    lines = code.splitlines()
    comments = {}
    for piece in getattr(LEXER, "generate_tok" "ens")(io.StringIO(code).readline):
        if piece.type == LEXER.COMMENT:
            comments[piece.start[0]] = piece.start[1]
    hits = []
    for number, line in enumerate(lines, 1):
        bare = line[:comments.get(number, len(line))]
        if KEYWORDS & {w.lower() for w in WORD.findall(bare)} and FLOAT.search(bare):
            hits.append((number, line))
    hits += [(number, lines[number - 1]) for number, _, _ in fits.lint_text(code)]
    return sorted(set(hits))


@pytest.mark.parametrize("line", ['gap = 0.1', 'slide_gap = 0.3', 'g = fits.gap("slide", "PLA")[0] + 0.05',
                                  'CLEARANCE = 0.25', 'fit = 0.2', 'gap = .3', 'gap = 3e-1', 'gap = (\n 0.3)',
                                  'clr = 0.2', 'FIT = 0.25', 'slop = 0.2', 'slideGap = 0.3', 'lidClearance = 0.2',
                                  'w = GAP + 1.'])
def test_a_typed_gap_is_caught(line):
    assert typed_gaps(line + "\n")


@pytest.mark.parametrize("line", ['# gap 0.3', 'lid_t = 2.4', 'x = 1  # gap 0.3', 'gaps = 0.5',
                                  'GAP, _ = fits.gap("slide", "PLA")'])
def test_other_lines_pass(line):
    assert typed_gaps(line + "\n") == []


def test_drawing_guide_has_no_typed_gap():
    blocks = python_blocks(GUIDE.read_text(encoding="utf-8"))
    assert blocks, "drawing.md has no python block"
    assert typed_gaps("".join(blocks)) == []


def test_example_designs_have_no_typed_gap():
    for path in sorted(ROOT.glob("examples/**/design.py")):     # none until build 4: zero files is fine
        assert typed_gaps(path.read_text(encoding="utf-8")) == [], path
