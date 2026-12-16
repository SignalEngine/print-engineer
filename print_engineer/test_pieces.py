"""A small test coupon: a filament pin in a blind bore, closed by a keyed part glued on top."""
import trimesh

from print_engineer.parts import glue_key, pin

PIN_LENGTH = 5.0


def pin_coupon(blocked=True):
    """The pin in a glued pair: blind bore in the keyed base, the keyed part on top closes it.
    blocked=False leaves the part off (the tests' seeded defect)."""
    key = glue_key.build({"base_t": 7.0})      # the bore floor is the thin wall: 1.5 mm, not 0.5
    joint = pin.build({"bore": "base.stl", "blockers": ["base.stl", "part.stl"], "length": PIN_LENGTH})
    solids = {"base": trimesh.boolean.difference([key["solids"]["base"], joint["cutter"]]), "pin": joint["solids"]["pin"]}
    mates, steps, glued = list(joint["mates"]), list(joint["assembly"]), []
    if blocked:
        solids["part"] = key["solids"]["part"]
        mates += key["mates"]   # glue mate judged on the PLA glue row; no PETG-CF glue row exists yet
        glued = key["glued"]
    else:
        steps = steps[:-1]
        steps[-1] = {"add": steps[-1]["add"]}
    return {"solids": solids, "mates": mates, "assembly": steps, "fixed": joint["fixed"], "glued": glued, "stock": joint["stock"]}
