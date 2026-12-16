#!/usr/bin/env bash
# Re-checks the design the skill drew for request.txt. PE overrides the program, e.g. PE=print-engineer.
cd "$(dirname "$0")" || exit 2
PE=${PE:-../../.venv/bin/print-engineer}
export ENG_VIEW=0
$PE check design
status=$?
echo "exit $status"
exit "$status"
