"""CAD operations for preparing styled skins and trim in the original part frame."""

from math import isfinite
from numbers import Real

from build123d import Keep, Plane, Solid
from manifold3d import Error

from print_engineer import design


def _positive_mm(value, name):
    if isinstance(value, bool) or not isinstance(value, Real) or not isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a positive finite dimension")
    return float(value)


def _require_single_solid(shape):
    if shape.wrapped is None or not shape.is_valid or len(shape.solids()) != 1 or shape.volume <= 0:
        raise ValueError("Expected one valid skin solid")


def round_edges(skin, edges, radius_mm):
    """Fillet explicit build123d skin edges in the original part frame.

    Select the outer edges in CAD, leaving the bed and fit faces alone.
    Tessellate the returned solid as the styled skin.
    """
    radius = _positive_mm(radius_mm, "radius_mm")
    try:
        _require_single_solid(skin)
        edges = list(edges)
        if not edges or any(edge not in skin.edges() for edge in edges):
            raise ValueError("Select one or more edges from the supplied skin")
        rounded = skin.fillet(radius, edges)
        _require_single_solid(rounded)
        if skin.volume - rounded.volume <= 0.001:
            raise ValueError("Fillet must remove more than 0.001 mm³")
        return rounded
    except Exception as exc:
        raise ValueError(f"Cannot round skin edges: {exc}") from exc


def crown_top(skin, *, center_xy, half_spans_mm, rise_mm, seat_mm=0.1):
    """Add an elliptical crown along +Z to a flat build123d skin top.

    Dimensions and center use the skin's original coordinates. Tessellate
    the returned solid as the styled skin.
    """
    if not isinstance(center_xy, (tuple, list)) or len(center_xy) != 2 or any(
        isinstance(value, bool) or not isinstance(value, Real) or not isfinite(value)
        for value in center_xy
    ):
        raise ValueError("center_xy must contain two finite coordinates")
    if not isinstance(half_spans_mm, (tuple, list)) or len(half_spans_mm) != 2:
        raise ValueError("half_spans_mm must contain two positive finite dimensions")
    x, y = center_xy
    span_x, span_y = (_positive_mm(value, "half_spans_mm") for value in half_spans_mm)
    rise = _positive_mm(rise_mm, "rise_mm")
    seat = _positive_mm(seat_mm, "seat_mm")
    if not 0.02 < seat < rise:
        raise ValueError("seat_mm must exceed 0.02 mm and be less than rise_mm")

    try:
        _require_single_solid(skin)
        top = skin.bounding_box().max.Z
        ellipsoid = Solid.make_sphere(1).scale((span_x, span_y, rise), about=(0, 0, 0))
        ellipsoid = ellipsoid.translate((x, y, top))
        cap = ellipsoid.split(Plane(origin=(0, 0, top - seat)), keep=Keep.TOP)
        _require_single_solid(cap)

        below = cap.split(Plane(origin=(0, 0, top)), keep=Keep.BOTTOM)      # widest at the top plane
        inside = below & skin
        if not inside or below.volume - inside.volume > 0.001:
            raise ValueError("Crown footprint extends beyond the skin at the seat")

        crowned = skin.fuse(cap)
        _require_single_solid(crowned)
        if abs(crowned.bounding_box().max.Z - top - rise) > 0.05:
            raise ValueError("Crown height differs from rise_mm by more than 0.05 mm")
        return crowned
    except Exception as exc:
        raise ValueError(f"Cannot crown skin top: {exc}") from exc


def _require_single_manifold(solid):
    if (solid.status() != Error.NoError or solid.is_empty() or solid.volume() <= 0
            or sum(component.volume() > 0 for component in solid.decompose()) != 1):
        raise ValueError("Expected one valid connected manifold solid")


def split_trim(body, trim, *, material="PLA", down="-z"):
    """Cut a slide pocket for positioned manifold3d trim and return both parts.

    Model any key in the trim before cutting. Outputs share the input frame.
    The pocket provides clearance. Verify retention through assembly checks.
    """
    try:
        _require_single_manifold(body)
        _require_single_manifold(trim)
        if (body ^ trim).volume() <= 0.001:
            raise ValueError("Trim must overlap the body by more than 0.001 mm³")
        cut_body = design.pocket(body, trim, kind="slide", material=material, down=down)
        _require_single_manifold(cut_body)
        overlap = cut_body ^ trim
        if overlap.status() != Error.NoError or overlap.volume() >= 0.001:
            raise ValueError("Seated trim overlap must be less than 0.001 mm³")
        return cut_body, trim
    except Exception as exc:
        raise ValueError(f"Cannot split trim: {exc}") from exc
