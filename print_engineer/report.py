"""Writes a report or output file so that a link at its path is replaced, never written through.

A symlink or a hard link at the output path would send the bytes to the linked file. The new bytes go to a temp file
beside the output (same folder, same extension, so f3d, ffmpeg and trimesh still see the format), and os.replace then
swaps it in: the link is gone and its target keeps its content. Never resolve the path (realpath) first: that would
write through the link again. Only its folder is resolved."""
import contextlib
import os
import shutil
import uuid


@contextlib.contextmanager
def replacing(path):
    """Yield a new temp path beside `path` for any writer; on success it replaces `path`, on error it is removed."""
    # the folder is resolved as the OS does (link/.. is the link target's parent); the file name itself never is
    folder = os.path.realpath(os.path.dirname(path) or ".")
    path = os.path.join(folder, os.path.basename(path))
    stem, ext = os.path.splitext(os.path.basename(path))
    tmp = os.path.join(folder, f".{stem}.{uuid.uuid4().hex[:12]}{ext}")
    try:
        yield tmp
        if os.path.isfile(path) and not os.path.islink(path):       # keep a private report private
            try:
                shutil.copymode(path, tmp)
            except OSError:
                pass
        os.replace(tmp, path)
    finally:
        if os.path.lexists(tmp):
            os.remove(tmp)


def write_text(path, text):
    with replacing(path) as tmp, open(tmp, "x", encoding="utf-8") as f:
        f.write(text)


def write_bytes(path, data):
    with replacing(path) as tmp, open(tmp, "xb") as f:
        f.write(data)


def folder(path):
    """Make the output folder `path`; refuse it when it is a symlink, so nothing is written or deleted through it."""
    if os.path.islink(path):
        raise OSError(f"{path} is a symlink: remove it, the output folder must be a real folder")
    os.makedirs(path, exist_ok=True)
