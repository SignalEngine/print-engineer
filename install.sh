#!/usr/bin/env bash
# ./install.sh          make .venv, install the checks, link the Claude Code skill
# ./install.sh --check  only report which tools are installed
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PYTHON="$HERE/.venv/bin/python"

if [ "${1:-}" = "--check" ]; then
    [ -x "$PYTHON" ] || PYTHON=python3
    exec env PYTHONPATH="$HERE" "$PYTHON" -B -m print_engineer doctor
fi
[ $# -eq 0 ] || { echo "usage: install.sh [--check]" >&2; exit 2; }

python3 -c 'import sys; sys.exit(sys.version_info < (3, 12))' || { echo "Python 3.12 or newer is needed" >&2; exit 2; }
SKILLS="$HOME/.claude/skills"
LINK="$SKILLS/print-engineer"
if [ -e "$LINK" ] && [ ! -L "$LINK" ]; then
    echo "$LINK is a real folder, not our link: move it away first" >&2
    exit 2
fi
[ -x "$PYTHON" ] || python3 -m venv "$HERE/.venv"
"$PYTHON" -m pip install -q -e "$HERE"
mkdir -p "$SKILLS"
ln -sfn "$HERE/skills/print-engineer" "$LINK"

"$HERE/.venv/bin/print-engineer" --version
echo "skill linked: ~/.claude/skills/print-engineer"
"$HERE/.venv/bin/print-engineer" doctor
echo "run it with: .venv/bin/print-engineer"
