"""`print-engineer builds`: parse the written project back and compare it with the folder it came from."""
import base64, io, json, os, re

import numpy as np
import pytest
import trimesh

from print_engineer import builds, cli, owned, style, view
from tests.test_eng import assembly, box, parts
from tests.test_hinges import HINGE

VEC = r"\[([^\]]*)\]"
REQ = {"consequence": "low", "if_it_breaks": "nothing much", "risks": [], "material": "PETG",
       "part_materials": {"lid.stl": "PLA"},
       "environment": {"max_temp_c": 30, "outdoor_sun": False, "humid": False, "source": "desk"},
       "motion": {"torque_nm": "none", "speed_rpm": "none", "travel_mm": "none", "cycles": "none", "source": ""}, "loads": "none"}


def put(d, name, data):
    with open(os.path.join(d, name), "w") as f:
        json.dump(data, f)


def dock(mates=(), prints=None, req=None, glued=(), extra=(), **options):
    """body, a lid hinged on it, a sliding drawer and a pin that sits still."""
    meshes = dict(body=box(0, 40, 0, 20, -4, 0), lid=box(0, 30, 0, 20, 0, 2), drawer=box(50, 60, 0, 10, 0, 5),
                  pin=box(70, 72, 0, 2, 0, 2))
    meshes.update(extra)
    d = parts(**meshes)
    names = [f"{n}.stl" for n in meshes]
    options.setdefault("fixed", ["body.stl"])
    options.setdefault("motion", {"drawer.stl": {"axis": "y", "travel": 52.5, "sign": -1}})
    options.setdefault("hinges", {"lid.stl": HINGE})
    assembly(d, [names[:1], names[1:]], glued=list(glued), **options)
    put(d, "mates.json", list(mates))
    if prints is not None:
        put(d, "print.json", {"parts": prints})
    if req is not None:
        put(d, "requirements.json", req)
    return d


def build(d, out=None, expect=0):
    code = cli.main(["builds", d, *(["--out", out] if out else [])])
    assert code == expect, code
    out = os.path.join(out or os.path.join(d, "3d-builds"), "project")
    if not os.path.isdir(out):
        return {}
    return {name: open(os.path.join(out, name), encoding="utf-8").read() for name in os.listdir(out) if name != owned.MANIFEST}


def frames(text):
    """{frame: (origin, z, x)} of one part file."""
    return {m[0]: tuple([float(v) for v in g.split(",")] for g in m[1:]) for m in re.findall(
        rf"frame (\w+) = place\(origin: {VEC}, z: {VEC}, x: {VEC}\)", text)}


def joints(asm):
    """{joint: (kind, parent part, parent frame, child part, child frame, limit or None)}"""
    out = {}
    for name, kind, a, af, b, bf, rest in re.findall(r"joint (\w+) = (\w+)\((\w+)\.(\w+), (\w+)\.(\w+), (.*)\)$", asm, re.M):
        limit = re.search(r"limit: 0\.\.([\d.]+)", rest)
        assert "same_way: true" in rest
        out[name] = (kind, a, af, b, bf, float(limit[1]) if limit else None)
    return out


