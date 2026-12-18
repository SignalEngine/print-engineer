#!/usr/bin/env bash
# Checks that the strip (design.py draws it) prints. Needs OrcaSlicer. PE overrides the program, e.g. PE=print-engineer.
cd "$(dirname "$0")" || exit 2
PE=${PE:-../../.venv/bin/print-engineer}
$PE printable .
status=$?
echo "exit $status"
exit "$status"
