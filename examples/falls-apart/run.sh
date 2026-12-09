#!/usr/bin/env bash
# Checks the failing design, then the fixed one. PE overrides the program, e.g. PE=print-engineer.
cd "$(dirname "$0")" || exit 2
PE=${PE:-../../.venv/bin/print-engineer}
export ENG_VIEW=0
for design in before after; do
    echo "== $design"
    $PE check "$design"
    echo "exit $?"
done