def test_a_dock_reads_back_as_it_was_written(capsys):
    d = dock(req=REQ, prints={"body.stl": {"up": [0, 0, 1], "walls": 3, "infill": 40}, "lid.stl": {"up": [0, 0, -1]},
                              "drawer.stl": {"up": [1, 0, 0], "infill": 15}})
    files = build(d)
    assert capsys.readouterr().out.startswith(f"3D Builds project: {d}/3d-builds/project (4 parts, 1 hinges, 1 slides)\n")
    assert sorted(files) == sorted(["main.asm.txt", "design.json"] + [f"{n}.{e}.txt" for n in ("body", "lid", "drawer", "pin")
                                                                     for e in ("part", "stl")])
    asm = files["main.asm.txt"]
    assert asm.startswith("partdown 2\nassembly ")
    assert re.findall(r'use (\w+) = part\("(\w+)\.part"\)', asm) == [(n, n) for n in ("body", "lid", "drawer", "pin")]
    assert joints(asm) == {
        "turn_lid": ("revolute", "body", "turn_lid", "lid", "turn_lid", 100),
        "slide_drawer": ("prismatic", "body", "slide_drawer", "drawer", "slide_drawer", 52.5),
        "fix_pin": ("fixed", "body", "origin", "pin", "origin", None)}
    body, lid, drawer, pin = (frames(files[f"{n}.part.txt"]) for n in ("body", "lid", "drawer", "pin"))
    # sign -1 about y: z is -y, x the next world axis (z)
    assert lid["turn_lid"] == body["turn_lid"] == ([0, 10, 0], [0, -1, 0], [0, 0, 1])
    assert drawer["slide_drawer"] == body["slide_drawer"] == ([0, 0, 0], [0, -1, 0], [0, 0, 1])
    assert pin["origin"] == body["origin"] == ([0, 0, 0], [0, 0, 1], [1, 0, 0])
    # print bed: z = -up, origin on the face furthest that way
    assert body["print_bed"] == ([0, 0, -4], [0, 0, -1], [1, 0, 0])
    assert lid["print_bed"] == ([0, 0, 2], [0, 0, 1], [1, 0, 0])
    assert drawer["print_bed"] == ([50, 0, 0], [-1, 0, 0], [0, 1, 0])
    assert "print_bed" not in pin and not re.search(r"-0[],]", "".join(files.values()))
    assert 'material "PETG"' in files["body.part.txt"] and 'material "PLA"' in files["lid.part.txt"]
    assert "made by print(walls: 3, infill: 40)" in files["body.part.txt"]
    assert "made by print(infill: 15)" in files["drawer.part.txt"] and "made by print\n" in files["pin.part.txt"]
    assert 'shape = import("lid.stl")' in files["lid.part.txt"]
    colours = [re.search(r'color "(#\w+)"', files[f"{n}.part.txt"])[1] for n in ("body", "lid", "drawer", "pin")]
    assert len(set(colours)) == 4 and len(set(builds.COLOURS)) == 8
    data = json.loads(files["design.json"])
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", data["createdOnFiles"].pop("at"))
    assert data == {"v": 1, "createdOnFiles": {"v": 1}, "title": os.path.basename(d).strip(), "units": "metric",
                    "couldInjure": False, "suggest": []}
    for name, source in (("body", "body.stl"), ("drawer", "drawer.stl")):
        text = files[f"{name}.stl.txt"]
        assert "\n" not in text
        got = trimesh.load(io.BytesIO(base64.b64decode(text)), file_type="stl")
        want = trimesh.load(os.path.join(d, source))
        assert np.allclose(got.bounds, want.bounds) and got.volume == pytest.approx(want.volume)


def test_without_print_or_requirements_the_mates_give_the_material():
    mates = [{"kind": "snap", "a": "lid.stl", "b": "body.stl", "material": "PLA"},
             {"kind": "snap", "a": "pin.stl", "b": "body.stl", "material": "PETG"}]
    d = dock(mates=mates)
    files = build(d)
    assert 'material "PLA"' in files["lid.part.txt"] and 'material "PETG"' in files["pin.part.txt"]
    assert "material" not in files["body.part.txt"] and "material" not in files["drawer.part.txt"]     # they disagree / no mate
    assert "print_bed" not in files["lid.part.txt"]
    assert json.loads(files["design.json"])["couldInjure"] is False


def test_high_consequence_and_the_eng_folder_title(tmp_path):
    d = dock(req=dict(REQ, consequence="high"))
    eng = tmp_path / "Pi: dock!" / "eng"
    os.makedirs(eng.parent)
    os.rename(d, eng)
    files = build(str(eng))
    assert json.loads(files["design.json"])["couldInjure"] is True
    assert 'assembly "Pi dock" {' in files["main.asm.txt"]


def test_any_listed_risk_sets_could_injure():
    assert json.loads(build(dock(req=dict(REQ, risks=["child"])))["design.json"])["couldInjure"] is True


def test_glued_parts_move_with_their_leader():
    d = dock(extra=dict(knob=box(10, 14, 20, 26, 0, 2), grip=box(52, 54, 10, 12, 0, 2)),
             glued=[["knob.stl", "lid.stl"], ["grip.stl", "drawer.stl"], ["pin.stl", "body.stl"]])
    found = joints(build(d)["main.asm.txt"])
    assert found["fix_knob"] == ("fixed", "lid", "origin", "knob", "origin", None)
    assert found["fix_grip"] == ("fixed", "drawer", "origin", "grip", "origin", None)
    assert found["fix_pin"] == ("fixed", "body", "origin", "pin", "origin", None)
    assert len(found) == 5


