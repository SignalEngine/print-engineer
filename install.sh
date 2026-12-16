#!/usr/bin/env bash
# ./install.sh          make .venv, install the checks, link the Claude Code skill
# ./install.sh --check  only report which tools are installed
# PYTHON=python3.12 ./install.sh   use that Python (default python3) to make .venv
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
BASE="${PYTHON:-python3}"
PYTHON="$HERE/.venv/bin/python"

if [ "${1:-}" = "--check" ]; then
    [ -x "$PYTHON" ] || PYTHON=$BASE
    exec env PYTHONPATH="$HERE" "$PYTHON" -P -B -m print_engineer doctor
fi
[ $# -eq 0 ] || { echo "usage: install.sh [--check]" >&2; exit 2; }

command -v "$BASE" >/dev/null || { echo "$BASE not found: set PYTHON to a Python 3.12 or newer" >&2; exit 2; }
"$BASE" -c 'import sys; sys.exit(sys.version_info < (3, 12))' || { echo "$BASE is older than Python 3.12 (set PYTHON to a newer one)" >&2; exit 2; }
SKILLS="$HOME/.claude/skills"
LINK="$SKILLS/print-engineer"
if [ -e "$LINK" ] && [ ! -L "$LINK" ]; then
    echo "$LINK is a real folder, not our link: move it away first" >&2
    exit 2
fi
[ -x "$PYTHON" ] || "$BASE" -m venv "$HERE/.venv"
"$PYTHON" -m pip install -q -e "$HERE"
mkdir -p "$SKILLS"
ln -sfn "$HERE/skills/print-engineer" "$LINK"

"$HERE/.venv/bin/print-engineer" --version
echo "skill linked: ~/.claude/skills/print-engineer"
"$HERE/.venv/bin/print-engineer" doctor
echo "run it with: .venv/bin/print-engineer"
