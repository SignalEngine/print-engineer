"""Cover designer build 1: `look --target`. A synthetic calibration fixture (nothing from a real product): the right
variant must beat three wrong ones, for an aligned target and for a rotated, scaled, moved, remeshed one."""
import json
import os
import shutil

import numpy as np
import pytest
import trimesh
from build123d import Align, Box, Cylinder, Pos, Rot, fillet
from PIL import Image

from print_engineer import check, look, owned, target
from print_engineer.cli import main

needs_renderer = pytest.mark.skipif(not (shutil.which("f3d") and shutil.which("ffmpeg")), reason="f3d or ffmpeg not installed")
PALETTE = {"white": [240, 240, 240], "teal": [26, 158, 158], "black": [32, 32, 32]}
LABEL = {"body.stl": "white", "cheek_l.stl": "teal", "cheek_r.stl": "teal", "visor.stl": "black"}
MIN_Z = (Align.CENTER, Align.CENTER, Align.MIN)
WIN = 0.02
JITTER = 0.002 / 3      # std of the vertex jitter, as a share of the bbox diagonal


def _pieces(fillet_r):
    body = Box(60, 40, 50, align=MIN_Z)
    top = body.edges().filter_by(lambda e: not all(abs(v.Z) < 1e-6 for v in e.vertices()))   # every edge but the bed loop
    body = fillet(top, fillet_r)
    cheek = lambda x: Pos(x, -21, 30) * Rot(X=90) * Cylinder(6, 2)       # flat face on y = -20, outside the body
    visor = Pos(0, -21, 40) * Box(34, 2, 8)                                # back face on y = -20
    return {"body.stl": body, "cheek_l.stl": cheek(-15), "cheek_r.stl": cheek(15), "visor.stl": visor}


def _stl(solid, path):
    """OCCT leaves zero-area triangles at filleted corner patches; drop them so the mesh is watertight."""
    v, f = solid.tessellate(0.01, 0.1)
    m = trimesh.Trimesh([tuple(x) for x in v], f, process=True)
    m.update_faces(m.nondegenerate_faces())
    m.remove_unreferenced_vertices()
    m.export(path)


def _folder(path, pieces):
    path.mkdir(parents=True)
    for name, solid in pieces.items():
        _stl(solid, str(path / name))
    names = list(pieces)
    steps = [{"add": ["body.stl"], "down": "-z"}, {"add": [n for n in names if n != "body.stl"]}]
    (path / "assembly.json").write_text(json.dumps({"steps": steps, "fixed": ["body.stl"]}))
    (path / "mates.json").write_text(json.dumps(
        [{"a": n, "b": "body.stl", "kind": "glue", "material": "PLA"} for n in names if n != "body.stl"]))
    (path / "print-engineer.json").write_text(json.dumps({"join": "glue", "around": []}))
    (path / "print.json").write_text(json.dumps({"parts": {n: {"up": [0, 0, 1]} for n in names}}))
    return path


def _target_dir(path, glb, parts, rotate):
    path.mkdir(parents=True)
    shutil.copy(glb, path / "target.glb")
    (path / "target.json").write_text(json.dumps(
        {"mesh": "target.glb", "rotate_deg": rotate, "palette": PALETTE, "parts": parts}))
    return path


def _target_glb(folder, path, remesh):
    """The right variant's meshes joined, each face coloured from its label; optionally Y-up, tiny, moved and jittered."""
    verts, faces, cols, at = [], [], [], 0
    for name, label in LABEL.items():
        m = trimesh.load(str(folder / name), force="mesh")
        verts.append(m.vertices)
        faces.append(m.faces + at)
        cols.append(np.tile(PALETTE[label] + [255], (len(m.faces), 1)))
        at += len(m.vertices)
    v, f, c = np.vstack(verts), np.vstack(faces), np.vstack(cols)
    if remesh:
        v, f, which = trimesh.remesh.subdivide(v, f, return_index=True)
        owner = np.empty(len(f), int)
        for old, new in which.items():
            owner[new] = old
        c = c[owner]
        v = v @ trimesh.transformations.rotation_matrix(np.radians(90), (1, 0, 0))[:3, :3].T
        v = v * 0.037 + (5, -3, 2)
        _, first, back = np.unique(np.round(v, 6), axis=0, return_index=True, return_inverse=True)
        diag = np.linalg.norm(v.max(0) - v.min(0))
        jitter = np.random.default_rng(0).normal(0, JITTER * diag, (len(first), 3))      # coincident corners move together
        v = v + jitter[back.reshape(-1)]
    out = trimesh.Trimesh(v, f, process=False)
    out = trimesh.Trimesh(out.vertices[out.faces.reshape(-1)], np.arange(len(f) * 3).reshape(-1, 3), process=False)
    out.visual = trimesh.visual.ColorVisuals(out, vertex_colors=np.repeat(c, 3, axis=0))
    out.export(str(path))
    return path


