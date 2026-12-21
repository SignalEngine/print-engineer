import math

import build123d as bd
import manifold3d as mf
import pytest

from print_engineer import fits, style, style_moves


def test_round_edges_removes_material_and_preserves_the_bed():
    skin = bd.Solid.make_box(20, 16, 5)
    top_edges = [edge for edge in skin.edges() if edge.bounding_box().min.Z == 5]
    rounded = style_moves.round_edges(skin, top_edges, 1)
    assert rounded.is_valid and len(rounded.solids()) == 1
    assert rounded.volume < skin.volume - 0.001
    assert rounded.bounding_box().min.Z == pytest.approx(0)
    bed = bd.Solid.make_box(20, 16, 0.1)
    assert (rounded & bed).volume == pytest.approx(bed.volume)


@pytest.mark.parametrize("radius", [0, math.nan, math.inf, 100])
def test_round_edges_rejects_bad_radii(radius):
    skin = bd.Solid.make_box(20, 16, 5)
    with pytest.raises(ValueError):
        style_moves.round_edges(skin, [skin.edges()[0]], radius)


def test_round_edges_requires_an_edge_from_the_skin():
    skin = bd.Solid.make_box(20, 16, 5)
    other = bd.Solid.make_box(20, 16, 5)
    for edges in ([], [other.edges()[0]]):
        with pytest.raises(ValueError):
            style_moves.round_edges(skin, edges, 1)


def test_crown_top_adds_an_elliptical_cap_in_the_skin_frame():
    skin = bd.Solid.make_box(20, 16, 5).translate((10, 20, -8))
    crowned = style_moves.crown_top(skin, center_xy=(20, 28), half_spans_mm=(6, 4), rise_mm=2)
    assert crowned.is_valid and len(crowned.solids()) == 1
    assert crowned.bounding_box().max.Z == pytest.approx(-1, abs=0.05)
    assert crowned.bounding_box().min.Z == pytest.approx(-8)
    expected_cap = 2 * math.pi * 6 * 4 * 2 / 3
    assert crowned.volume - skin.volume == pytest.approx(expected_cap, rel=0.01)


@pytest.mark.parametrize("overrides", [
    {"center_xy": (2, 8)},
    {"center_xy": (10, math.nan)},
    {"half_spans_mm": (6,)},
    {"half_spans_mm": (6, 0)},
    {"rise_mm": math.inf},
    {"seat_mm": 0.02},
    {"seat_mm": 2},
    {"half_spans_mm": (11, 4), "seat_mm": 1.9},       # wider than the skin at the top plane only
    {"half_spans_mm": (10.3, 4), "seat_mm": 1.0},
    {"rise_mm": 8, "seat_mm": 5.5},                    # reaches through the bottom
])
def test_crown_top_rejects_overhang_and_invalid_dimensions(overrides):
    skin = bd.Solid.make_box(20, 16, 5)
    args = {"center_xy": (10, 8), "half_spans_mm": (6, 4), "rise_mm": 2}
    with pytest.raises(ValueError):
        style_moves.crown_top(skin, **(args | overrides))


def test_split_trim_preserves_frame_and_cuts_the_slide_clearance():
    body = mf.Manifold.cube((20, 16, 5))
    trim = mf.Manifold.cube((4, 6, 3)).translate((6, 4, 4))
    cut_body, seated = style_moves.split_trim(body, trim)
    gap = fits.gap("slide", "PLA")[0]
    expected_cut = (4 + 2 * gap) * (6 + 2 * gap) * (1 + gap)
    assert body.volume() - cut_body.volume() == pytest.approx(expected_cut)
    assert len(cut_body.decompose()) == 1
    assert (cut_body ^ seated).volume() < 0.001
    assert seated is trim
    assert seated.bounding_box() == (6, 4, 4, 10, 10, 7)


@pytest.mark.parametrize("trim_size, offset", [
    ((4, 6, 3), (30, 0, 0)),
    ((2, 20, 5), (9, -2, 0)),
    ((30, 30, 10), (-5, -5, -1)),
])
def test_split_trim_rejects_missed_disconnected_and_empty_cuts(trim_size, offset):
    body = mf.Manifold.cube((20, 16, 5))
    trim = mf.Manifold.cube(trim_size).translate(offset)
    with pytest.raises(ValueError):
        style_moves.split_trim(body, trim)


def test_a_crowned_skin_exported_the_normal_way_is_watertight_for_style(tmp_path):
    skin = bd.Solid.make_box(20, 16, 5)
    crowned = style_moves.crown_top(skin, center_xy=(10, 8), half_spans_mm=(6, 4), rise_mm=2)
    bd.export_stl(crowned, str(tmp_path / "s.stl"))
    mesh = style._mesh(tmp_path / "s.stl", "s.stl")
    assert style._man(mesh).volume() == pytest.approx(crowned.volume, rel=0.01)


def test_every_check_reads_a_rounded_part_as_exported(tmp_path):
    from build123d import Box, export_stl

    from print_engineer import printable, slop, style, style_moves

    box = Box(20, 20, 10)
    rounded = style_moves.round_edges(box, box.edges(), radius_mm=1)
    crowned = style_moves.crown_top(box, center_xy=(0, 0), half_spans_mm=(8, 8), rise_mm=2)
    for name, shape in (("round.stl", rounded), ("crown.stl", crowned)):
        path = str(tmp_path / name)
        export_stl(shape, path)
        assert slop.load(path).volume() == pytest.approx(shape.volume, rel=0.01)
        assert style._mesh(path, name).is_watertight
        assert printable.check_wall(path)["why"] != "not watertight"
