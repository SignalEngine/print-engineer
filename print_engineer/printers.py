"""--printer: which machine, process and filament a slice uses.
A path is a project .3mf saved by OrcaSlicer or Bambu Studio (its Metadata/project_settings.config); anything else is a
printer name from printer_catalog, with that machine's default 0.20 mm process and a generic PLA."""
import contextlib
import json
import os
import tempfile
import zipfile

from print_engineer import orca, slice_gate

DEFAULT = (os.path.join("machine", "Bambu Lab A1 0.4 nozzle.json"),
           os.path.join("process", "0.20mm Standard @BBL A1.json"),
           os.path.join("filament", "Generic PLA @BBL A1.json"))


class SetupError(Exception):
    """One line for stderr; exit 2."""


def _label(paths):
    return " / ".join(os.path.basename(p)[:-5] for p in paths)


def _from_catalog(name):
    from print_engineer import printer_catalog
    wanted = printer_catalog.slug(name)
    entries = printer_catalog.build(slice_gate.PROFILES_ROOT, log=lambda line: None)
    hits = [e for e in entries if wanted == e["id"]] or [e for e in entries if wanted == printer_catalog.slug(e["name"])]
    if len(hits) > 1:      # a bare model name two brands share: never pick one silently
        raise SetupError(f"printer name {name} matches several: {', '.join(e['id'] for e in hits)} (give one of these)")
    if hits:
        return [os.path.join(slice_gate.PROFILES_ROOT, hits[0][k]) for k in ("machine", "process", "filament")]
    close = [f"{e['brand']} {e['name']}" for e in entries if wanted and wanted in e["id"]][:5]
    raise SetupError(f"unknown printer: {name}" + (f" (did you mean: {', '.join(close)})" if close else ""))


def _from_project(path, folder):
    """The project's one flat config as the three files the slicer loads. Each holds every setting; its type and name
    say which slot it fills."""
    from print_engineer import printer_catalog
    try:
        with zipfile.ZipFile(path) as z:
            config = json.loads(z.read("Metadata/project_settings.config"))
        names = {"machine": config["printer_settings_id"], "process": config["print_settings_id"],
                 "filament": printer_catalog._first(config["filament_settings_id"])}
        if not all(isinstance(n, str) and n for n in names.values()):
            raise ValueError("empty preset name")
    except KeyError:
        raise SetupError(f"{os.path.basename(path)}: no printer settings in it (save it as a project 3MF)") from None
    except (OSError, ValueError, TypeError, IndexError, zipfile.BadZipFile):
        raise SetupError(f"{os.path.basename(path)}: not a readable project 3MF") from None
    # which keys belong to a filament: the filament file must hold only those (the slicer crashes on the others)
    filament_keys = set(slice_gate.resolve_profile(os.path.join(slice_gate.PROFILES, DEFAULT[2])))
    paths = []
    for kind, name in names.items():
        profile = {k: v for k, v in config.items()
                   if (kind != "filament" or k in filament_keys) and not k.startswith("compatible_") and k != "inherits"}
        # a "User" machine with no system parent is refused as incompatible with its own process (exit -17)
        profile.update(type=kind, name=name, **{"from": "system" if kind == "machine" else "User"})
        if kind != "machine":
            profile["compatible_printers"] = [names["machine"]]
        paths.append(os.path.join(folder, f"{kind}.json"))
        with open(paths[-1], "w", encoding="utf-8") as f:
            json.dump(profile, f)
    return paths, " / ".join(names.values())


@contextlib.contextmanager
def chosen(printer=None):
    """Yields (slice_gate's --machine/--process/--filament arguments, the label naming all three)."""
    problem = orca.problem(slice_gate.ORCA_BIN, slice_gate.PROFILES_ROOT)
    if problem:
        raise SetupError(problem)
    with tempfile.TemporaryDirectory() as folder:
        if printer and os.path.exists(printer):
            paths, label = _from_project(printer, folder)
        else:
            paths = _from_catalog(printer) if printer else [os.path.join(slice_gate.PROFILES, p) for p in DEFAULT]
            if not all(os.path.isfile(p) for p in paths):
                raise SetupError("OrcaSlicer has no profile for that printer: set ORCA_PROFILES")
            label = _label(paths)
        yield (["--machine", paths[0], "--process", paths[1], "--filament", paths[2]], label)
