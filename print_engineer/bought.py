#!/usr/bin/env python3
"""Registry of bought parts. A size is only accepted with a caliper, datasheet or STEP source and a ref.
A part may carry "keepout" boxes ({"name", "size", "offset", "source", "ref"}, offset from the part's box centre, before
rot): room no printed part may fill, such as a plug in a socket.
Usage: python bought.py --caliper-list    (the parts to measure with calipers)"""
import json
import math
import os
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import manifold3d as mf

if __package__ in (None, ""):  # run as `python3 bought.py`: make the checkout's package importable
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from print_engineer import names  # noqa: E402

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "references", "bought-parts.json")
SOURCES = ("caliper", "datasheet", "step")


class RegistryError(ValueError):
    pass


def _user_path():
    override = os.environ.get("PRINT_ENGINEER_BOUGHT")
    if override:
        return os.path.realpath(override)
    config = os.environ.get("XDG_CONFIG_HOME", "")
    if not os.path.isabs(config):
        config = os.path.expanduser("~/.config")
    return os.path.realpath(os.path.join(config, "print-engineer", "bought-parts.json"))


FOLDER_FILE = "bought-parts.json"


def folder_path(folder):
    """<folder>/bought-parts.json. A link is refused: the file must travel with the design, not point outside it."""
    path = os.path.join(os.path.realpath(folder), FOLDER_FILE)
    if os.path.islink(path):
        raise RegistryError(f"{path}: must be a regular file in the design folder, not a link")
    return path


def _record(registry, name):
    """(section, entry) for a name in either section, or None: a part and a caliper note under one name are a clash."""
    for key in ("parts", "caliper"):
        if name in registry[key]:
            return key, registry[key][name]
    return None


def _read_user(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {"parts": {}, "caliper": {}}
    except (OSError, ValueError) as e:
        raise RegistryError(f"{path}: {e}") from e


def load(folder=None):
    """Merge the shipped registry with the user's measured parts, then the design folder's own bought-parts.json."""
    shipped = load_shipped()
    user_path = _user_path()
    user = _read_user(user_path)
    _validate_user(user_path, user, shipped)
    layers = [user]
    if folder is not None:
        local_path = folder_path(folder)
        local = _read_user(local_path)
        _validate_user(local_path, local, shipped)
        for name in [*local["parts"], *local["caliper"]]:     # two records for one part is a mistake to show, not to pick from
            if _record(user, name) not in (None, _record(local, name)):
                raise RegistryError(f"{local_path}: {name}: differs from the entry in {user_path}")
        layers.append(local)
    merged = {"parts": dict(shipped["parts"]), "caliper": dict(shipped["caliper"])}
    for layer in layers:
        merged["parts"].update(layer["parts"])
        merged["caliper"].update(layer["caliper"])
        for name in layer["parts"]:
            merged["caliper"].pop(name, None)
    return merged


def add(name, size, source, ref, keepouts=(), folder=None):
    """Write to the user registry, or to <folder>/bought-parts.json when folder is given."""
    problem = names.plus_problem(name, "bought-parts.json")
    if problem:
        raise RegistryError(problem)
    if folder is not None and not os.path.isdir(folder):
        raise RegistryError(f"no such folder: {folder}")
    target = Path(_user_path() if folder is None else folder_path(folder))
    target.parent.mkdir(parents=True, exist_ok=True)
    # Lock a separate file so replacing the registry never changes the lock.
    with target.with_name(target.name + ".lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt

            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX)
        other = None
        if folder is not None:      # the user registry is read and checked too: the next load compares the two
            # shortcut: the user file is not locked here (one lock, no deadlock when both paths are one file); a user
            # add racing this one can still leave a clash, which the next load refuses by name (fails closed).
            user_path = _user_path()
            other = (user_path, _read_user(user_path))
            _validate_user(user_path, other[1], load_shipped())
        _add_locked(target, name, size, source, ref, keepouts, other)


def _add_locked(target, name, size, source, ref, keepouts=(), other=None):
    path = str(target)
    user = _read_user(path)
    shipped = load_shipped()
    _validate_user(path, user, shipped)
    if name in user["parts"]:
        raise RegistryError(f"{path}: {name}: already added; edit {path} to change it")
    if name in shipped["parts"]:
        raise RegistryError(f"{name}: already a shipped part")
    if source in ("datasheet", "step") and not _web_ref(ref):
        raise RegistryError(f"{name}: {source} ref must be an http:// or https:// URL with a host")
    if source == "caliper" and not ref.strip():
        raise RegistryError(f"{name}: caliper ref must describe the measurement")
    row = {"size": size, "source": source, "ref": ref}
    if keepouts:
        row["keepout"] = [_keepout(k, source, ref) for k in keepouts]
    problems = errors({"parts": {name: row}, "caliper": {}})
    if problems:
        raise RegistryError(problems[0])
    if other and _record(other[1], name) not in (None, ("parts", row)):    # load(folder) would refuse it next
        raise RegistryError(f"{path}: {name}: differs from the entry in {other[0]}")
    user["parts"][name] = row
    stream = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=target.parent, delete=False
    )
    pending = Path(stream.name)
    try:
        with stream:
            stream.write(json.dumps(user, indent=2, sort_keys=True) + "\n")
        pending.replace(target)
    finally:
        pending.unlink(missing_ok=True)


