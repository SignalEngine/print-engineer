#!/usr/bin/env bash
# G7a: in a clean python:3.12-slim container (nothing mounted), clone this repo from a bundle, install as the README
# says, and compare. Needs Docker and about 2 GB of free disk.
cd "$(dirname "$0")/.." || exit 2
work=$(mktemp -d)
box=print-engineer-g7a-$$
trap 'docker rm -f "$box" >/dev/null 2>&1; rm -rf "$work"' EXIT
git bundle create "$work/repo.bundle" HEAD >/dev/null 2>&1 || exit 2

cat > "$work/inside.sh" <<'INSIDE'
set -u
fail() { echo "G7a FAIL: $*"; exit 1; }
apt-get update -qq && apt-get install -y -qq git >/dev/null || fail "no git"
cd /tmp && git clone -q repo.bundle probe || fail "bundle"
# the README quick start, with only the clone address swapped
sed -n '/^## Try it in 60 seconds/,/^## /p' probe/README.md | sed -n '1,/^```$/!{/^```$/q;p}' \
    | sed 's#https://github.com/SignalEngine/print-engineer#/tmp/repo.bundle print-engineer#' > quick.sh
grep -qxF './install.sh' quick.sh || fail "the README install line was not found"
set -e; . ./quick.sh; set +e
for example in drawer-rattle falls-apart openscad-box from-a-request shaped-pocket screwed-lid; do
    bash "examples/$example/run.sh" > got.txt || fail "$example exit $?"
    diff "examples/$example/expected.txt" got.txt || fail "$example differs"
done
out=$(.venv/bin/print-engineer printable examples/openscad-box/after 2>&1); code=$?
[ $code -eq 2 ] && [[ $out == *"OrcaSlicer not found"* ]] || fail "printable: exit $code: $out"
./install.sh --check > check.txt || fail "install.sh --check"
grep -q '^missing OrcaSlicer: ' check.txt || fail "check.txt does not report OrcaSlicer as missing"
while IFS= read -r line; do
    [[ $line == found\ * ]] && continue
    name=${line#missing }; name=${name%%: *}
    grep -F "| $name |" README.md | grep -qF "${line#*: }" || fail "README wording differs: $line"
done < check.txt
# the container has no f3d, so guide must stop with one line and exit 2
out=$(.venv/bin/print-engineer guide examples/drawer-rattle/after 2>&1); code=$?
[ $code -eq 2 ] && [[ $out == *"f3d not found"* ]] || fail "guide: exit $code: $(echo "$out" | tail -1)"
echo "G7a PASS"
INSIDE

docker run -d --name "$box" python:3.12-slim sleep 3600 >/dev/null || { echo "G7a FAIL: no container"; exit 1; }
docker cp "$work/repo.bundle" "$box:/tmp/repo.bundle" && docker cp "$work/inside.sh" "$box:/tmp/inside.sh" || exit 2
docker exec "$box" bash /tmp/inside.sh
