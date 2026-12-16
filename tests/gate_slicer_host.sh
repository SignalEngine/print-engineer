#!/usr/bin/env bash
# G7b: on a machine with OrcaSlicer, the README printable and orient commands print what the example folder expects.
cd "$(dirname "$0")/.." || exit 2
PY=${PY:-.venv/bin/python}
[ -x "${ORCA_SLICER:-$(command -v orca-slicer)}" ] || { echo "G7b FAIL: no OrcaSlicer (set ORCA_SLICER)"; exit 1; }
export ENG_VIEW=0 PYTHONPATH="$PWD"
failed=0
compare() {     # compare <expected file> <README command arguments...>
    local expected=$1; shift
    grep -qxF ".venv/bin/print-engineer $*" README.md || { echo "not a README command: $*"; failed=1; }
    local got; got=$(mktemp)
    "$PY" -B -m print_engineer "$@" > "$got" || { echo "exit $?: $*"; failed=1; }
    diff "$expected" "$got" || { echo "differs: $*"; failed=1; }
    rm -f "$got"
}
compare examples/openscad-box/expected-printable.txt printable examples/openscad-box/after
compare examples/openscad-box/expected-orient.txt orient examples/openscad-box/after/lid.stl
[ $failed -eq 0 ] && echo "G7b PASS" || { echo "G7b FAIL"; exit 1; }