def _keepout(k, source, ref):
    """One --keepout NAME X Y Z OX OY OZ as a registry box; it shares the part's source and ref."""
    try:
        numbers = [float(v) for v in k[1:]]
    except ValueError as e:
        raise RegistryError(f"keep-out {k[0]!r}: size and offset must be 6 numbers") from e
    return {"name": k[0], "size": numbers[:3], "offset": numbers[3:], "source": source, "ref": ref}


def _validate_user(path, user, shipped):
    problems = errors(user)
    if problems:
        raise RegistryError(f"{path}: {problems[0]}")
    for name, part in user["parts"].items():
        if name in shipped["parts"]:
            raise RegistryError(f"{path}: {name}: already a shipped part")
        entries = [(name, part)]
        entries.extend((f"{name} keep-out {item.get('name')!r}", item)
                       for item in part.get("keepout", []) if isinstance(item, dict))
        for label, item in entries:
            source, ref = item.get("source"), item.get("ref")
            if source in ("datasheet", "step") and not _web_ref(ref):
                raise RegistryError(f"{path}: {label}: {source} ref must be an http:// or https:// URL with a host")


def _web_ref(ref):
    if not ref.startswith(("http://", "https://")) or any(c.isspace() for c in ref):
        return False
    try:
        return bool(urlsplit(ref).hostname)
    except ValueError:
        return False


def load_shipped():
    try:
        with open(PATH, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        raise RegistryError(f"{PATH}: {e}") from e
    problems = errors(data)
    if problems:
        raise RegistryError(f"{PATH}: {problems[0]}")
    return data


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _vector(value, positive=False):
    try:
        return (isinstance(value, list) and len(value) == 3
                and all(type(v) in (int, float) and math.isfinite(v) and (v > 0 or not positive) for v in value))
    except OverflowError:  # JSON integers can exceed the geometry engine's float range.
        return False


def _sourced(label, p):
    """The rules every box in the registry follows: a part's own and each of its keep-outs."""
    out = []
    if not _vector(p.get("size"), positive=True):
        out.append(f"{label}: size must be 3 positive numbers")
    if p.get("source") not in SOURCES:
        out.append(f"{label}: source {p.get('source')!r} is not one of {SOURCES}")
    if not _text(p.get("ref")):
        out.append(f"{label}: no ref")
    return out


def errors(registry):
    if not isinstance(registry, dict) or not all(isinstance(registry.get(k), dict) for k in ("parts", "caliper")):
        return ['registry must be {"parts": {...}, "caliper": {...}}']
    out = []
    for name, p in registry["parts"].items():
        p = p if isinstance(p, dict) else {}
        out += _sourced(name, p)
        keepouts = p.get("keepout", [])
        if not isinstance(keepouts, list):
            out.append(f"{name}: keepout must be a list")
            continue
        for k in keepouts:
            k = k if isinstance(k, dict) else {}
            label = f"{name} keep-out {k.get('name')!r}"
            out += _sourced(label, k)
            if not _text(k.get("name")):
                out.append(f"{label}: no name")
            if not _vector(k.get("offset")):
                out.append(f"{label}: offset must be 3 numbers")
    for name, c in registry["caliper"].items():
        if not (isinstance(c, dict) and _text(c.get("measure")) and _text(c.get("why"))):
            out.append(f"{name}: caliper entry needs measure and why")
    return out


def box(name, pos, rot, registry):
    """The part as a box of its registry size, rotated about world X, then Y, then Z, centred on pos."""
    if name in registry["caliper"]:
        raise ValueError(f"{name}: no trusted size, measure it first (bought.py --caliper-list)")
    if name not in registry["parts"]:
        raise ValueError(f"unknown bought part {name!r}")
    return mf.Manifold.cube(registry["parts"][name]["size"], True).rotate(rot).translate(pos)


def keepouts(name, pos, rot, registry):
    """[(keep-out name, box)] of a placed part, turned and moved with it."""
    return [(k["name"], mf.Manifold.cube(k["size"], True).translate(k["offset"]).rotate(rot).translate(pos))
            for k in registry["parts"][name].get("keepout", [])]


if __name__ == "__main__":
    if sys.argv[1:] != ["--caliper-list"]:
        sys.exit("usage: bought.py --caliper-list")
    registry = load()
    problems = errors(registry)
    if problems:
        sys.exit("\n".join(problems))
    for name, c in registry["caliper"].items():
        print(f"{name}: measure {c['measure']} (why: {c['why']})")
