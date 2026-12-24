"""Ownership of an output folder: a command that writes a folder (`styled/`, `look-target/`) records every file it wrote in
`.pe-owned.json`, and only replaces a folder whose contents still match that record. Anything else in it is the user's."""
import hashlib
import json
import os
import stat
import shutil

MANIFEST = ".pe-owned.json"
RECORDED = {"look-target", "3d-builds"}      # folders whose own command always leaves a record in them


class NotOwned(Exception):
    """One line for stderr."""


def _within(child, parent):
    """True when child is parent or below it. False across drives (commonpath raises there), never an exception."""
    try:
        return os.path.commonpath([parent, child]) == os.path.normpath(parent)
    except ValueError:
        return False


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _walk(folder):
    """-> (files {relpath: path}, dirs {relpath}). Raises NotOwned on a link or junction (a dir whose realpath leaves)."""
    files, dirs = {}, set()
    root = os.path.realpath(folder)
    for r, ds, names in os.walk(folder):
        for n in ds + names:
            p = os.path.join(r, n)
            if os.path.islink(p) or (n in ds and not _within(os.path.realpath(p), root)):
                raise NotOwned("link")
        dirs.update(os.path.relpath(os.path.join(r, d), folder) for d in ds)
        files.update({os.path.relpath(os.path.join(r, n), folder): os.path.join(r, n) for n in names})
    return files, dirs


def write(folder, by):
    files, _ = _walk(folder)
    files.pop(MANIFEST, None)
    with open(os.path.join(folder, MANIFEST), "w", encoding="utf-8") as f:
        json.dump({"by": by, "files": {k: _sha(p) for k, p in sorted(files.items())}}, f, indent=1)


def check(folder, by, name, regenerated=None):
    """Raises NotOwned unless `folder` is absent or holds exactly what an earlier `by` run wrote. `regenerated(top_name)`
    marks top-level entries other commands write into this folder (they are replaced, not refused, unless one has its own
    record that no longer matches, or is RECORDED and holds a file that no record covers)."""
    if not os.path.lexists(folder):
        return
    bad = NotOwned(f"{name}/: has files {by} did not write; move them out first")
    if os.path.islink(folder) or not os.path.isdir(folder):
        raise bad
    try:
        with open(os.path.join(folder, MANIFEST), encoding="utf-8") as f:
            seen = json.load(f)
        owned = seen["files"]
        if seen["by"] != by or not isinstance(owned, dict):
            raise bad
        files, dirs = _walk(folder)
    except (OSError, ValueError, KeyError, TypeError, RecursionError, NotOwned):
        raise bad from None
    try:
        files.pop(MANIFEST, None)
        if regenerated:
            for k, p in files.items():
                if os.path.basename(k) == MANIFEST and k not in owned:
                    with open(p, encoding="utf-8") as f:
                        check(os.path.dirname(p), json.load(f)["by"], os.path.dirname(k))
            top = lambda rel: rel.replace(os.sep, "/").split("/")[0]
            recorded = {os.path.dirname(k) for k in files if os.path.basename(k) == MANIFEST}
            if any(top(k).casefold() in RECORDED and k not in owned and not recorded & {*_parents(k)} for k in files):
                raise bad
            files = {k: p for k, p in files.items() if k in owned or not regenerated(top(k))}
            dirs = {d for d in dirs if not regenerated(top(d))}
        allowed = {os.path.dirname(k) for k in owned} | {d for k in owned for d in _parents(k)}
        if set(files) - set(owned) or dirs - allowed:
            raise bad
        for k, p in files.items():
            if _sha(p) != owned[k]:
                raise bad
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        raise bad from None


def _parents(rel):
    d = os.path.dirname(rel)
    while d:
        yield d
        d = os.path.dirname(d)


def copy_mode(source, target):
    """Gives `target` the access bits of `source`, never setuid, setgid or sticky; the owner can always write it (and
    enter it, for a folder), as print-engineer edits its copies."""
    mode = stat.S_IMODE(os.stat(source).st_mode) & 0o777
    if os.stat(source).st_gid != os.stat(target).st_gid:
        mode &= ~0o070      # the copy's group is not the one these bits were for
    os.chmod(target, mode | (stat.S_IRWXU if os.path.isdir(target) else stat.S_IRUSR | stat.S_IWUSR))


def replace(folder, by, name, new, regenerated=None, mode=None):
    """Removes the old `folder` (after check) and renames `new` into its place, with the umask's normal folder mode
    (mkdtemp makes it 0700)."""
    check(folder, by, name, regenerated)
    mask = os.umask(0)
    os.umask(mask)
    os.chmod(new, (0o777 & ~mask) if mode is None else mode)
    shutil.rmtree(folder, ignore_errors=True)
    os.rename(new, folder)
