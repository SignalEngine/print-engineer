"""The one fit table. gap(kind, material) -> (per-side gap mm, source). A missing row raises KeyError.
Rank: measured on a Bambu Lab A1 test print ("a1") > measured from a proven file ("proven-file") > not measured ("published").
One row per (kind, material, size); where sources differ the row cites both and holds the higher-rank value.
Where a published guide gives a range, the value is the larger end: "use the conservative number".
The shipped rows are references/fit-rows.json. Your own rows, hole measurements and slicer advice live in a user file
(PRINT_ENGINEER_FITS, else ~/.config/print-engineer/fits.json); `print-engineer calibrate` writes it. A new kind is a new row."""
import ast
import json
import math
import os
import re
from typing import NamedTuple, Optional


class FitFileError(Exception):
    """The user fit file is unreadable or wrong. Not a ValueError: the checks' own `except ValueError` must not eat it."""


class Row(NamedTuple):
    kind: str
    material: str
    gap: Optional[float]            # per side, mm; None on a size row (value_mm)
    loose_limit: Optional[float]    # largest per-side gap still accepted at the loose extreme
    source: str
    rank: str
    tight_min: Optional[float] = None   # the low limit slop judges a mate of this kind against; None = not a mate kind
    moving: bool = False                # a moving fit is no joint, so no insert or screw goes in it
    size: object = None                 # None, a number or a label such as "M3"
    value_mm: Optional[float] = None    # a size row (never judged by slop)
    extra: Optional[dict] = None        # keys this loader does not know: kept, ignored


RANKS = ("a1", "proven-file", "published")
# every row's own gap + printer error stays this far under its loose limit: a sloped or faceted face reads a few
# microns more play than the CAD gap (round 3: 0.406 at the 0.3 table gap on a hinge box), and must not fail the table's own value
HEADROOM_MM = 0.04
MAX_GAP_MM = 3.0
FILE_VERSION = 1
SHIPPED_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "references", "fit-rows.json")
_KNOWN = ("kind", "material", "gap", "loose_limit", "tight_min", "moving", "source", "rank", "size", "value_mm")


def _number(v):
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return False
    try:
        return math.isfinite(v)
    except OverflowError:       # a JSON integer too big for a float
        return False


def _parse_row(d):
    """A Row from one JSON object. ValueError (one line, no file name) when it is wrong."""
    if not isinstance(d, dict):
        raise ValueError("not an object")
    for k in ("kind", "material", "source"):
        if not isinstance(d.get(k), str) or not d[k].strip():
            raise ValueError(f"{k!r} must be a non-empty text")
    size = d.get("size")
    if size is not None and not (_number(size) or (isinstance(size, str) and size.strip())):
        raise ValueError("'size' must be null, a number or a label")
    gap, value, loose, tight = (d.get(k) for k in ("gap", "value_mm", "loose_limit", "tight_min"))
    if gap is None and value is None:
        raise ValueError("needs 'gap' or 'value_mm'")
    if gap is not None and not (_number(gap) and 0 <= gap <= MAX_GAP_MM):
        raise ValueError(f"'gap' must be a number from 0 to {MAX_GAP_MM}")
    if value is not None and not _number(value):
        raise ValueError("'value_mm' must be a number")
    if loose is not None and not (_number(loose) and gap is not None and loose >= gap):
        raise ValueError("'loose_limit' must be a number, not below 'gap'")
    if tight is not None and not _number(tight):
        raise ValueError("'tight_min' must be a number")
    basis = d.get("error_basis_mm")
    if basis is not None and not (_number(basis) and basis == abs(basis)):
        raise ValueError("'error_basis_mm' must be a number, 0 or more")
    if not isinstance(d.get("moving", False), bool):
        raise ValueError("'moving' must be true or false")
    if d.get("rank") not in RANKS:
        raise ValueError(f"unknown rank {d.get('rank')!r} (one of {', '.join(RANKS)})")
    extra = {k: v for k, v in d.items() if k not in _KNOWN} or None
    return Row(d["kind"], d["material"], gap, loose, d["source"], d["rank"], tight, d.get("moving", False), size, value, extra)