@pytest.fixture(scope="session")
def lab(tmp_path_factory):
    root = tmp_path_factory.mktemp("cover")
    variants = {"right": _pieces(8)}
    boxy = _pieces(0.5)
    variants["boxy"] = boxy
    variants["no_cheeks"] = {k: v for k, v in variants["right"].items() if not k.startswith("cheek")}
    variants["wrong_colour"] = variants["right"]
    folders = {n: _folder(root / n, p) for n, p in variants.items()}
    for n, f in folders.items():
        assert check.input_error(str(f)) is None, n
    glbs = {"A": _target_glb(folders["right"], root / "A.glb", False), "B": _target_glb(folders["right"], root / "B.glb", True)}
    rot = {"A": [0, 0, 0], "B": [-90, 0, 0]}
    parts = {n: dict(LABEL) for n in folders}
    parts["wrong_colour"].update({"cheek_l.stl": "white", "cheek_r.stl": "white"})
    parts["no_cheeks"] = {k: v for k, v in LABEL.items() if not k.startswith("cheek")}
    targets = {(t, n): _target_dir(root / f"t{t}-{n}", glbs[t], parts[n], rot[t]) for t in glbs for n in folders}
    return {"folders": folders, "targets": targets, "root": root}


def total(lab, t, n, capsys=None, folder_suffix=""):
    folder = lab["folders"][n]
    state = target.prepare(str(folder), str(lab["targets"][(t, n)]))
    lines, data = target.score(str(folder), *state)
    return data["total"], lines, data


@pytest.fixture(scope="session")
def totals(lab):
    return {(t, n): total(lab, t, n)[0] for t in "AB" for n in lab["folders"]}


@pytest.mark.parametrize("t", "AB")
def test_right_variant_beats_every_wrong_one(totals, t):
    right = totals[(t, "right")]
    print({n: totals[(t, n)] for n in ("right", "boxy", "no_cheeks", "wrong_colour")})
    for wrong in ("boxy", "no_cheeks", "wrong_colour"):
        assert right >= totals[(t, wrong)] + WIN, (t, wrong, totals)


def test_registration_puts_target_b_on_the_parts_bbox(lab):
    folder = lab["folders"]["right"]
    state = target.prepare(str(folder), str(lab["targets"][("B", "right")]))
    mesh, info = target.register(state[0], state[2])
    assert np.allclose(mesh.extents, state[2].extents, rtol=0.01)
    assert np.allclose(mesh.bounds, state[2].bounds, atol=0.01 * state[2].extents.max()), (mesh.bounds, state[2].bounds)


def test_without_registration_target_b_goes_red(lab, monkeypatch, totals):
    monkeypatch.setattr(target, "register", lambda mesh, parts: (mesh, {"scale": 1.0, "target_mm": list(mesh.extents),
                                                                         "parts_mm": list(parts.extents)}))
    got = {n: total(lab, "B", n)[0] for n in ("right", "boxy", "no_cheeks", "wrong_colour")}
    assert any(got["right"] < got[w] + WIN for w in ("boxy", "no_cheeks", "wrong_colour")), got
    assert got["right"] < totals[("B", "right")] - 0.1, got


