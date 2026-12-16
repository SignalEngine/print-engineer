"""Small JSON writer for assembly metadata authored by CAD scripts."""

import json
import os
import tempfile
from pathlib import Path


MIN_REMOVED_MM3 = 0.1      # a cut that removes less than this missed its target


def _volume(solid):
    volume = solid.volume       # build123d: an attribute; manifold: a call
    return volume() if callable(volume) else volume


def cut(body, *tools):
    """`body` minus each tool, one by one. Raises ValueError "cut N removed nothing" when tool N (from 1) takes less than
    MIN_REMOVED_MM3 off: a cut that lands in empty space must stop the script, not pass quietly. build123d and manifold;
    not SolidCraft or OpenSCAD."""
    for n, tool in enumerate(tools, 1):
        before = _volume(body)
        body = body - tool
        if before - _volume(body) < MIN_REMOVED_MM3:
            raise ValueError(f"cut {n} removed nothing")
    return body


class Assembly:
    """Collect explicit assembly and print declarations, then write their JSON."""

    def __init__(self, *, fixed, covers=None, glued=None, motion=None, chains=None,
                 flex=None, supports=None):
        self.fixed = fixed
        self.options = {
            "covers": covers,
            "glued": glued,
            "motion": motion,
            "chains": chains,
            "flex": flex,
        }
        self.supports = supports
        self.stock_parts = {}
        self.parts = {}
        self.mates = []
        self.steps = []

    def part(self, name, *, up, **fields):
        if name in self.parts:
            raise ValueError(f"part already registered: {name}")
        self.parts[name] = {"up": up, **fields}

    def stock(self, name, *, diameter):
        """Declare `name` as a cut length of filament: a bought rod, never printed (jobs.stock checks the mesh)."""
        if name in self.stock_parts:
            raise ValueError(f"stock already registered: {name}")
        self.stock_parts[name] = {"diameter": diameter}

    def mate(self, a, b, kind, material, **fields):
        row = {"a": a, "b": b, "kind": kind, "material": material}
        row.update(fields)
        self.mates.append(row)

    def step(self, add, *, down=None, **fields):
        row = {"add": add}
        if down is not None:
            row["down"] = down
        row.update(fields)
        self.steps.append(row)

    def write(self, folder, *, include_assembly=True):
        """Replace each metadata file atomically. Use a single writer per output folder."""
        from print_engineer import hold     # late: only write needs it, and it loads manifold3d
        problems = ([] if not include_assembly else hold.step_errors(self.steps)) + [
            f"stock {name}: remove it from print.json" for name in self.stock_parts if name in self.parts]
        if problems:      # before the folder or any file is touched
            raise ValueError("; ".join(problems))
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        assembly = {"steps": self.steps, "fixed": self.fixed}
        assembly.update((name, value) for name, value in self.options.items() if value is not None)
        if self.stock_parts:
            assembly["stock"] = self.stock_parts
        print_data = {"parts": self.parts}
        if self.supports is not None:
            print_data["supports"] = self.supports
        values = {
            "mates.json": self.mates,
            "assembly.json": assembly,
            "print.json": print_data,
        }
        if not include_assembly:
            target = folder / "assembly.json"
            if target.exists() or target.is_symlink():
                raise FileExistsError(f"cannot omit assembly.json while it exists: {target}")
            del values["assembly.json"]

        # Reject unusable paths before publishing any of the files.
        for name in values:
            target = folder / name
            if not target.is_symlink() and target.is_dir():
                raise IsADirectoryError(str(target))

        # Serialize every document first, so an invalid value cannot touch existing files.
        payloads = {name: (json.dumps(value, indent=1, allow_nan=False) + "\n").encode("utf-8")
                    for name, value in values.items()}
        pending = []
        try:
            for name, payload in payloads.items():
                with tempfile.NamedTemporaryFile(mode="wb", dir=folder, prefix=f".{name}.",
                                                 suffix=".tmp", delete=False) as handle:
                    pending.append((Path(handle.name), folder / name))
                    handle.write(payload)
            for temporary, target in pending:
                os.replace(temporary, target)
        except BaseException:
            for temporary, _ in pending:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
            raise
