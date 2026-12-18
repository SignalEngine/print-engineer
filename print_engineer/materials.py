"""Printed material data: references/materials.json, one sourced row per material. stdlib only.
Strength along the layers is the XY value. Across the layers it is the sourced Z value, else Z_DEFAULT x XY."""
import functools
import json
import os
import re

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "references", "materials.json")
Z_DEFAULT = 0.33    # research ST b1: lowest sourced Z/XY (Prusa r, PLA and PC Blend), INFER
FIELDS = ("xy_mpa", "xy_source", "z_mpa", "z_source", "z_flag", "heat_c", "heat_kind", "heat_source",
          "uv_note", "humid_note", "creep_note", "a1_filament", "label")


@functools.cache
def load():
    with open(PATH, encoding="utf-8") as f:
        return json.load(f)["MATERIAL"]


def names():
    return list(load())


def row(name):
    if name not in load():
        raise KeyError(f"no material row for {name}; known: {', '.join(names())}")
    return load()[name]


def number(x):
    """2 decimals at most, no trailing zeros."""
    return f"{x:.2f}".rstrip("0").rstrip(".")


def short(text):
    """The text without its URLs: they stay in materials.json."""
    return re.sub(r"\s*https?://[^\s,;)]+", "", text)


def strength(name, layers):
    """(MPa, "XY 59 MPa (source)") for a load "along" or "across" the layers."""
    r = row(name)
    if layers == "along":
        return r["xy_mpa"], f"XY {number(r['xy_mpa'])} MPa ({short(r['xy_source'])})"
    if layers != "across":
        raise ValueError(f'layers must be "along" or "across", got {layers!r}')
    if r["z_mpa"] is not None:
        return r["z_mpa"], f"Z {number(r['z_mpa'])} MPa ({short(r['z_source'])})"
    mpa = Z_DEFAULT * r["xy_mpa"]
    return mpa, f"Z {number(mpa)} MPa ({Z_DEFAULT} x XY, INFER; {short(r['xy_source'])}; {r['z_flag']})"


def heat(name):
    """(softening limit in C or None, "HDT 1.8 MPa, source")."""
    r = row(name)
    source = short(r["heat_source"])
    return r["heat_c"], source if r["heat_c"] is None else f"{r['heat_kind']}, {source}"


def table_errors(table=None):
    errors = []
    for name, r in (load() if table is None else table).items():
        if set(r) != set(FIELDS):
            errors.append(f"{name}: missing or extra keys {sorted(set(r) ^ set(FIELDS))}")
            continue
        if not r["xy_mpa"] or "http" not in r["xy_source"]:
            errors.append(f"{name}: xy_mpa needs a value and a source with a URL")
        if r["z_mpa"] is not None and not r["z_source"]:
            errors.append(f"{name}: z_mpa has no source")
        if not r["heat_source"]:
            errors.append(f"{name}: heat_source is empty")
        if r["heat_c"] is not None and not r["heat_kind"]:
            errors.append(f"{name}: heat_c has no heat_kind")
        if not r["a1_filament"].endswith("@BBL A1"):
            errors.append(f"{name}: a1_filament is not an A1 profile")
    return errors
