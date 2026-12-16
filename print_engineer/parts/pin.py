"""A length of 1.75 filament as a pin, trapped by the parts on both ends. Axis along z, centred on `at`; no glue.
Gap: fits "rotate" PETG-CF (Bambu Lab A1 test: a 2.3 hole turns, 2.0 seized).
The caller names the bored part and the two blocking parts as (under, over); under may be the bored part (blind hole)."""
import manifold3d as mf

from print_engineer import fits
from print_engineer.parts import mesh, settings

SEGMENTS = 64
FILAMENT_D = 1.75
END_ROOM = 0.5  # shortcut: bore deeper than the pin for a hand-cut length; no measured source, replace after a cut-length test


def build(params):
    p = settings({"bore": None, "blockers": None, "length": None, "at": None, "gap": fits.gap("rotate", "PETG-CF")[0]},
                 params)
    bore, blockers, length = p["bore"], p["blockers"], p["length"]
    if not (bore and length and blockers and len(blockers) == 2 and blockers[0] != blockers[1] and blockers[1] != bore):
        raise ValueError("name bore, length and two different blockers (under, over); the bored part cannot be 'over'")
    if not length > 0:
        raise ValueError(f"length must be over 0, got {length}")
    at = p["at"] or (0.0, 0.0, -length / 2)

    def rod(r, extra=0.0):     # extra length goes below the pin (the blind end of the bore)
        return mf.Manifold.cylinder(length + extra, r, r, SEGMENTS, True).translate((at[0], at[1], at[2] - extra / 2))

    steps = [{"add": [bore], "down": "-z"}]
    if blockers[0] != bore:
        steps.append({"add": [blockers[0]], "down": "-z"})
    steps += [{"add": ["pin.stl"], "down": "-z"}, {"add": [blockers[1]]}]
    return {"solids": {"pin": mesh(rod(FILAMENT_D / 2))}, "cutter": mesh(rod(FILAMENT_D / 2 + p["gap"], END_ROOM)),
            "mates": [{"a": "pin.stl", "b": bore, "kind": "rotate", "material": "PETG-CF"}],
            "assembly": steps, "fixed": [bore], "glued": [], "stock": {"pin.stl": {"diameter": FILAMENT_D}}}