def test_without_the_colour_term_wrong_colour_no_longer_loses(lab, monkeypatch, totals):
    monkeypatch.setattr(target, "W_COLOUR", 0.0)
    right, wrong = total(lab, "A", "right")[0], total(lab, "A", "wrong_colour")[0]
    assert right < wrong + WIN, (right, wrong)
    assert totals[("A", "right")] >= totals[("A", "wrong_colour")] + WIN


@needs_renderer
def test_output_shape(lab, capsys):
    folder = lab["folders"]["right"]
    assert main(["look", str(folder), "--target", str(lab["targets"][("B", "right")])]) == 0
    out = capsys.readouterr().out.splitlines()
    scored = [x for x in out if x.startswith("LOOK TARGET") and "registered" not in x]
    assert len(scored) == 7 and scored[-1].startswith("LOOK TARGET total: ")
    assert [x.split(":")[0] for x in scored[:6]] == [f"LOOK TARGET {v}" for v in ("front", "back", "left", "right", "top", "iso")]
    assert any("registered: scale" in x for x in out) and (folder / "look.png").exists()
    pngs = sorted(p.name for p in (folder / "look-target").glob("*.png"))
    assert pngs == sorted(f"{v}.png" for v in ("front", "back", "left", "right", "top", "iso"))
    data = json.loads((folder / "look-target" / "scores.json").read_text())
    assert set(data["views"]["front"]) == {"silhouette", "colour", "edge_mm", "score"} and "scale" in data["registration"]
    from PIL import Image
    assert max(Image.open(folder / "look-target" / "front.png").size) == 512


def _bad(lab, tmp_path, capsys, mutate, message):
    folder = lab["folders"]["right"]
    t = shutil.copytree(lab["targets"][("A", "right")], tmp_path / f"t{len(list(tmp_path.iterdir()))}")
    spec = json.loads((t / "target.json").read_text())
    mutate(t, spec)
    shutil.rmtree(folder / "look-target", ignore_errors=True)
    (folder / "look-target").mkdir()
    (folder / "look-target" / "scores.json").write_text("{}")          # a stale earlier run must not survive a failed one
    from print_engineer import owned
    owned.write(str(folder / "look-target"), "look")
    assert main(["look", str(folder), "--target", str(t)]) == 2
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and err[0].startswith("look target: ") and message in err[0], err
    assert not (folder / "look-target").exists()


@needs_renderer
def test_missing_mesh(lab, tmp_path, capsys):
    _bad(lab, tmp_path, capsys, lambda t, s: os.remove(t / "target.glb"), "target.glb: missing")


@needs_renderer
def test_unknown_palette_name(lab, tmp_path, capsys):
    _bad(lab, tmp_path, capsys, lambda t, s: (s["parts"].update({"body.stl": "pink"}), (t / "target.json").write_text(json.dumps(s))), "pink")


@needs_renderer
def test_printed_part_missing_from_parts(lab, tmp_path, capsys):
    _bad(lab, tmp_path, capsys, lambda t, s: (s["parts"].pop("visor.stl"), (t / "target.json").write_text(json.dumps(s))), "visor.stl")


@needs_renderer
def test_non_finite_rotate(lab, tmp_path, capsys):
    _bad(lab, tmp_path, capsys, lambda t, s: (s.update({"rotate_deg": [float("nan"), 0, 0]}),
                                              (t / "target.json").write_text(json.dumps(s))), "rotate_deg")


@needs_renderer
def test_bad_json_and_missing_folder(lab, tmp_path, capsys):
    _bad(lab, tmp_path, capsys, lambda t, s: (t / "target.json").write_text("{nope"), "not valid JSON")
    _bad(lab, tmp_path, capsys, lambda t, s: (t / "target.json").write_text("[]"), "must be an object")
    _bad(lab, tmp_path, capsys, lambda t, s: (t / "target.json").write_text('{"mesh": 3}'), '"mesh"')
    assert main(["look", str(lab["folders"]["right"]), "--target", str(tmp_path / "nowhere")]) == 2
    assert "not a folder" in capsys.readouterr().err


