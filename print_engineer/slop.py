"""Check a mate at its printed size, not its CAD size: tight = gap - printer error, loose = gap + printer error.
gap is the smallest surface distance between the two meshes (0 when they overlap)."""
import manifold3d as mf
import numpy as np
import trimesh

from print_engineer import fits, reasons

OUT_OF_ROUND_MM = 0.03   # round pin holes measure 0.000-0.006 apart between axes; a 0.12 teardrop roof 0.069
SEARCH_MM = 3.0         # parts further apart than this read as 3.0, which is over every loose limit
STEP_MM = 0.25          # step of the first-contact search
OVERLAP_MM3 = 1e-3      # below this an intersection is touching faces
CONTACT_MM3 = 1e-6      # contact in the play search: at OVERLAP_MM3 a round part sank 0.001-0.002 mm first, so play read long


def clean(mesh):
    """The mesh without zero-area triangles when they are all that keeps it open: CAD exporters leave them at rounded
    corners and crowns. Changed in place, and returned."""
    if not mesh.is_watertight and len(mesh.faces):
        mesh.update_faces(mesh.nondegenerate_faces())
        mesh.remove_unreferenced_vertices()      # a vertex only they used would count as a body
    return mesh


def manifold(mesh):
    mesh = mesh.copy()
    mesh.merge_vertices()
    clean(mesh)
    if not len(mesh.faces) or not mesh.is_watertight:
        raise ValueError("mesh is empty or not watertight")
    m = mf.Manifold(mf.Mesh(vert_properties=np.asarray(mesh.vertices, np.float32),
                            tri_verts=np.asarray(mesh.faces, np.uint32)))
    if m.status() != mf.Error.NoError or m.volume() <= 0:
        raise ValueError(f"mesh is not a solid: {m.status()}")
    return m


def load(path):
    return manifold(trimesh.load(path, force="mesh"))


def shrink(solid, error):
    if not error:      # a sphere of radius 0 is not a solid
        return solid
    return solid.minkowski_difference(mf.Manifold.sphere(error, 16))


def grow(solid, error):
    if not error:
        return solid
    return solid.minkowski_sum(mf.Manifold.sphere(error, 16))


AXES = ((1, 0, 0), (0, 1, 0), (0, 0, 1))


def first_contact(hits, dmax, iters):
    """How far a slide goes before hits(t) is first true; None when it is free all the way to dmax. Stepped from the
    start, not tried at the far end: contact can end again further along (a thin wall).
    shortcut: a contact shorter than STEP_MM can be stepped over, shrink the step if parts get that thin."""
    lo = 0.0
    while lo < dmax:
        hi = min(lo + STEP_MM, dmax)
        if hits(hi):
            for _ in range(iters):
                mid = (lo + hi) / 2
                lo, hi = (lo, mid) if hits(mid) else (mid, hi)
            return lo
        lo = hi
    return None


def travel(a, b, direction, steps=14):
    """How far a moves along direction before it overlaps b; None when it is still free at SEARCH_MM."""
    hits = lambda t: (a.translate(tuple(t * c for c in direction)) ^ b).volume() > CONTACT_MM3
    return first_contact(hits, SEARCH_MM, steps)


def half_plays(a, b, passes=3, axes=None):
    """Per-side clearance from free play on each axis blocked both ways (a pin in a hole: x and y).
    a is first centred in its play, so the result does not depend on where it sits in the CAD pose (review-gate P2):
    off-centre in a round hole, the play across the offset is also short until a is centred.
    `axes`, when given, is filled with the direction of each returned value (the last pass), in the same order."""
    for i in range(passes + 1):
        out = []
        if axes is not None:
            axes.clear()
        for d in AXES:
            t1, t2 = travel(a, b, d), travel(a, b, tuple(-c for c in d))
            if t1 is not None and t2 is not None:
                out.append((t1 + t2) / 2)
                if axes is not None:
                    axes.append(d)
                a = a.translate(tuple((t1 - t2) / 2 * c for c in d))
    return out


def check_mate(a, b, kind, material, error=None):
    """error: the per-side printer error to judge with. None = the row's own error_basis_mm, else the printer-error
    value; calibrate passes its own, because the row does not exist yet when the plate is measured."""
    overlap = (a ^ b).volume() > OVERLAP_MM3
    measured = 0.0 if overlap else a.min_gap(b, SEARCH_MM)
    # print-in-place links/rings move by design (proven files: play 1-1.7 mm): there the risk is fusing, judged by the gap
    where = []
    plays = [] if overlap or kind == "print-in-place" else half_plays(a, b, axes=where)
    # parts captured on an axis are judged by their play; a one-sided gap (no axis blocked both ways) by the gap
    tight_base, loose_base = (min(plays), max(plays)) if plays else (measured, measured)
    try:
        found = fits.row(kind, material)
    except KeyError as e:
        found, missing = None, e
    if error is None:
        error = fits.error_basis(found) if found is not None else None
        error = fits.printer_error() if error is None else error
    # 3 decimals: float32 meshes put noise below a micron on values that sit exactly on a limit
    r = dict(kind=kind, material=material, gap=round(measured, 3), play=[round(p, 3) for p in plays],
             tight=round(tight_base - error, 3), loose=round(loose_base + error, 3),
             limit_min=None, limit_max=None, status="FAIL")
    if found is None:
        return dict(r, source=missing.args[0])
    row = found
    low = row.tight_min if row.tight_min is not None else fits.TIGHT_MIN.get(kind)
    if low is None:
        return dict(r, source=f"{kind!r} is not a mate kind")
    high = row.loose_limit
    ok = r["tight"] >= low and r["loose"] <= high
    r = dict(r, limit_min=low, limit_max=high, status="PASS" if ok else "FAIL", source=row.source)
    if plays and r["loose"] > high:      # the axis with the most play, the first on a tie
        r["loose_axis"] = reasons.axis_name(where[plays.index(max(plays))])
        if len(plays) >= 2 and max(plays) - min(plays) > OUT_OF_ROUND_MM:     # say which way the opening is wide
            r["uneven_play"] = {"axis": r["loose_axis"], "play": round(max(plays), 3),
                                 "other_axis": reasons.axis_name(where[plays.index(min(plays))]),
                                 "other": round(min(plays), 3)}
    return r