def key(r):
    return (r.kind, r.material, r.size)


def error_basis(r):
    """The hole error (mm per side) `calibrate record` used for this row's limits; None on a shipped row or an older user row."""
    return (r.extra or {}).get("error_basis_mm")


def needs_loose_limit(r):
    """slop.check_mate compares every mate kind (shipped tight_min, or the row's own tight_min) with loose_limit."""
    return r.tight_min is not None or r.kind in TIGHT_MIN


def _load_shipped():
    with open(SHIPPED_PATH, encoding="utf-8") as f:
        return [_parse_row(d) for d in json.load(f)]


_SHIPPED = _load_shipped()
ROWS = [r for r in _SHIPPED]
TIGHT_MIN = {r.kind: r.tight_min for r in ROWS if r.tight_min is not None}
MOVING_FITS = tuple(dict.fromkeys(r.kind for r in ROWS if r.moving))      # shipped rows only


class User(NamedTuple):
    rows: list
    holes: list         # [{"material", "nominal_mm", "measured_mm", "source"}]
    slicer: list


EMPTY = User([], [], [])


def user_path():
    override = os.environ.get("PRINT_ENGINEER_FITS")
    if override:
        return os.path.realpath(override)
    config = os.environ.get("XDG_CONFIG_HOME", "")
    if not os.path.isabs(config):
        config = os.path.expanduser("~/.config")
    return os.path.realpath(os.path.join(config, "print-engineer", "fits.json"))