def test_screwed_parts_move_with_their_leader(monkeypatch, capsys):
    monkeypatch.setattr(builds.check, "_mates", lambda folder: [
        {"kind": "screw", "status": "PASS", "a": a, "b": b, "at": [12, 23, 0], "axis": "+z"} for a, b in [("knob.stl", "lid.stl"), ("grip.stl", "drawer.stl")]])
    d = dock(extra=dict(knob=box(10, 14, 20, 26, 0, 2), grip=box(52, 54, 10, 12, 0, 2)))
    found = joints(build(d)["main.asm.txt"])
    assert found["fix_knob"][1] == "lid" and found["fix_grip"][1] == "drawer"
    assert "clipped to" not in capsys.readouterr().out


def test_a_group_away_from_the_root_hangs_by_its_first_part():
    found = joints(build(dock(extra=dict(tab=box(80, 82, 0, 2, 0, 2)), glued=[["pin.stl", "tab.stl"]]))["main.asm.txt"])
    assert found["fix_pin"][1] == "body" and found["fix_tab"][1] == "pin"


def test_a_clip_that_would_carry_a_part_along_a_slide_is_a_note(capsys, monkeypatch):
    checks = [{"kind": "snap", "status": "PASS", "a": "pin.stl", "b": "drawer.stl"},
              {"kind": "snap", "status": "PASS", "a": "lid.stl", "b": "body.stl"}]
    monkeypatch.setattr(builds.check, "_mates", lambda folder: checks)
    found = joints(build(dock())["main.asm.txt"])
    assert found["fix_pin"][1] == "body"
    out = capsys.readouterr().out
    assert "NOTE pin.stl is clipped to drawer.stl: glue them in assembly.json to show them moving together" in out
    assert out.count("is clipped to") == 1


def test_a_clip_on_a_clip_along_a_slide_is_a_note_too(capsys, monkeypatch):
    checks = [{"kind": "snap", "status": "PASS", "a": a, "b": b} for a, b in [("pin.stl", "drawer.stl"), ("tail.stl", "pin.stl")]]
    monkeypatch.setattr(builds.check, "_mates", lambda folder: checks)
    build(dock(extra=dict(tail=box(80, 82, 0, 2, 0, 2))))
    out = capsys.readouterr().out
    assert "NOTE pin.stl is clipped to drawer.stl" in out and "NOTE tail.stl is clipped to pin.stl" in out


@pytest.mark.parametrize("other", ["body", "lid"])
def test_a_slide_clipped_to_the_fixed_body_or_the_lid_is_refused(capsys, monkeypatch, other):
    monkeypatch.setattr(builds.check, "_mates", lambda folder: [
        {"kind": "snap", "status": "PASS", "a": "drawer.stl", "b": f"{other}.stl"}])
    assert build(dock(hinges={} if other == "body" else {"lid.stl": HINGE}), expect=2) == {}
    assert "drawer.stl: a moving part is glued or snapped to" in "".join(capsys.readouterr())


def test_bought_and_stock_parts_are_bought():
    pin = trimesh.creation.cylinder(radius=0.875, height=10).apply_translation((60, 30, 5))
    d = parts(body=box(0, 40, 0, 20, -4, 0), pin=pin)
    assembly(d, [["body.stl"], ["pin.stl", {"part": "bought:sg90", "pos": [100, 0, 0], "rot": [0, 0, 0]}]],
             fixed=["body.stl"], stock={"pin.stl": {"diameter": 1.75}})
    put(d, "mates.json", [])
    put(d, "print.json", {"parts": {"body.stl": {"up": [0, 0, 1]}}})
    put(d, "requirements.json", dict(REQ, part_materials={}))
    files = build(d)
    assert "made by bought" in files["sg90.part.txt"] and "made by bought" in files["pin.part.txt"]
    assert "print_bed" not in files["sg90.part.txt"] + files["pin.part.txt"]
    assert "material" not in files["sg90.part.txt"] and 'material "PETG"' in files["pin.part.txt"]
    assert base64.b64decode(files["sg90.stl.txt"])


