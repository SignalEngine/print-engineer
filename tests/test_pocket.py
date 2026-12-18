"""Build 6B: design.pocket / pocket_cutter."""
import manifold3d as mf
import pytest

from print_engineer import fits
from print_engineer.design import pocket, pocket_cutter

CUBE = mf.Manifold.cube((10, 10, 10))


@pytest.mark.parametrize("down, box", [
    ("-z", (-0.3, -0.3, -0.3, 10.3, 10.3, 15.3)),
    ("+z", (-0.3, -0.3, -5.3, 10.3, 10.3, 10.3)),
    ("-x", (-0.3, -0.3, -0.3, 15.3, 10.3, 10.3)),
    ("+x", (-5.3, -0.3, -0.3, 10.3, 10.3, 10.3)),
    ("-y", (-0.3, -0.3, -0.3, 10.3, 15.3, 10.3)),
    ("+y", (-0.3, -5.3, -0.3, 10.3, 10.3, 10.3)),
])
def test_cutter_grows_by_the_gap_and_sweeps_out_against_down(down, box):
    assert pocket_cutter(CUBE, 0.3, down, 5).bounding_box() == pytest.approx(box)


def test_cutter_of_a_non_convex_solid_is_exact():
    ell = mf.Manifold.cube((10, 10, 2)) + mf.Manifold.cube((2, 10, 10))       # an L in x-z, open toward +x+z
    got = pocket_cutter(ell, 0.5, "-y", 4)                                   # y -0.5..14.5
    want = mf.Manifold.cube((11, 15, 3)).translate((-0.5, -0.5, -0.5)) + mf.Manifold.cube((3, 15, 11)).translate((-0.5, -0.5, -0.5))
    assert got.volume() == pytest.approx(want.volume(), rel=1e-6)          # a hull would fill the corner


def test_length_0_is_no_sweep_but_keeps_the_gap():
    # the opening side keeps its gap too: the box spans [-gap, length + gap] toward the opening
    assert pocket_cutter(CUBE, 0.3, "-z", 0).bounding_box() == pytest.approx((-0.3, -0.3, -0.3, 10.3, 10.3, 10.3))


def test_bad_down_is_a_value_error():
    with pytest.raises(ValueError, match="down must be one of"):
        pocket_cutter(CUBE, 0.3, "z", 5)
    with pytest.raises(ValueError, match="down must be one of"):
        pocket(mf.Manifold.cube((20, 20, 20)), CUBE, down="up")


def test_pocket_uses_the_table_gap_and_exits_the_body():
    body = mf.Manifold.cube((20, 20, 20)).translate((-5, -5, -15))          # top face at z=5, the cube pokes 5 out
    gap = fits.gap("slide", "PLA")[0]
    got = pocket(body, CUBE, down="-z")
    hole = (10 + 2 * gap) ** 2 * (5 + gap)                                    # z -gap..5 inside the body
    assert body.volume() - got.volume() == pytest.approx(hole, rel=1e-6)
    tight = pocket(body, CUBE, kind="glue", down="-z")
    assert tight.volume() > got.volume()                                       # a smaller gap cuts less


def test_keep_outs_are_cut_as_given():
    body = mf.Manifold.cube((20, 20, 20)).translate((-5, -5, -15))
    keep = mf.Manifold.cube((2, 2, 2)).translate((-4, -4, -14))               # inside the body, away from the pocket
    assert pocket(body, CUBE, keep=[keep]).volume() == pytest.approx(pocket(body, CUBE).volume() - 8, rel=1e-6)


def test_a_solid_that_misses_the_body_raises_from_cut():
    far = CUBE.translate((100, 0, 0))
    with pytest.raises(ValueError, match="cut 1 removed nothing"):
        pocket(mf.Manifold.cube((20, 20, 20)), far)


def test_a_wide_foot_below_the_opening_is_cut_through():
    """Review P2: the sweep clears the whole insert, so a foot wider than the shaft can pass down through the holder."""
    holder = mf.Manifold.cube((30, 30, 10)).translate((-15, -15, 0))               # z 0..10
    shaft = mf.Manifold.cube((4, 4, 30)).translate((-2, -2, -25))                  # z -25..5
    foot = mf.Manifold.cube((10, 10, 5)).translate((-5, -5, -25))                  # z -25..-20, wider than the shaft
    got = pocket(holder, shaft + foot, down="-z")
    column = mf.Manifold.cube((10, 10, 10)).translate((-5, -5, 0))                 # the foot's path through the holder
    assert (got ^ column).volume() == pytest.approx(0, abs=1e-6)