@pytest.fixture
def projection_case(tmp_path):
    folder = _folder(tmp_path / "assembly", {
        "body.stl": Pos(-5, 0, 0) * Box(10, 10, 20, align=MIN_Z),
        "trim.stl": Pos(5, 0, 0) * Box(10, 10, 20, align=MIN_Z),
    })
    source = tmp_path / "target"
    source.mkdir()
    trimesh.creation.box((20, 10, 20)).export(source / "target.glb")
    spec = {"mesh": "target.glb", "palette": {n: PALETTE[n] for n in ("teal", "black")},
            "parts": {"body.stl": "teal", "trim.stl": "black"}, "projections": {"front": "front.png"}}
    rgba = np.zeros((12, 12, 4), dtype=np.uint8)
    rgba[2:10, 2:6] = PALETTE["teal"] + [255]
    rgba[2:10, 6:10] = PALETTE["black"] + [255]
    Image.fromarray(rgba).save(source / "front.png")
    (source / "target.json").write_text(json.dumps(spec))
    return folder, source, spec


@needs_renderer
def test_projection_scores_registered_colours_and_masks_alpha(projection_case, capsys):
    folder, source, spec = projection_case
    report = folder / "look-target"
    args = ["look", str(folder), "--target", str(source)]
    with Image.open(source / "front.png") as image:
        rgba = np.array(image)
    rgba[2:10, 5:7, 3] = 127
    rgba[2:10, 2, 3] = 128
    Image.fromarray(rgba).save(source / "front.png")
    assert main(args) == 0
    assert "LOOK TARGET back: silhouette 1.0000 colour n/a" in capsys.readouterr().out
    right = json.loads((report / "scores.json").read_text())

    rgba[2:10, 5:7, :3] = [255, 0, 0]
    Image.fromarray(rgba).save(source / "front.png")
    assert main(args) == 0
    assert json.loads((report / "scores.json").read_text()) == right

    spec["parts"] = {"body.stl": "black", "trim.stl": "teal"}
    (source / "target.json").write_text(json.dumps(spec))
    assert main(args) == 0
    swapped = json.loads((report / "scores.json").read_text())
    front, wrong = right["views"]["front"], swapped["views"]["front"]
    assert front["colour"] == 1 and wrong["colour"] == 0
    assert front["score"] > wrong["score"] and right["total"] > swapped["total"]
    assert front["silhouette"] == wrong["silhouette"] == 1 and front["edge_mm"] == wrong["edge_mm"]
    assert front["colour_source"] == "projection" and front["colour_coverage"] == 0.75
    assert front["colour_pixels"]["black"] == front["colour_pixels"]["teal"] > 0
    back = swapped["views"]["back"]
    assert back["colour"] is None and back["colour_source"] == "unmeasured"
    assert back["colour_coverage"] == 0 and back["colour_pixels"] == {"black": 0, "teal": 0}
    assert back["score"] == round(
        (target.W_SIL * back["silhouette"] + target.W_EDGE * max(0, 1 - back["edge_mm"] / target.EDGE_MM_FULL))
        / (target.W_SIL + target.W_EDGE), 4)
    with Image.open(report / "front.png") as image:
        mismatch = (np.asarray(image) == target.OVERLAY["differ"]).all(axis=2)
    assert mismatch.any() and not mismatch[:, mismatch.shape[1] // 2].any()
    with Image.open(report / "back.png") as image:
        assert not (np.asarray(image) == target.OVERLAY["differ"]).all(axis=2).any()

    del spec["projections"]
    (source / "target.json").write_text(json.dumps(spec))
    assert main(args) == 0
    legacy = json.loads((report / "scores.json").read_text())
    assert set(legacy["views"]["front"]) == {"silhouette", "colour", "edge_mm", "score"}
    assert front["edge_mm"] == 0 < legacy["views"]["front"]["edge_mm"]      # without an image the target mesh's own labels count


@needs_renderer
def test_projection_edges_use_the_projected_colours(projection_case):
    folder, source, _ = projection_case
    assert main(["look", str(folder), "--target", str(source)]) == 0
    views = json.loads((folder / "look-target" / "scores.json").read_text())["views"]
    assert views["front"]["edge_mm"] == 0 and views["front"]["score"] == 1     # the concept has the same colour boundary
    assert views["back"]["edge_mm"] == 0                                       # no concept image: label changes are not judged


@needs_renderer
@pytest.mark.parametrize(("mapping", "message"), [
    ({}, "non-empty object"),
    (None, "non-empty object"),
    ({"invalid": "front.png"}, "unknown view"),
    ({"front": "transparent.png"}, "has no pixels with alpha at least 128"),
    ({"front": "rgb.png"}, "must be an RGBA PNG"),
    ({"front": "wide.png"}, "exceeds 4096 pixels"),
    ({"front": "../outside.png"}, "must stay inside"),
    ({"front": "external-link.png"}, "must stay inside"),
])
def test_projection_validation_removes_old_report(projection_case, capsys, mapping, message):
    folder, source, spec = projection_case
    report = folder / "look-target"
    report.mkdir()
    scores = report / "scores.json"
    scores.write_text("{}")
    owned.write(str(report), "look")
    shutil.copy(source / "front.png", source.parent / "outside.png")
    (source / "external-link.png").symlink_to(source.parent / "outside.png")
    Image.new("RGBA", (4, 4), (255, 0, 0, 127)).save(source / "transparent.png")
    Image.new("RGB", (4, 4)).save(source / "rgb.png")
    Image.new("RGBA", (4097, 1)).save(source / "wide.png")
    spec["projections"] = mapping
    (source / "target.json").write_text(json.dumps(spec))
    assert main(["look", str(folder), "--target", str(source)]) == 2
    assert message in capsys.readouterr().err
    assert not report.exists()
    assert not (folder / "look.png").exists()


@needs_renderer
def test_projection_render_and_scoring_failures_remove_old_report(projection_case, monkeypatch, capsys):
    folder, source, _ = projection_case
    report = folder / "look-target"
    args = ["look", str(folder), "--target", str(source)]
    assert main(args) == 0
    assert report.is_dir()

    def fail_render(folder):
        raise RuntimeError("render failed")

    with monkeypatch.context() as patch:
        patch.setattr(look, "run", fail_render)
        assert main(args) == 2
    assert "render failed" in capsys.readouterr().err
    assert not report.exists()
    assert main(args) == 0

    raster = target.raster

    def raster_without_hits(*args):
        view = raster(*args)
        view["hit"].fill(False)
        return view

    monkeypatch.setattr(target, "raster", raster_without_hits)
    assert main(args) == 2
    assert "the target has no visible pixels" in capsys.readouterr().err
    assert not report.exists()
    assert not list(folder.glob(".look-target-*"))


def test_axis_views_are_right_handed():
    v = target.views()
    assert len(v) == 6
    for d, r, u in v.values():
        assert np.allclose(np.cross(d, u), r) and abs(d @ u) < 1e-9


def _inner_edges(mesh):
    """Edge pixels at least 10 px inside the silhouette, iso view (a sphere's limb depth jumps within 3 px of it)."""
    from scipy import ndimage
    w = target.windows(mesh.bounds, mesh.bounds)["iso"]
    R = target.raster(mesh, np.zeros(len(mesh.faces), int), w, *target.views()["iso"])
    return int((target.edges(R) & ndimage.binary_erosion(R["hit"], iterations=10)).sum())


def test_crease_edges_box_yes_sphere_no():
    assert _inner_edges(trimesh.creation.box((40, 40, 40))) > 50                  # the 3 visible faces meet at creases
    assert _inner_edges(trimesh.creation.icosphere(5, 20)) < 10                 # facets bend far less than 30 deg


def _labels_of(tmp_path, mesh, name):
    mesh.export(tmp_path / name)
    (tmp_path / "target.json").write_text(json.dumps({"mesh": name, "palette": PALETTE, "parts": {}}))
    return target.load_target(str(tmp_path), target._spec(str(tmp_path)))[1]


def test_target_material_colour_without_texture(tmp_path):
    m = trimesh.creation.box((10, 10, 10))
    m.visual = trimesh.visual.TextureVisuals(material=trimesh.visual.material.PBRMaterial(baseColorFactor=[26, 158, 158, 255]))
    assert (_labels_of(tmp_path, m, "t.glb") == list(PALETTE).index("teal")).all()


def test_target_face_colours_are_not_blended(tmp_path):
    m = trimesh.creation.box((10, 10, 10))
    fc = np.tile([240, 240, 240, 255], (12, 1))
    fc[:2] = [32, 32, 32, 255]
    m.visual.face_colors = fc
    lab = _labels_of(tmp_path, m, "t.ply")
    assert (lab[:2] == list(PALETTE).index("black")).all() and (lab[2:] == list(PALETTE).index("white")).all()


# ---- build 2: view weights and xyz registration --------------------------------------------------------------------

def _with(lab, tmp_path, name, **extra):
    t = shutil.copytree(lab["targets"][("A", "boxy")], tmp_path / name)
    spec = json.loads((t / "target.json").read_text())
    spec.update(extra)
    (t / "target.json").write_text(json.dumps(spec))
    return t


def _score(lab, n, t):
    folder = lab["folders"][n]
    return target.score(str(folder), *target.prepare(str(folder), str(t)))


def test_view_weight_zero_leaves_the_mean_of_the_other_views(lab, tmp_path):
    lines, data = _score(lab, "boxy", _with(lab, tmp_path, "w", views={"left": 0, "right": 0}))
    others = [data["views"][v]["score"] for v in ("front", "back", "top", "iso")]
    assert abs(data["total"] - np.mean(others)) < 1e-3, (data["total"], others)
    plain = _score(lab, "boxy", lab["targets"][("A", "boxy")])[1]
    assert "weights" not in plain and data["weights"] == {"front": 1.0, "back": 1.0, "left": 0.0, "right": 0.0, "top": 1.0, "iso": 1.0}
    assert sum(x.startswith("LOOK TARGET ") and "registered" not in x and "total" not in x for x in lines) == 6


def test_view_weights_scale_the_total(lab, tmp_path):
    _, data = _score(lab, "boxy", _with(lab, tmp_path, "w", views={"iso": 3}))
    s = {v: data["views"][v]["score"] for v in data["views"]}
    assert abs(data["total"] - (sum(s.values()) + 2 * s["iso"]) / 8) < 1e-3


@needs_renderer
@pytest.mark.parametrize("extra,message", [
    ({"views": {"left": 0, "right": 0, "front": 0, "back": 0, "top": 0, "iso": 0}}, "weight 0"),
    ({"views": {"side": 1}}, '"side"'),
    ({"views": {"left": -1}}, "weight"),
    ({"views": {"left": True}}, "weight"),
    ({"views": {"left": float("inf")}}, "weight"),
    ({"views": [1]}, '"views"'),
    ({"register": "xy"}, '"register"'),
    ({"register": 3}, '"register"'),
])
def test_bad_views_and_register_are_refused(lab, tmp_path, capsys, extra, message):
    _bad(lab, tmp_path, capsys, lambda t, s: (s.update(extra), (t / "target.json").write_text(json.dumps(s))), message)


def _stretched(lab, tmp_path, register):
    glb = tmp_path / "x2.glb"
    m = trimesh.load(str(lab["targets"][("A", "right")] / "target.glb"), force="mesh")
    m.apply_scale([2, 1, 1])
    m.export(str(glb))
    t = tmp_path / f"s-{register}"
    t.mkdir(exist_ok=True)
    shutil.copy(glb, t / "target.glb")
    (t / "target.json").write_text(json.dumps({"mesh": "target.glb", "palette": PALETTE, "parts": dict(LABEL), "register": register}))
    return t


def test_xyz_registration_fits_a_target_stretched_in_x(lab, tmp_path):
    z_lines, z = _score(lab, "right", _stretched(lab, tmp_path, "z"))
    xyz_lines, xyz = _score(lab, "right", _stretched(lab, tmp_path, "xyz"))
    assert xyz["total"] > z["total"] + 0.05, (xyz["total"], z["total"])
    assert "register xyz, scale x 0.500 y 1.000 z 1.000" in xyz_lines[0] and "register xyz" not in z_lines[0]
    state = target.prepare(str(lab["folders"]["right"]), str(_stretched(lab, tmp_path, "xyz")))
    mesh, info = target.register(state[0], state[2], "xyz")
    assert np.allclose(mesh.extents, state[2].extents, rtol=0.01) and np.allclose(mesh.bounds, state[2].bounds, atol=0.6)
    assert np.allclose(info["scales"], [0.5, 1, 1], atol=0.01)


def test_xyz_refuses_a_flat_target(lab, tmp_path):
    flat = trimesh.creation.box((10, 10, 10))
    flat.apply_scale([1, 1, 1e-12])
    with pytest.raises(target.TargetError, match="no extent along z"):
        target.register(flat, trimesh.creation.box((5, 5, 5)), "xyz")


# ---- build 2 review fixes ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("w", [1e308, 1e-300])
def test_fix6_huge_and_tiny_equal_weights_give_the_equal_weight_total(lab, tmp_path, w):
    six = {v: w for v in ("front", "back", "left", "right", "top", "iso")}
    _, data = _score(lab, "boxy", _with(lab, tmp_path, "w", views=six))
    _, plain = _score(lab, "boxy", lab["targets"][("A", "boxy")])
    assert abs(data["total"] - plain["total"]) < 1e-9, (data["total"], plain["total"])
    assert data["weights"]["front"] == w


def test_fix7_xyz_registration_saves_its_scales(lab, tmp_path):
    _, xyz = _score(lab, "right", _stretched(lab, tmp_path, "xyz"))
    _, z = _score(lab, "right", _stretched(lab, tmp_path, "z"))
    assert xyz["registration"]["mode"] == "xyz" and np.allclose(xyz["registration"]["scales"], [0.5, 1, 1], atol=1e-3)
    assert "mode" not in z["registration"] and "scales" not in z["registration"]


def test_a_target_inside_look_target_is_refused_and_survives(lab, tmp_path, capsys):
    folder = lab["folders"]["right"]
    shutil.rmtree(folder / "look-target", ignore_errors=True)
    t = shutil.copytree(lab["targets"][("A", "right")], folder / "look-target" / "mine")
    assert main(["look", str(folder), "--target", str(t)]) == 2
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and "look-target" in err[0], err
    assert (t / "target.json").is_file()
    shutil.rmtree(folder / "look-target")


def test_r1_a_look_target_folder_with_a_stray_file_is_refused_and_untouched(lab, tmp_path, capsys):
    folder = lab["folders"]["right"]
    shutil.rmtree(folder / "look-target", ignore_errors=True)
    (folder / "look-target").mkdir()
    (folder / "look-target" / "input.glb").write_text("mine")
    assert main(["look", str(folder), "--target", str(lab["targets"][("A", "right")])]) == 2
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and "look-target/" in err[0], err
    assert (folder / "look-target" / "input.glb").read_text() == "mine"
    shutil.rmtree(folder / "look-target")


@needs_renderer
def test_r1_a_real_previous_look_target_is_replaced(lab, capsys):
    folder = lab["folders"]["right"]
    shutil.rmtree(folder / "look-target", ignore_errors=True)
    t = str(lab["targets"][("A", "right")])
    assert main(["look", str(folder), "--target", t]) == 0
    assert (folder / "look-target" / ".pe-owned.json").is_file()
    assert main(["look", str(folder), "--target", t]) == 0


@pytest.mark.parametrize("mesh", ["/etc/passwd", "../t.glb", "a/../../t.glb", "C:t.glb"])
def test_jury_mesh_outside_the_target_folder_is_refused(tmp_path, mesh):
    from print_engineer import target
    (tmp_path / "target.json").write_text(json.dumps({"mesh": mesh, "palette": {"a": [0, 0, 0]}, "parts": {}}))
    with pytest.raises(target.TargetError, match="inside the target folder"):
        target._spec(str(tmp_path))


@needs_renderer
def test_bad_fit_file_leaves_no_old_scores(projection_case, tmp_path, monkeypatch):
    folder, source, _ = projection_case
    args = ["look", str(folder), "--target", str(source)]
    assert main(args) == 0 and (folder / "look-target").is_dir()
    bad = tmp_path / "fits.json"
    bad.write_text("{nope")
    monkeypatch.setenv("PRINT_ENGINEER_FITS", str(bad))
    assert main(args) == 2 and not (folder / "look-target").exists()
