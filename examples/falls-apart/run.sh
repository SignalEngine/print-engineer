#!/usr/bin/env bash
# Checks the failing design, then the fixed one. PE overrides the program, e.g. PE=print-engineer.
cd "$(dirname "$0")" || exit 2
PE=${PE:-../../.venv/bin/print-engineer}
export ENG_VIEW=0
for design in before after; do
    echo "== $design"
    $PE check "$design"
    status=$?
    echo "exit $status"
    eval "${design}_status=$status"
done
# the run passes only when the check catches the broken design and passes the fixed one
[ "$before_status" = 1 ] && [ "$after_status" = 0 ]
