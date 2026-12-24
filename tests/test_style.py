"""Cover designer build 2: `style`. A synthetic part (box, bay open at the front, two bed sockets, a peg on top) and four
skins: the right one must pass all three checks, three wrong ones must each fail the check meant to catch them."""
import json
import os
import shutil

import numpy as np
import pytest
import trimesh
from build123d import Align, Box, Cylinder, Pos, Sphere, fillet

from print_engineer import check, slop, style
from print_engineer.cli import main
from test_target import _stl

MIN_Z = (Align.CENTER, Align.CENTER, Align.MIN)
KEEP = [[-10, 10, -10, 10, 49.5, 50.5]]          # the top face around the peg
TOO_ROUND_R = 12                                   # tuned: the bay wall is 5 mm, so r 12 pulls the skin in past it
OPS = [["cut", "style/bay.stl"], ["cut", "style/sock_l.stl"], ["cut", "style/sock_r.stl"], ["add", "style/peg.stl"]]


def _bodies():
    bay = Pos(0, -3, 25) * Box(50, 36, 30)                     # y -21 to 15: open at the front, 5 mm side and back walls
    sock = lambda x: Pos(x, 0, 2) * Cylinder(4, 6)             # z -1 to 5 (the part is trimmed at z 0)
    peg = Pos(0, 0, 52.5) * Cylinder(3, 7)                     # z 49 to 56: 6 mm above the top face, 1 mm into the box
    return {"bay": bay, "sock_l": sock(-15), "sock_r": sock(15), "peg": peg}


def _skins():
    box = Box(60, 40, 50, align=MIN_Z)
    top = lambda b, skip: b.edges().filter_by(lambda e: not all(abs(v.Z) < 1e-6 for v in e.vertices())).filter_by(
        lambda e: not skip(e))
    right = fillet(top(box, lambda e: False), 3)
    front_v = lambda e: all(abs(v.Y + 20) < 1e-6 for v in e.vertices()) and abs(e.vertices()[0].X) > 29
    too_round = fillet(box.edges().filter_by(lambda e: front_v(e) and not all(abs(v.Z) < 1e-6 for v in e.vertices())), TOO_ROUND_R)
    h, a = 1.5, 7.0                    # a smooth bump 1.5 mm tall, 7 mm radius, centred at y 12: it reaches the keep box, not the peg
    big_r = (a * a + h * h) / (2 * h)
    crown = Pos(0, 12, 50 + h - big_r) * Sphere(big_r) & Pos(0, 12, 55) * Box(16, 16, 10)
    return {"skin0": box, "right": right, "too_round": too_round, "crowned_seat": box + crown}


@pytest.fixture(scope="session")
def lab(tmp_path_factory):
    root = tmp_path_factory.mktemp("style")
    bodies, skins = _bodies(), _skins()
    part = Box(60, 40, 50, align=MIN_Z)
    for k in ("bay", "sock_l", "sock_r"):
        part = part - bodies[k]
    part = part + bodies["peg"]
    base = root / "base"
    (base / "style").mkdir(parents=True)
    _stl(part, str(base / "part.stl"))
    for k, b in bodies.items():
        _stl(b, str(base / "style" / f"{k}.stl"))
    for k, s in skins.items():
        _stl(s, str(base / "style" / f"{k}.stl"))
    for f in [base / "part.stl", *(base / "style").glob("*.stl")]:
        assert trimesh.load(str(f), force="mesh").is_watertight, f.name
    (base / "print.json").write_text(json.dumps({"parts": {"part.stl": {"up": [0, 0, 1]}}}))
    (base / "assembly.json").write_text(json.dumps({"steps": [{"add": ["part.stl"], "down": "-z"}], "fixed": ["part.stl"]}))
    (base / "mates.json").write_text("[]")
    (base / "print-engineer.json").write_text(json.dumps({"join": "glue", "around": []}))
    return base


def _project(lab, tmp_path, skin, ops=OPS, keep=KEEP, bed_z=0, name="p", **extra):
    f = tmp_path / name
    shutil.copytree(lab, f)
    ent = {"skin_before": "style/skin0.stl", "skin": f"style/{skin}.stl", "bed_z": bed_z, "ops": ops, "keep": keep, **extra}
    (f / "style.json").write_text(json.dumps({"parts": {"part.stl": ent}}))
    return f


