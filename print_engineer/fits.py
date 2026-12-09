"""The one fit table. gap(kind, material) -> (per-side gap mm, source). A missing row raises KeyError.
Rank: measured on a Bambu Lab A1 test print ("a1") > measured from a proven file ("proven-file") > not measured ("published").
One row per (kind, material); where sources differ the row cites both and holds the higher-rank value.
Where a published guide gives a range, the value is the larger end: "use the conservative number"."""
import ast
import re
from typing import NamedTuple, Optional


class Row(NamedTuple):
    kind: str
    material: str
    gap: float                      # per side, mm
    loose_limit: Optional[float]    # largest per-side gap still accepted at the loose extreme
    source: str
    rank: str


RANKS = ("a1", "proven-file", "published")
# print-in-place 0.20 = 0.30 CAD gap - 0.1 printer error: a print-in-place fabric with a 0.309 CAD gap printed OK.
# The others: from published ranges.
TIGHT_MIN = {"glue": 0.0, "slide": 0.05, "rotate": 0.05, "print-in-place": 0.20,
             "pivot-hold": 0.05}

ROWS = [
    Row("glue", "PLA", 0.15, 0.30, "design value: glued joins 0.15 per side", "published"),
    Row("slide", "PLA", 0.30, 0.40, "FDM design rules: free sliding fit 0.25-0.3 per side", "published"),
    Row("rotate", "PLA", 0.30, 0.40, "FDM mechanism rules: printed shaft in hole 0.25-0.3 per side", "published"),
    Row("rotate", "PETG-CF", 0.275, 0.40, "A1 test strip 2026-12-03: 2.3 hole for a 1.75 filament pin (2.0 seized)", "a1"),
    Row("pivot-hold", "PLA", 0.20, 0.47, "A1 strip v2 hand test 2026-12-07 (J20/J25 pass, J30 fail); "
        "limits measured by slop on the test strip meshes", "a1"),
    Row("print-in-place", "PLA", 0.71, 0.85,
        "measured from a proven print-in-place file (4 rings): 0.71-0.73; FDM mechanism rules: >= 0.4",
        "proven-file"),
    Row("printer-error", "any", 0.1, None, "Prusa 0.2 mm accuracy read as total size change: 0.1 per surface", "published"),
]


def row(kind, material):
    for r in ROWS:
        if (r.kind, r.material) == (kind, material):
            return r
    raise KeyError(f"no fit row for ({kind}, {material})")


def gap(kind, material):
    r = row(kind, material)
    return r.gap, r.source


def printer_error():
    return row("printer-error", "any").gap


def table_errors(rows):
    errors, seen = [], set()
    for r in rows:
        key = (r.kind, r.material)
        if key in seen:
            errors.append(f"duplicate row {key}")
        seen.add(key)
        if not r.source.strip():
            errors.append(f"row {key} has no source")
        if r.rank not in RANKS:
            errors.append(f"row {key} has unknown rank {r.rank!r}")
    return errors


_CLEARANCE_NAME = re.compile(r"(^|_)(CLR|CLEAR|CLEARANCE|GAP|FIT|BACKLASH|SLOP)(_|$)", re.I)


def lint(path):
    """[(line, name, value)] for float literals assigned to a clearance-like name."""
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    hits = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Assign, ast.AnnAssign)) or node.value is None:
            continue
        for target in (node.targets if isinstance(node, ast.Assign) else [node.target]):
            pairs = [(target, node.value)]
            if isinstance(target, ast.Tuple) and isinstance(node.value, ast.Tuple):
                pairs = list(zip(target.elts, node.value.elts))
            for name, value in pairs:
                if (isinstance(name, ast.Name) and _CLEARANCE_NAME.search(name.id)
                        and isinstance(value, ast.Constant) and isinstance(value.value, float)):
                    hits.append((node.lineno, name.id, value.value))
    return sorted(hits)