def test_one_part_has_no_joint():
    d = parts(body=box(0, 4, 0, 4, 0, 4))
    assembly(d, [["body.stl"]])
    put(d, "mates.json", [])
    asm = build(d)["main.asm.txt"]
    assert "joint" not in asm and asm.count("use ") == 1


def test_the_root_is_the_first_part_that_does_not_move():
    d = dock(fixed=[], motion={"body.stl": {"axis": "x", "travel": 3}}, hinges={})
    assert all(j[1] == "lid" or j[3] == "body" for j in joints(build(d)["main.asm.txt"]).values())


def test_names():
    got = builds.names(["a b.stl", "Lid.stl", "lid.stl", "lid_2.stl", "part.stl", "Check.stl", "9x.stl", "_y.stl",
                        "bought:sg90", "joint.3mf"])
    assert list(got.values()) == ["a_b", "Lid", "lid_2", "lid_2_2", "p_part", "p_Check", "p_9x", "p__y", "sg90", "p_joint"]


@pytest.mark.parametrize("word", ["on", "area", "mass", "volume", "units", "min_wall", "in", "sketch"])
def test_a_word_of_the_language_is_not_a_part_name(word):
    assert builds.names([f"{word}.stl"]) == {f"{word}.stl": f"p_{word}"}


def test_numbers():
    assert [builds._num(v) for v in (0, -0.0, -1e-9, 1e-7, 2.5, 100, 1e21)] == [
        "0", "0", "0", "0", "2.5", "100", "1000000000000000000000"]


@pytest.mark.parametrize(("change", "words"), [
    (lambda d: os.remove(f"{d}/assembly.json"), "assembly.json is required"),
    (lambda d: os.remove(f"{d}/mates.json"), "mates.json: missing"),
    (lambda d: open(f"{d}/requirements.json", "w").write("{"), "requirements.json: not valid JSON"),
    (lambda d: open(f"{d}/print.json", "w").write("{"), "print.json: not valid JSON"),
    (lambda d: put(d, "print.json", {}), 'needs a "parts" object'),
    (lambda d: put(d, "print.json", {"parts": {"body.stl": {"walls": 0}}}), "walls for body.stl must be"),
    (lambda d: open(f"{d}/lid.stl", "w").write("junk"), "lid.stl"),
    (lambda d: assembly(d, [["body.stl"]], motion={"body.stl": {"axis": "x", "travel": 1}}), "name one fixed part"),
    (lambda d: assembly(d, [["body.stl"], ["drawer.stl"]], fixed=["body.stl"], glued=[["body.stl", "drawer.stl"]],
                        motion={"drawer.stl": {"axis": "x", "travel": 1}}), "glued or snapped to the fixed body"),
    (lambda d: assembly(d, [["body.stl"], ["pin.stl", "drawer.stl"]], fixed=["body.stl", "pin.stl"],
                        glued=[["pin.stl", "drawer.stl"]], motion={"drawer.stl": {"axis": "x", "travel": 1}}),
     "glued or snapped to the fixed body"),
    (lambda d: put(d, "assembly.json", {"steps": [1]}), "a step is"),
    (lambda d: put(d, "assembly.json", {"steps": [{"add": 3}]}), "a step is"),
    (lambda d: put(d, "assembly.json", {"steps": 1}), "no steps"),
    (lambda d: put(d, "assembly.json", []), "must be an object"),
    (lambda d: assembly(d, [["drawer.stl", "pin.stl"]], glued=[["pin.stl", "drawer.stl"]],
                        motion={"drawer.stl": {"axis": "x", "travel": 1}, "pin.stl": {"axis": "y", "travel": 1}},
                        fixed=[]), "name one fixed part"),
    (lambda d: assembly(d, [["body.stl"], ["drawer.stl", "pin.stl"]], fixed=["body.stl"],
                        glued=[["pin.stl", "drawer.stl"]], motion={"drawer.stl": {"axis": "x", "travel": 1},
                                                                  "pin.stl": {"axis": "y", "travel": 1}}),
     "two different motions in one body: drawer.stl+pin.stl"),
])
def test_an_input_problem_is_one_line_and_keeps_the_old_project(change, words, capsys):
    d = dock()
    old = build(d)
    capsys.readouterr()
    change(d)
    assert build(d, expect=2) == old
    err = capsys.readouterr().err
    assert words in err and err.count("\n") == 1, err