def read_user(path):
    """The user file at path, validated. FitFileError('<path>: row N: ...') on the first problem; EMPTY when there is none."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return EMPTY
    except (OSError, ValueError) as e:
        raise FitFileError(f"{path}: {e}") from e
    if not isinstance(data, dict) or data.get("version") != FILE_VERSION:
        raise FitFileError(f"{path}: not a version {FILE_VERSION} fit file")
    for section in ("rows", "holes", "slicer"):
        if not isinstance(data.get(section, []), list):
            raise FitFileError(f"{path}: {section!r} must be a list")
    rows, seen = [], {}
    for i, d in enumerate(data.get("rows", []), 1):
        try:
            r = _parse_row(d)
        except ValueError as e:
            raise FitFileError(f"{path}: row {i}: {e}") from e
        if key(r) in seen:
            raise FitFileError(f"{path}: row {i}: duplicate of row {seen[key(r)]} {key(r)}")
        seen[key(r)] = i
        if r.size is None and needs_loose_limit(r) and r.loose_limit is None:      # check_mate selects size-null rows only
            raise FitFileError(f"{path}: row {i}: {r.kind}/{r.material} needs 'loose_limit' (check compares every mate with it)")
        if not ((r.gap is not None) or (r.size is not None and (isinstance(r.size, str) or (r.size and r.size == abs(r.size))))):
            raise FitFileError(f"{path}: row {i}: needs 'gap', or a 'size' that is a label or above 0")
        rows.append(r)
    holes, pairs = [], set()
    for i, h in enumerate(data.get("holes", []), 1):
        ok = (isinstance(h, dict) and isinstance(h.get("material"), str) and h["material"].strip()
              and _number(h.get("nominal_mm")) and h["nominal_mm"] > 0 and _number(h.get("measured_mm")) and h["measured_mm"] > 0
              and isinstance(h.get("source"), str) and h["source"].strip())
        if not ok:
            raise FitFileError(f"{path}: hole {i}: needs material, nominal_mm > 0, measured_mm > 0 and a source")
        if (h["material"], h["nominal_mm"]) in pairs:
            raise FitFileError(f"{path}: hole {i}: duplicate ({h['material']}, {h['nominal_mm']})")
        pairs.add((h["material"], h["nominal_mm"]))
        holes.append(h)
    slicer = data.get("slicer", [])
    if not all(isinstance(s, dict) for s in slicer):
        raise FitFileError(f"{path}: 'slicer' entries must be objects")
    user = User(rows, holes, slicer)
    base = next((r for r in rows if key(r) == ("printer-error", "any", None)), None) or next(
        r for r in _SHIPPED if key(r) == ("printer-error", "any", None))
    for i, r in enumerate(rows, 1):        # headroom, one row at a time so the line names the row
        errors = table_errors([r] if r is base else [r, base])
        if errors:
            raise FitFileError(f"{path}: row {i}: {errors[0]}")
    return user


def user():
    return read_user(user_path())


def rows():
    """User rows first, then the shipped rows they do not replace (same kind, material and size)."""
    u = user().rows
    mine = {key(r) for r in u}
    return u + [r for r in _SHIPPED if key(r) not in mine]


def row(kind, material, size=None):
    """Exact key; then size-null; then material 'any'. KeyError when none."""
    table = {key(r): r for r in rows()}
    for m in dict.fromkeys((material, "any")):
        for s in dict.fromkeys((size, None)):
            if (kind, m, s) in table:
                return table[(kind, m, s)]
    raise KeyError(f"no fit row for ({kind}, {material})")


def gap(kind, material):
    r = row(kind, material)
    return r.gap, r.source


def _pair_error(holes, material, size):
    """Per-side hole error from measured pairs, or None when there are none. Linear in nominal, clamped at the ends."""
    def one(pairs):
        pts = sorted((h["nominal_mm"], abs(h["nominal_mm"] - h["measured_mm"]) / 2) for h in pairs)
        if size is None or size <= pts[0][0]:
            return pts[-1][1] if size is None else pts[0][1]
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            if size <= x1:
                return y0 + (y1 - y0) * (size - x0) / (x1 - x0)
        return pts[-1][1]
    if material is not None:           # one material's pairs only: another material's printer is not this one's
        mine = [h for h in holes if h["material"] == material]
        return one(mine) if mine else None
    groups = {}
    for h in holes:                    # no material (a hold or entry check): the largest error of any material
        groups.setdefault(h["material"], []).append(h)
    return max((one(g) for g in groups.values()), default=None)


def printer_error():
    """Per-side printer error, mm: the user's printer-error row when there is one, else the shipped one. Measured hole
    pairs are never read here (calibrate record turns them into each row's error_basis_mm)."""
    return row("printer-error", "any").gap


def table_errors(rows):
    """Problems in a table. A row is judged with its own error_basis_mm, else the printer-error row."""
    rows, errors, seen = list(rows), [], set()
    for r in rows:
        k = key(r)
        if k in seen:
            errors.append(f"duplicate row {k if r.size is not None else k[:2]}")
        seen.add(k)
        if not r.source.strip():
            errors.append(f"row {k[:2]} has no source")
        if r.rank not in RANKS:
            errors.append(f"row {k[:2]} has unknown rank {r.rank!r}")
    base = next((r.gap for r in rows if (r.kind, r.material, r.size) == ("printer-error", "any", None)), None)
    if base is None:
        return errors + ["no ('printer-error', 'any') row"]
    for r in rows:
        if r.loose_limit is None or r.gap is None:
            continue
        error = error_basis(r)
        error = base if error is None else error
        if r.gap + error + HEADROOM_MM > r.loose_limit + 1e-9:
            errors.append(f"row {key(r)[:2]}: its own gap {r.gap} + printer error {error} is within "
                          f"{HEADROOM_MM} of its loose limit {r.loose_limit}")
    return errors


_CLEARANCE_NAME = re.compile(r"(^|_)(CLR|CLEAR|CLEARANCE|GAP|FIT|BACKLASH|SLOP)(_|$)", re.I)


def lint(path):
    """[(line, name, value)] for float literals assigned to a clearance-like name."""
    with open(path, encoding="utf-8") as f:
        return lint_text(f.read())


def lint_text(source):
    """lint() on source text."""
    tree = ast.parse(source)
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
