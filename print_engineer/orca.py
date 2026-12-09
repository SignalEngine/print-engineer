"""Where OrcaSlicer and its printer profiles are. Order: ORCA_SLICER (the CLI's --orca sets it), `orca-slicer` on PATH,
the macOS app. Profiles: ORCA_PROFILES, else next to the program. The macOS paths are coded but untested."""
import os
import shutil

MAC_APP = "/Applications/OrcaSlicer.app/Contents/MacOS/OrcaSlicer"
INSTALL = ("OrcaSlicer not found: install it from https://github.com/SoftFever/OrcaSlicer/releases, "
           "then set ORCA_SLICER or pass --orca PATH")


def find():
    """The OrcaSlicer program, or None. A path given in ORCA_SLICER that is not there is not replaced by another."""
    given = os.environ.get("ORCA_SLICER")
    if given:
        return os.path.abspath(given) if os.path.isfile(given) else None
    return shutil.which("orca-slicer") or (MAC_APP if os.path.isfile(MAC_APP) else None)


def profiles_root(binary):
    given = os.environ.get("ORCA_PROFILES")
    if given:
        return given
    folder = os.path.dirname(os.path.realpath(binary)) if binary else ""
    if os.path.basename(folder) == "MacOS":
        return os.path.join(os.path.dirname(folder), "Resources", "profiles")
    if os.path.basename(folder) == "bin":
        folder = os.path.dirname(folder)
    return os.path.join(folder, "resources", "profiles")


def problem(binary, profiles):
    """One line saying why slicing cannot run, or None."""
    if not binary:
        return INSTALL
    if not os.path.isdir(os.path.join(profiles, "BBL")):
        return "OrcaSlicer profiles not found: set ORCA_PROFILES to its resources/profiles folder"
    return None