def test_over_the_triangle_cap_names_the_part(capsys, monkeypatch):
    monkeypatch.setattr(view, "MAX_TRIANGLES", 20)
    assert build(dock(), expect=2) == {}
    assert "48 triangles, over the 20 cap (passed at lid.stl)" in capsys.readouterr().err


def test_a_project_we_did_not_write_is_left_alone(tmp_path, capsys):
    d = dock()
    (tmp_path / "project").mkdir()
    (tmp_path / "project" / "mine.txt").write_text("keep")
    assert build(d, str(tmp_path), expect=2) == {"mine.txt": "keep"}
    assert "did not write" in capsys.readouterr().err and os.listdir(tmp_path) == ["project"]


def test_our_own_project_is_replaced_whole(tmp_path):
    (tmp_path / "project").mkdir()                          # an empty folder is ours to fill
    assert "drawer.part.txt" in build(dock(), str(tmp_path))
    d = parts(body=box(0, 4, 0, 4, 0, 4))
    assembly(d, [["body.stl"]])
    put(d, "mates.json", [])
    assert sorted(build(d, str(tmp_path))) == ["body.part.txt", "body.stl.txt", "design.json", "main.asm.txt"]
    assert os.listdir(tmp_path) == ["project"]              # no scratch folder left behind


@pytest.mark.parametrize("name", ["main.asm.txt", "mine.txt"])
def test_an_edited_project_is_kept(tmp_path, capsys, name):
    d = dock()
    build(d, str(tmp_path))
    with open(tmp_path / "project" / name, "a") as f:
        f.write("mine")
    kept = build(d, str(tmp_path), expect=2)
    assert kept[name].endswith("mine") and "files or edits print-engineer did not write" in capsys.readouterr().err
    assert os.listdir(tmp_path) == ["project"]


def test_the_default_output_is_not_a_design_file_for_style():
    assert style._skipped("3d-builds") and style._regenerated("3d-builds")


def test_a_joint_never_takes_a_part_name():
    d = dock(extra=dict(fix_pin=box(80, 82, 0, 2, 0, 2), Turn_lid=box(90, 92, 0, 2, 0, 2)))
    asm = build(d)["main.asm.txt"]
    every = [n.lower() for n in re.findall(r"^  (?:use|joint) (\w+)", asm, re.M)]
    assert len(set(every)) == len(every) == 11 and {"fix_pin_2", "turn_lid_2"} <= set(joints(asm))


def test_a_mate_that_fails_check_is_a_note(capsys):
    d = dock(mates=[{"kind": "snap", "a": "pin.stl", "b": "drawer.stl", "material": "PLA"}])
    assert joints(build(d)["main.asm.txt"])["fix_pin"][1] == "body"
    out = capsys.readouterr().out
    assert out.count("this mate fails check, so it joins nothing here") == 1, out


def test_a_failed_mate_on_a_glued_pair_does_not_claim_the_joint_is_gone(capsys):
    d = dock(extra=dict(knob=box(10, 14, 60, 66, 0, 2)), glued=[["lid.stl", "knob.stl"]],
             mates=[{"kind": "glue", "a": "knob.stl", "b": "lid.stl", "material": "PLA"}])
    assert joints(build(d)["main.asm.txt"])["fix_knob"][1] == "lid"
    out = capsys.readouterr().out
    assert "glues the pair, so it is shown joined" in out and "joins nothing" not in out, out


@pytest.mark.parametrize("which", ["out", "project"])
def test_symlinks_are_refused(tmp_path, capsys, which):
    (tmp_path / "real").mkdir()
    if which == "out":
        os.symlink(tmp_path / "real", tmp_path / "out")
    else:
        (tmp_path / "out").mkdir()
        os.symlink(tmp_path / "real", tmp_path / "out" / "project")
    assert cli.main(["builds", dock(), "--out", str(tmp_path / "out")]) == 2
    assert "symlink" in capsys.readouterr().err and os.listdir(tmp_path / "real") == []
