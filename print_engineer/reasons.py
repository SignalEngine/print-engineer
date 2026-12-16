"""Words for the reasons `check` prints: why a part is not held, where it is blocked, where parts overlap, which axis is loose.
Text only: nothing here changes a PASS, NOTE or FAIL."""


NEAR_MM = 0.01      # parts whose own first contact is this close to the nearest one are named with it


def axis_name(direction):
    """"x", "y" or "z" for a unit direction such as (0, 0, 1)."""
    return "xyz"[[bool(c) for c in direction].index(True)]


def mm(value):
    """A distance for a sentence: one decimal, two when one decimal would read as 0.0 or 1.0 (a push is 1 mm)."""
    if not value:
        return "0"
    text = f"{value:.1f}"
    return f"{value:.2f}" if text in ("0.0", "1.0") else text


def blocked(solid, others, v, limit, hits, travel):
    """(distance, [names hit]) for a slide along v: the first contact within `limit`, and every part whose own first
    contact is within NEAR_MM of it.
    `hits` is hold._hits and `travel` is hold.free_travel (passed in: hold imports this module)."""
    each = {name: travel(solid, {name: other}, v, limit) for name, other in others.items()}
    t = min(each.values(), default=limit)
    if t >= limit:
        return None, []
    return t, [name for name, d in each.items() if d < limit and d <= t + NEAR_MM]


def overlap_place(box):
    """x 1.0..2.0, y 3.0..4.0, z 5.0..6.0 from a manifold bounding box [x0, y0, z0, x1, y1, z1]."""
    return ", ".join(f"{a} {box[i]:.1f}..{box[i + 3]:.1f}" for i, a in enumerate("xyz"))
