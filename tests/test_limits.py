"""No limit or gap moved while copying: every number in the judging modules equals the upstream snapshot.

The snapshot (upstream_limits.json) was made once from the upstream commit named in UPSTREAM.md:
    python tests/test_limits.py <folder holding that commit's fits.py, slop.py, ...>"""
import ast
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODULES = ("fits", "slop", "printable", "bridges", "sweep")


def numbers(source):
    """{scope: [every number in it, in order]}: a scope is a function, class or module-level assignment.
    main() is left out: it holds exit codes and printing, not limits."""
    out = {}
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign):
            name = ast.unparse(node.targets[0])
        elif isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            name = node.name
        else:
            continue
        found = [n for n in ast.walk(node) if isinstance(n, ast.Constant) and type(n.value) in (int, float)]
        if found and name != "main":
            out[name] = [n.value for n in sorted(found, key=lambda n: (n.lineno, n.col_offset))]
    return out


def snapshot(folder):
    return {m: numbers((Path(folder) / f"{m}.py").read_text(encoding="utf-8")) for m in MODULES}


def test_every_upstream_number_is_unchanged():
    upstream = json.loads((HERE / "upstream_limits.json").read_text(encoding="utf-8"))
    ours = snapshot(HERE.parent / "print_engineer")
    assert set(upstream) == set(MODULES) and all(upstream.values())
    for module, scopes in upstream.items():
        for scope, values in scopes.items():
            assert ours[module].get(scope) == values, f"{module}.{scope}"
        assert not set(ours[module]) - set(scopes), f"new numbers in {module}: {set(ours[module]) - set(scopes)}"

# The seven rows at 0af4d52, when they were Python (ROWS + TIGHT_MIN): kind, material, gap, loose_limit, tight_min.
OLD_ROWS = [("glue", "PLA", 0.15, 0.30, 0.0), ("slide", "PLA", 0.30, 0.45, 0.05), ("rotate", "PLA", 0.30, 0.45, 0.05),
            ("rotate", "PETG-CF", 0.275, 0.45, 0.05), ("pivot-hold", "PLA", 0.20, 0.47, 0.05),
            ("print-in-place", "PLA", 0.71, 0.85, 0.20), ("printer-error", "any", 0.1, None, None)]


def test_shipped_rows_keep_the_old_values():
    rows = {(r["kind"], r["material"]): r for r in json.loads(
        (HERE.parent / "print_engineer" / "references" / "fit-rows.json").read_text(encoding="utf-8"))}
    for kind, material, gap, loose, tight in OLD_ROWS:
        r = rows[(kind, material)]
        assert (r["gap"], r["loose_limit"], r["tight_min"]) == (gap, loose, tight), (kind, material)


def test_a_moved_limit_is_seen():
    source = (HERE.parent / "print_engineer" / "printable.py").read_text(encoding="utf-8")
    changed = source.replace("MIN_WALL_MM = 0.8", "MIN_WALL_MM = 0.7")
    assert changed != source and numbers(changed)["MIN_WALL_MM"] != numbers(source)["MIN_WALL_MM"]


if __name__ == "__main__":
    (HERE / "upstream_limits.json").write_text(json.dumps(snapshot(sys.argv[1]), indent=1) + "\n", encoding="utf-8")
