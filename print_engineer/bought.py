#!/usr/bin/env python3
"""Registry of bought parts. A size is only accepted with a caliper, datasheet or STEP source and a ref.
A part may carry "keepout" boxes ({"name", "size", "offset", "source", "ref"}, offset from the part's box centre, before
rot): room no printed part may fill, such as a plug in a socket.
Usage: python bought.py --caliper-list    (the parts to measure with calipers)"""
import json
import math
import os
import sys

import manifold3d as mf

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "references", "bought-parts.json")
SOURCES = ("caliper", "datasheet", "step")


def load():
    with open(PATH, encoding="utf-8") as f:
        return json.load(f)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _vector(value, positive=False):
    return (isinstance(value, list) and len(value) == 3
            and all(type(v) in (int, float) and math.isfinite(v) and (v > 0 or not positive) for v in value))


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