def _run(f, capsys):
    code = main(["style", str(f)])
    cap = capsys.readouterr()
    return code, cap.out.splitlines(), cap.err


def _report(f):
    return json.loads((f / "styled" / "style-report.json").read_text())["parts"]["part.stl"]


def test_right_skin_passes_all_three_checks(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right")
    code, out, err = _run(f, capsys)
    r = _report(f)
    print(out, r)
    assert code == 0 and err == "" and out[-1] == "STYLE: PASS", (out, err)
    assert out[0].startswith("STYLE part.stl: recipe ok | fits max 0.0") and out[0].endswith("| PASS")
    assert "interfaces" not in r and "interfaces" not in out[0]
    assert r["recipe"]["pass"] and abs(r["recipe"]["vol_ratio"] - 1) < 0.001
    assert set(r["fits"]) == {f"{i}:{p}" for i, (_, p) in enumerate(OPS)}
    assert all(v["n"] > 100 and v["max"] <= style.TOL for v in r["fits"].values()), r["fits"]
    assert r["keep"][0]["n_orig"] > 100 and r["keep"][0]["max"] <= style.TOL and r["pass"]
    assert os.path.getsize(f / "styled" / "part.stl") != os.path.getsize(f / "part.stl")      # the skin changed the part


def test_styled_folder_holds_the_tree_without_generated_files(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right")
    (f / "style-report.json").write_text("{}")
    before = (f / "style.json").read_bytes()
    assert _run(f, capsys)[0] == 0
    names = sorted(p.name for p in (f / "styled").iterdir())
    assert names == [".pe-owned.json", "assembly.json", "mates.json", "part.stl", "print-engineer.json", "print.json", "style", "style-report.json"]
    assert (f / "style.json").read_bytes() == before
    assert (f / "styled" / "style-report.json").read_text() != "{}"


def test_too_round_skin_fails_the_bay_fit_but_not_the_recipe(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "too_round")
    code, out, _ = _run(f, capsys)
    r = _report(f)
    print(out, r)
    assert code == 1 and out[-1] == "STYLE: FAIL (1 parts)"
    assert r["recipe"]["pass"] and r["fits"]["0:style/bay.stl"]["max"] > style.TOL and not r["pass"]
    assert "fits FAIL max" in out[0] and "(0:style/bay.stl" in out[0]
    assert (f / "styled" / "part.stl").read_bytes() != (f / "part.stl").read_bytes()      # a failed fit is still written


def test_crowned_seat_fails_keep_but_not_fits(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "crowned_seat")
    code, out, _ = _run(f, capsys)
    r = _report(f)
    print(out, r)
    assert code == 1 and r["recipe"]["pass"] and all(v["max"] <= style.TOL for v in r["fits"].values())
    assert r["keep"][0]["max"] > style.TOL and "keep FAIL box 0 max" in out[0]


def test_removed_op_fails_the_recipe_and_the_part_is_copied_unchanged(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right", ops=OPS[1:])
    code, out, _ = _run(f, capsys)
    r = _report(f)
    print(out, r)
    assert code == 1 and not r["recipe"]["pass"] and r["fits"] is None and r["keep"] is None
    assert out[0].startswith("STYLE part.stl: recipe FAIL (vol ratio ") and out[0].endswith("| FAIL")
    assert (f / "styled" / "part.stl").read_bytes() == (f / "part.stl").read_bytes()


def test_path_escape_is_refused(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right")
    for bad in ("../x.stl", "/etc/passwd", "style/../../x.stl"):
        spec = json.loads((f / "style.json").read_text())
        spec["parts"]["part.stl"]["skin"] = bad
        (f / "style.json").write_text(json.dumps(spec))
        code, _, err = _run(f, capsys)
        assert code == 2 and "inside the folder" in err and len(err.splitlines()) == 1, (bad, err)
        assert not (f / "styled").exists()


def test_symlink_that_points_out_of_the_folder_is_refused(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right")
    outside = tmp_path / "outside.stl"
    shutil.copy(f / "style" / "right.stl", outside)
    os.symlink(outside, f / "style" / "link.stl")
    spec = json.loads((f / "style.json").read_text())
    spec["parts"]["part.stl"]["skin"] = "style/link.stl"
    (f / "style.json").write_text(json.dumps(spec))
    code, _, err = _run(f, capsys)
    assert code == 2 and "inside the folder" in err


def test_non_watertight_skin_is_refused(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right")
    m = trimesh.load(str(f / "style" / "right.stl"), force="mesh")
    trimesh.Trimesh(m.vertices, m.faces[1:], process=False).export(f / "style" / "right.stl")
    code, _, err = _run(f, capsys)
    assert code == 2 and err.strip() == "style: style/right.stl: is not watertight"
    assert not (f / "styled").exists()


def test_styled_symlink_is_refused_and_its_target_untouched(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right")
    target = tmp_path / "elsewhere"
    target.mkdir()
    (target / "keep.txt").write_text("keep")
    os.symlink(target, f / "styled")
    code, _, err = _run(f, capsys)
    assert code == 2 and "styled" in err and (target / "keep.txt").read_text() == "keep" and os.path.islink(f / "styled")
    assert list(target.iterdir()) == [target / "keep.txt"]


def test_styled_as_a_plain_file_and_a_linked_part_are_refused(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right")
    (f / "styled").write_text("x")
    assert _run(f, capsys)[0] == 2
    (f / "styled").unlink()
    os.symlink(f / "mates.json", f / "extra.json")
    code, _, err = _run(f, capsys)
    assert code == 2 and "extra.json" in err


@pytest.mark.parametrize("mutate,message", [
    (lambda s: s["parts"]["part.stl"].update(color="red"), '"color"'),
    (lambda s: s["parts"]["part.stl"].pop("skin_before"), '"skin_before"'),
    (lambda s: s["parts"]["part.stl"].update(ops="cut"), '"ops"'),
    (lambda s: s["parts"]["part.stl"].update(keep=[[0, 1, 0, 1, 5, 4]]), "keep box"),
    (lambda s: s["parts"]["part.stl"].update(bed_z=True), '"bed_z"'),
    (lambda s: s["parts"].update({"other.stl": {}}), "other.stl"),
    (lambda s: s.update(parts={}), "at least one part"),
])
def test_bad_style_json_gives_one_line_and_exit_2(lab, tmp_path, capsys, mutate, message):
    f = _project(lab, tmp_path, "right")
    spec = json.loads((f / "style.json").read_text())
    mutate(spec)
    (f / "style.json").write_text(json.dumps(spec))
    code, _, err = _run(f, capsys)
    assert code == 2 and message in err and len(err.splitlines()) == 1 and err.startswith("style: "), err
    assert not (f / "styled").exists()


def test_missing_and_broken_style_json(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right")
    (f / "style.json").write_text("{nope")
    assert "style.json: not valid JSON" in _run(f, capsys)[2]
    (f / "style.json").unlink()
    assert "style.json: missing" in _run(f, capsys)[2]


def test_a_part_not_in_print_json_or_a_missing_print_json_is_refused(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right")
    (f / "print.json").write_text(json.dumps({"parts": {}}))
    assert "part.stl is not in print.json" in _run(f, capsys)[2]
    (f / "print.json").unlink()
    assert "print.json: missing" in _run(f, capsys)[2]


def test_an_empty_op_list_fails_the_recipe_and_an_empty_keep_list_passes(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right", ops=[], keep=[])
    code, out, _ = _run(f, capsys)
    assert code == 1 and "recipe FAIL" in out[0]          # no ops: the box is not the part
    f2 = _project(lab, tmp_path, "right", keep=[], name="p2")
    assert _run(f2, capsys)[0] == 0 and _report(f2)["keep"] == []


def test_check_exit_code_is_the_same_on_the_styled_folder(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right")
    assert _run(f, capsys)[0] == 0
    assert check.input_error(str(f)) is None and check.input_error(str(f / "styled")) is None
    capsys.readouterr()
    a = main(["check", str(f)])
    b = main(["check", str(f / "styled")])
    assert a == b, (a, b)


def test_chunked_distance_equals_the_plain_path_where_both_are_under_the_cap():
    m = trimesh.creation.icosphere(6, 10.0)
    assert len(m.faces) > style.BIG
    rng = np.random.default_rng(3)
    pts = rng.normal(size=(1500, 3))
    pts = pts / np.linalg.norm(pts, axis=1)[:, None] * rng.uniform(8.5, 11.5, (1500, 1))
    chunked, plain = style._dist(pts, m), style._dist(pts, m, big=10 ** 9)
    ok = plain < style.CAP_MM
    assert ok.sum() > 1000 and np.abs(chunked[ok] - plain[ok]).max() < 1e-6
    far = np.array([[40.0, 0, 0], [0, 0, -50.0]])
    assert (style._dist(far, m) == style.CAP_MM).all()


# ---- build 2 review fixes ------------------------------------------------------------------------------------------

def _edit(f, fn):
    spec = json.loads((f / "style.json").read_text())
    fn(spec["parts"]["part.stl"], spec)
    (f / "style.json").write_text(json.dumps(spec))


def test_fix1_an_op_that_touches_nothing_is_not_measured_and_fails(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right")
    _stl(Pos(100, 100, 100) * Box(5, 5, 5), str(f / "style" / "far.stl"))        # a cutter in empty air: the recipe still passes
    _edit(f, lambda e, s: e["ops"].append(["cut", "style/far.stl"]))
    code, out, _ = _run(f, capsys)
    r = _report(f)
    print(out, r)
    assert code == 1 and r["recipe"]["pass"] and r["fits"]["4:style/far.stl"]["n"] == 0 and not r["pass"]
    assert "4:style/far.stl not measured" in out[0] and out[0].endswith("| FAIL")


def test_fix1_a_keep_box_in_empty_air_is_not_measured_and_fails(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right", keep=[[100, 101, 100, 101, 100, 101]])
    code, out, _ = _run(f, capsys)
    r = _report(f)
    assert code == 1 and r["keep"] == [{"n_orig": 0, "n_styled": 0, "max": 0.0}] and not r["pass"]
    assert "keep FAIL box 0 not measured" in out[0]


def test_fix1_keep_is_reported_per_box(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right", keep=[*KEEP, [100, 101, 100, 101, 100, 101]])
    code, out, _ = _run(f, capsys)
    k = _report(f)["keep"]
    assert code == 1 and len(k) == 2 and k[0]["n_orig"] > 100 and k[0]["n_styled"] > 100 and k[1]["n_orig"] == 0
    assert "keep FAIL box 1 not measured" in out[0]


def test_fix2_new_surface_inside_a_keep_box_fails(lab, tmp_path, capsys):
    plate = Pos(0, 0, 51.02) * Box(16, 16, 0.04)           # floats 1 mm above the top face; only the styled part has it
    _stl(Box(60, 40, 50, align=MIN_Z) + plate, str(lab / "style" / "floating.stl"))
    try:
        f = _project(lab, tmp_path, "floating", keep=[[-10, 10, -10, 10, 49.5, 51.5]])
        code, out, _ = _run(f, capsys)
        k = _report(f)["keep"][0]
        print(out, k)
        assert code == 1 and k["max"] > style.TOL and k["n_styled"] > 0 and "keep FAIL box 0 max" in out[0]
    finally:
        (lab / "style" / "floating.stl").unlink()


def test_fix3_a_failed_input_check_leaves_the_old_styled_folder(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right")
    (f / "styled").mkdir()
    (f / "styled" / "old.txt").write_text("old")
    _edit(f, lambda e, s: e.update(color="red"))
    assert _run(f, capsys)[0] == 2
    assert (f / "styled" / "old.txt").read_text() == "old" and not (f / ".styled-tmp").exists()


def test_fix4_a_part_key_with_a_drive_colon_is_refused(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right")
    shutil.copy(f / "part.stl", f / "C:foreign.stl")
    (f / "print.json").write_text(json.dumps({"parts": {"part.stl": {"up": [0, 0, 1]}, "C:foreign.stl": {"up": [0, 0, 1]}}}))
    _edit(f, lambda e, s: s["parts"].update({"C:foreign.stl": dict(e)}))
    code, _, err = _run(f, capsys)
    assert code == 2 and "C:foreign.stl" in err and len(err.splitlines()) == 1
    assert not (f / "styled").exists()


def test_fix5_subfolders_are_copied_and_generated_files_are_not(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right")
    (f / "sub").mkdir()
    shutil.copy(f / "mates.json", f / "sub" / "b.stl")
    (f / "sub" / "check.json").write_text("{}")                       # same name below the top level: copied
    for n in ("check.json", "printable.json", "sweep.json", "sweep.md", "look.png", "view.glb", "probe.json", "probe.md"):
        (f / n).write_text("stale")
    (f / "guide").mkdir()
    (f / "guide" / "g.txt").write_text("g")
    (f / "look-target").mkdir()
    assert _run(f, capsys)[0] == 0
    got = sorted(str(p.relative_to(f / "styled")) for p in (f / "styled").rglob("*") if p.is_file())
    assert "sub/b.stl" in got and "sub/check.json" in got and "style/right.stl" in got
    assert not any(n in got for n in ("check.json", "printable.json", "sweep.json", "sweep.md", "look.png", "view.glb",
                                       "probe.json", "probe.md", "guide/g.txt"))


def test_fix5_a_link_in_a_subfolder_is_refused_before_any_write(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right")
    (f / "sub").mkdir()
    os.symlink(f / "mates.json", f / "sub" / "l.json")
    code, _, err = _run(f, capsys)
    assert code == 2 and "sub/l.json" in err and not (f / "styled").exists() and not (f / ".styled-tmp").exists()


# ---- round 2: one ownership rule -----------------------------------------------------------------------------------

def _prev(f, capsys):
    """A real earlier run: styled/ with its manifest."""
    assert _run(f, capsys)[0] == 0


def test_r1_a_real_previous_styled_folder_is_replaced(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right")
    _prev(f, capsys)
    assert _run(f, capsys)[0] == 0 and (f / "styled" / "part.stl").is_file()
    assert not [p for p in f.iterdir() if p.name.startswith(".styled-")]


def test_r1_a_styled_folder_with_a_stray_file_is_refused_and_untouched(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right")
    _prev(f, capsys)
    (f / "styled" / "aux.stl").write_text("mine")
    code, _, err = _run(f, capsys)
    assert code == 2 and "styled/" in err and len(err.splitlines()) == 1
    assert (f / "styled" / "aux.stl").read_text() == "mine"


def test_r1_a_skin_inside_a_styled_folder_that_has_extra_files_survives(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right")
    _prev(f, capsys)
    shutil.copy(f / "style" / "right.stl", f / "styled" / "aux.stl")
    _edit(f, lambda e, s: e.update(skin="styled/aux.stl"))
    assert _run(f, capsys)[0] == 2 and (f / "styled" / "aux.stl").is_file()


def test_r1_a_hand_made_styled_folder_without_a_manifest_is_refused_and_untouched(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right")
    (f / "styled").mkdir()
    (f / "styled" / "old.txt").write_text("old")
    code, _, err = _run(f, capsys)
    assert code == 2 and "styled/" in err and (f / "styled" / "old.txt").read_text() == "old"


def test_r1_a_tampered_file_in_a_real_styled_folder_is_refused(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right")
    _prev(f, capsys)
    (f / "styled" / "mates.json").write_text("[1]")
    assert _run(f, capsys)[0] == 2 and (f / "styled" / "mates.json").read_text() == "[1]"


def test_r1_a_failed_run_leaves_a_real_previous_styled_folder(lab, tmp_path, capsys, monkeypatch):
    f = _project(lab, tmp_path, "right")
    _prev(f, capsys)
    monkeypatch.setattr(style.shutil, "copyfile", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    assert _run(f, capsys)[0] == 2
    assert (f / "styled" / "part.stl").is_file() and not [p for p in f.iterdir() if p.name.startswith(".styled-")]


def test_r3_a_style_json_link_is_refused(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right")
    real = tmp_path / "real-style.json"
    shutil.move(f / "style.json", real)
    os.symlink(real, f / "style.json")
    code, _, err = _run(f, capsys)
    assert code == 2 and "style.json" in err and not (f / "styled").exists()


def test_r3_a_walked_folder_that_leaves_the_folder_is_refused(lab, tmp_path, capsys, monkeypatch):
    f = _project(lab, tmp_path, "right")
    (f / "sub").mkdir()
    real = os.path.realpath
    monkeypatch.setattr(os.path, "realpath", lambda p, *a, **k: "/elsewhere" if str(p).endswith("sub") else real(p, *a, **k))
    code, _, err = _run(f, capsys)
    assert code == 2 and "sub" in err and not (f / "styled").exists()


def test_r4_within_is_false_across_drives_without_raising(monkeypatch):
    import ntpath

    from print_engineer import owned
    monkeypatch.setattr(os, "path", ntpath)
    assert owned._within("C:/a/b", "D:/a") is False
    assert owned._within("C:/a/b", "C:/a") is True


def test_r5_print_projects_folders_are_not_copied(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right")
    for d in ("print-projects", "Print-Projects-previous-001", ".print-projects-x"):
        (f / d).mkdir()
        (f / d / "x.3mf").write_text("x")
    (f / "sub").mkdir()
    (f / "sub" / "print-projects").mkdir()
    (f / "sub" / "print-projects" / "keep.txt").write_text("k")
    assert _run(f, capsys)[0] == 0
    names = {p.name.casefold() for p in (f / "styled").iterdir()}
    assert not any(n.startswith("print-projects") or n.startswith(".print-projects") for n in names)
    assert (f / "styled" / "sub" / "print-projects" / "keep.txt").is_file()


def test_r3_outputs_of_other_commands_in_styled_do_not_block_the_next_run(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right")
    _prev(f, capsys)
    (f / "styled" / "check.json").write_text("{}")
    (f / "styled" / "Look.png").write_text("x")
    (f / "styled" / "print-projects").mkdir()
    (f / "styled" / "print-projects" / "plate-001.3mf").write_text("x")
    (f / "styled" / ".print-projects.lock").write_text("x")
    assert _run(f, capsys)[0] == 0
    assert not (f / "styled" / "check.json").exists() and not (f / "styled" / "print-projects").exists()


def test_r3_styled_folder_follows_the_umask_not_mkdtemp(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right")
    old = os.umask(0o022)
    try:
        assert _run(f, capsys)[0] == 0
    finally:
        os.umask(old)
    assert (f / "styled").stat().st_mode & 0o777 == 0o755


def test_r3_a_leftover_look_target_temp_folder_is_not_copied(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right")
    (f / ".look-target-abc").mkdir()
    (f / ".look-target-abc" / "front.png").write_text("x")
    assert _run(f, capsys)[0] == 0 and not (f / "styled" / ".look-target-abc").exists()


@pytest.mark.parametrize("made", ["3d-builds/project", "look-target"])
def test_a_new_run_keeps_an_edited_folder_that_has_its_own_record(lab, tmp_path, capsys, made):
    from print_engineer import owned
    f = _project(lab, tmp_path, "right")
    assert _run(f, capsys)[0] == 0
    d = f / "styled" / made
    d.mkdir(parents=True)
    (d / "a.txt").write_text("x")
    owned.write(str(d), "builds")
    assert _run(f, capsys)[0] == 0 and not d.exists()       # unchanged: replaced as before
    d.mkdir(parents=True)
    (d / "a.txt").write_text("x")
    owned.write(str(d), "builds")
    (d / "a.txt").write_text("mine")
    code, _, err = _run(f, capsys)
    assert code == 2 and "did not write" in err and (d / "a.txt").read_text() == "mine"
    (d / owned.MANIFEST).write_text("[" * 100_000)          # a record nobody can read is not a match
    code, _, err = _run(f, capsys)
    assert code == 2 and "did not write" in err and (d / "a.txt").exists()


@pytest.mark.parametrize("mine", ["3d-builds/my-notes.txt", "3d-builds/project/a.txt", "look-target/a.txt", "3D-Builds/a.txt"])
def test_a_new_run_keeps_a_file_no_record_covers(lab, tmp_path, capsys, mine):
    from print_engineer import owned
    f = _project(lab, tmp_path, "right")
    assert _run(f, capsys)[0] == 0
    ours = f / "styled" / "3d-builds" / "ours"
    ours.mkdir(parents=True)
    (ours / "b.txt").write_text("x")
    owned.write(str(ours), "builds")
    at = f / "styled" / mine
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text("mine")
    code, _, err = _run(f, capsys)
    assert code == 2 and "did not write" in err and at.read_text() == "mine"
    at.unlink()
    assert _run(f, capsys)[0] == 0 and not ours.exists()


def test_a_record_nested_too_deep_is_not_owned(tmp_path):
    from print_engineer import owned
    for at in (tmp_path, tmp_path / "sub"):
        at.mkdir(exist_ok=True)
        owned.write(str(tmp_path), "style")
        (at / owned.MANIFEST).write_text("[" * 100_000)
        with pytest.raises(owned.NotOwned):
            owned.check(str(tmp_path), "style", "styled", regenerated=lambda name: name == "sub")
        (at / owned.MANIFEST).unlink()


def test_r3_an_unreadable_owned_file_is_not_owned_not_a_traceback(tmp_path, monkeypatch):
    from print_engineer import owned
    d = tmp_path / "out"
    d.mkdir()
    (d / "a.png").write_text("x")
    owned.write(str(d), "look")
    def boom(p):
        raise PermissionError(p)
    monkeypatch.setattr(owned, "_sha", boom)
    with pytest.raises(owned.NotOwned):
        owned.check(str(d), "look", "look-target")


SOCKET = {"void": [[0, 0, 1], [0, 0, 3]], "solid": [[3, 0, 3]], "margin_mm": 0.2}


@pytest.fixture
def socket_project(tmp_path):
    folder = tmp_path / "socket"
    (folder / "style").mkdir(parents=True)
    (folder / "print.json").write_text(json.dumps({"parts": {"part.stl": {"up": [0, 0, 1]}}}))
    box = Box(20, 20, 10, align=MIN_Z)
    for name, body in (
        ("open", box - Pos(0, 0, 2) * Cylinder(2, 6)),
        ("sealed", box),
        ("wide", box - Pos(0, 0, 2) * Cylinder(4, 6)),
    ):
        _stl(body, str(folder / "style" / f"{name}.stl"))

    def project(original="open", styled="open", recipe=None, interfaces=None):
        shutil.copyfile(folder / "style" / f"{original}.stl", folder / "part.stl")
        entry = {
            "skin_before": f"style/{recipe or original}.stl",
            "skin": f"style/{styled}.stl",
            "ops": [],
            "interfaces": {"Mounting socket": SOCKET} if interfaces is None else interfaces,
        }
        (folder / "style.json").write_text(json.dumps({"parts": {"part.stl": entry}}))
        return folder

    return project


@pytest.mark.parametrize(("original", "styled", "bad_group"), [
    ("open", "open", None),
    ("sealed", "open", "void"),
    ("wide", "open", "solid"),
    ("open", "sealed", "void"),
    ("open", "wide", "solid"),
    ("sealed", "sealed", "void"),
])
def test_required_interfaces_on_each_mesh(socket_project, capsys, original, styled, bad_group):
    folder = socket_project(original, styled)
    code, out, err = _run(folder, capsys)
    assert (code, err) == (int(bad_group is not None), ""), (out, err)
    report = _report(folder)
    assert report["recipe"]["pass"] and report["fits"] == {} and report["keep"] == []
    assert report["pass"] == (bad_group is None)
    for state, geometry in (("original", original), ("styled", styled)):
        row = report["interfaces"]["Mounting socket"][state]
        assert row["pass"] == (geometry == "open")
        assert (f"Mounting socket ({state})" in out[0]) == (geometry != "open")
        for group in ("void", "solid"):
            clearance = row[f"min_{group}_clearance_mm"]
            if geometry != "open" and group == bad_group:
                assert clearance < 0
            else:
                assert clearance >= SOCKET["margin_mm"]
    if bad_group:
        assert (folder / "styled" / "part.stl").read_bytes() == (folder / "part.stl").read_bytes()
    else:
        assert (folder / "styled" / "part.stl").read_bytes() != (folder / "part.stl").read_bytes()


def test_recipe_failure_reports_original_interfaces_only(socket_project, capsys):
    folder = socket_project(original="sealed", recipe="open")
    code, out, err = _run(folder, capsys)
    assert code == 1 and not err
    report = _report(folder)
    assert not report["recipe"]["pass"]
    row = report["interfaces"]["Mounting socket"]
    assert row["original"]["pass"] is False and row["styled"] is None
    assert "recipe FAIL" in out[0] and "Mounting socket (original)" in out[0]
    assert (folder / "styled" / "part.stl").read_bytes() == (folder / "part.stl").read_bytes()


@pytest.mark.parametrize(("interfaces", "message"), [
    ({}, "interfaces"),
    ([], "interfaces"),
    ({" ": SOCKET}, "interface name"),
    ({"Bad\nname": SOCKET}, "interface name"),
    ({"Socket": []}, "Socket"),
    ({"Socket": {**SOCKET, "extra": 1}}, "extra"),
    ({"Socket": {"void": SOCKET["void"], "solid": SOCKET["solid"]}}, "margin_mm"),
    ({"Socket": {**SOCKET, "void": []}}, "void"),
    ({"Socket": {**SOCKET, "solid": [[0, 1]]}}, "solid"),
    ({"Socket": {**SOCKET, "solid": [[True, 1, 2]]}}, "solid"),
    ({"Socket": {**SOCKET, "void": [[0, float("nan"), 2]]}}, "void"),
    ({"Socket": {**SOCKET, "margin_mm": 0}}, "margin_mm"),
    ({"Socket": {**SOCKET, "margin_mm": True}}, "margin_mm"),
    ({"Socket": {**SOCKET, "margin_mm": float("inf")}}, "margin_mm"),
])
def test_invalid_interfaces_fail_before_writing(socket_project, capsys, interfaces, message):
    folder = socket_project(interfaces=interfaces)
    code, out, err = _run(folder, capsys)
    assert code == 2 and not out and "part.stl" in err and message in err, err
    assert not (folder / "styled").exists()


def test_depth_measures_overlapping_shells_as_their_union():
    move = trimesh.transformations.translation_matrix
    box = trimesh.creation.box
    cross = trimesh.util.concatenate([box((20, 20, 20)), box((10, 10, 40))])
    assert style.depth(cross, [[4.95, 0, 0], [0, 0, 18], [0, 0, 23]]) == pytest.approx([5.05, 2, -3], abs=0.1)
    hole = box((6, 6, 6))
    hole.invert()
    hollow = trimesh.util.concatenate([box((20, 20, 20)), hole, box((10, 10, 10), move((14, 0, 0))), box((2, 2, 2))])
    # the middle of a loose bead in a cavity, the cavity itself, the wall around it, past the overlapping box
    assert style.depth(hollow, [[0, 0, 0], [2, 0, 0], [6, 0, 0], [20, 0, 0]]) == pytest.approx([1, -1, 3, -1], abs=1e-3)


def test_required_interface_fails_when_a_clearance_is_nonfinite(socket_project, capsys, monkeypatch):
    folder = socket_project()
    measure = style.depth

    def nonfinite(mesh, points):
        distances = measure(mesh, points)
        distances[0] = np.nan
        return distances

    monkeypatch.setattr(style, "depth", nonfinite)
    code, _, err = _run(folder, capsys)
    assert code == 1 and not err
    rows = _report(folder)["interfaces"]["Mounting socket"]
    for row in rows.values():
        assert row == {"pass": False, "min_void_clearance_mm": None, "min_solid_clearance_mm": 1.0}


def test_style_copy_keeps_folder_access_and_drops_setuid(lab, tmp_path, capsys):
    f = _project(lab, tmp_path, "right")
    (f / "private").mkdir()
    (f / "private" / "a.step").write_text("a")
    (f / "private").chmod(0o700)
    (f / "tool").write_text("x")
    (f / "tool").chmod(0o4755)
    assert _run(f, capsys)[0] == 0
    assert (f / "styled" / "private").stat().st_mode & 0o777 == 0o700
    assert (f / "styled" / "tool").stat().st_mode & 0o7777 == 0o755


def test_clean_leaves_no_vertex_of_a_dropped_triangle():
    from print_engineer import slop
    box = trimesh.creation.box((10, 10, 10))
    n = len(box.vertices)
    mesh = trimesh.Trimesh(np.vstack([box.vertices, [[30, 30, 30]]]), np.vstack([box.faces, [[0, 0, n]]]), process=False)
    slop.clean(mesh)
    assert mesh.is_watertight and mesh.body_count == 1 and len(mesh.vertices) == n


@pytest.mark.parametrize(("kind", "closed"), [("normals", True), ("texture", False)])
def test_style_and_check_agree_on_which_mesh_is_closed(tmp_path, kind, closed):
    box = trimesh.creation.box([20] * 3)
    box.unmerge_vertices()
    if kind == "normals":
        box = trimesh.Trimesh(box.vertices, box.faces, vertex_normals=box.vertex_normals, process=False)
    else:
        box.visual = trimesh.visual.TextureVisuals(uv=[[i / len(box.vertices), i % 3 / 3] for i in range(len(box.vertices))])
    path = tmp_path / "part.glb"
    box.export(path, include_normals=kind == "normals")
    for load, error in ((lambda: style._mesh(path, "part.glb"), style.StyleError), (lambda: slop.load(path), ValueError)):
        if closed:
            load()
        else:
            with pytest.raises(error, match="not watertight"):
                load()
