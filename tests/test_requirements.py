"""requirements.json: the form, the refusal, heat, layer direction and mate materials."""
import copy
import json
import re
import shutil
from pathlib import Path

import pytest
import trimesh

from print_engineer import cli, materials, orca, requirements

ROOT = Path(__file__).resolve().parents[1]
AFTER = ROOT / "examples" / "falls-apart" / "after"
FORM = {
    "consequence": "low", "if_it_breaks": "the spool drops onto the printer bed", "risks": [],
    "material": "PETG-CF", "part_materials": {},
    "environment": {"max_temp_c": 60, "outdoor_sun": False, "humid": False, "source": "user: enclosure air 60 C"},
    "motion": {"torque_nm": "none", "speed_rpm": "none", "travel_mm": "none", "cycles": "none", "source": "user"},
    "loads": [{"part": "hook.stl", "force_n": 12.3, "stress_axis": "+x", "source": "user: 1.25 kg spool x 9.81"}]}


def form(**changes):
    """FORM with changes; "environment__max_temp_c" sets a key of a block."""
    f = copy.deepcopy(FORM)
    for key, value in changes.items():
        *block, last = key.split("__")
        (f[block[0]] if block else f)[last] = value
    return f


def save(folder, req, up=None):
    (folder / "requirements.json").write_text(json.dumps(req))
    if up is not None:
        (folder / "print.json").write_text(json.dumps({"parts": {"hook.stl": {"up": up}}}))
    return folder


def texts(folder, kind, **kw):
    return [(r["status"], r["text"]) for r in requirements.rows(str(folder), **kw) if r["kind"] == kind]


def command(folder, capsys, name="requirements"):
    capsys.readouterr()
    code = cli.main([name, str(folder)])
    return code, *capsys.readouterr()


def test_the_material_table_is_whole():
    assert materials.table_errors() == []
    table = copy.deepcopy(materials.load())
    table["PETG-CF"]["xy_source"] = ""
    assert materials.table_errors(table) == ["PETG-CF: xy_mpa needs a value and a source with a URL"]
    with pytest.raises(KeyError, match="no material row for PEEK; known: PLA, "):
        materials.row("PEEK")


def test_form_full_example_passes(tmp_path, capsys):
    code, out, err = command(save(tmp_path, FORM), capsys)
    assert (code, err) == (0, "")
    lines = out.splitlines()
    assert lines[0] == "CHOOSE FAIL choose PLA: heat 57.6 C HDT 1.8 MPa; XY 35.65 / Z 11.76 (0.33 x XY, INFER) MPa"
    assert "CHOOSE NOTE choose ABS: heat 105 C Tg; XY 39 / Z 21 MPa" in lines
    assert "PASS req consequence low: safety factor 2 (research ST b8 proposal, INFER)" in lines
    assert ('NOTE req slicer: slicing uses the --printer filament, not PETG-CF; give --printer a project made with '
            '"Generic PETG-CF @BBL A1" (not automatic yet)') in lines
    assert sorted(p.name for p in tmp_path.iterdir()) == ["requirements.json"]


@pytest.mark.parametrize("dotted", ["environment.max_temp_c", "motion.torque_nm", "motion.speed_rpm", "motion.travel_mm",
                                    "motion.cycles", "loads"])
def test_form_a_missing_number_exits_2_and_is_named(tmp_path, capsys, dotted):
    req = form()
    *block, last = dotted.split(".")
    del (req[block[0]] if block else req)[last]
    code, out, err = command(save(tmp_path, req), capsys)
    assert (code, out) == (2, "") and err.startswith(f"requirements.json: {dotted} missing"), err
    assert len(err.splitlines()) == 1


@pytest.mark.parametrize("changes", [
    {"risks": ["boredom"]}, {"risks": [["child"]]}, {"consequence": "tiny"}, {"if_it_breaks": " "}, {"material": "PEEK"},
    {"material": []}, {"part_materials": {"a.stl": {}}}, {"surprise": 1}, {"environment": 5},
    {"environment__max_temp_c": "none"}, {"environment__max_temp_c": True}, {"environment__max_temp_c": float("nan")},
    {"environment__max_temp_c": 10 ** 400}, {"environment__humid": "no"}, {"environment__source": ""},
    {"motion__cycles": -1}, {"motion__cycles": 5, "motion__source": ""}, {"loads": "some"}, {"loads": [5]},
    {"loads": [{**FORM["loads"][0], "force_n": 0}]}, {"loads": [{**FORM["loads"][0], "stress_axis": "x"}]},
    {"loads": [{**FORM["loads"][0], "stress_axis": [1, 0]}]}, {"loads": [{**FORM["loads"][0], "source": ""}]}])
def test_form_a_bad_value_exits_2_with_one_line(tmp_path, capsys, changes):
    code, out, err = command(save(tmp_path, form(**changes)), capsys)
    assert (code, out) == (2, "") and err.startswith("requirements.json: ") and len(err.splitlines()) == 1, err
    assert texts(tmp_path, "file") == [("FAIL", err.strip())]


def test_form_missing_or_unreadable_file(tmp_path, capsys):
    assert command(tmp_path, capsys) == (2, "", "requirements.json: missing (see references/materials.md)\n")
    (tmp_path / "requirements.json").write_text("{")
    assert command(tmp_path, capsys) == (2, "", "requirements.json: not valid JSON\n")


def test_a_form_that_exists_but_cannot_be_judged_never_goes_quiet(tmp_path, capsys):
    folder = shutil.copytree(AFTER, tmp_path / "after")
    (folder / "requirements.json").symlink_to(tmp_path / "gone.json")          # the form was left out of the copy
    assert texts(folder, "file") == [("FAIL", "requirements.json: cannot be read")]
    code, out, _ = command(folder, capsys, "check")
    assert code == 1 and "FAIL req requirements.json: cannot be read" in out.splitlines()
    assert command(folder, capsys)[::2] == (2, "requirements.json: cannot be read\n")
    (folder / "requirements.json").unlink()
    (folder / "requirements.json").mkdir()
    assert command(folder, capsys)[::2] == (2, "requirements.json: cannot be read\n")


def test_a_form_with_a_repeated_key_is_refused(tmp_path, capsys):
    good = json.dumps(FORM)
    for text in ('{"risks": ["child"], ' + good[1:].replace('"risks": []', '"risks": []'),
                 good.replace('"force_n": 12.3', '"force_n": 12.3, "force_n": 1'),
                 good.replace('"max_temp_c": 60', '"max_temp_c": 60, "max_temp_c": 20')):
        (tmp_path / "requirements.json").write_text(text)
        code, out, err = command(tmp_path, capsys)
        assert (code, out) == (2, "") and err.startswith("requirements.json: duplicate key "), err
        assert len(err.splitlines()) == 1
        assert [s for s, _ in texts(tmp_path, "file")] == ["FAIL"]


def test_print_json_null_or_garbage_is_a_fail_and_absent_is_not(tmp_path):
    save(tmp_path, FORM)
    assert [s for s, _ in texts(tmp_path, "layers")] == ["NOTE"] and texts(tmp_path, "print") == []
    for broken in ("null", "{", "[]", "5"):
        (tmp_path / "print.json").write_text(broken)
        assert texts(tmp_path, "print") == [("FAIL", "print.json: not a JSON object (or not valid JSON)")], broken


def test_a_hostile_form_gives_one_line_not_a_traceback(tmp_path, capsys):
    (tmp_path / "requirements.json").write_text("[" * 100000 + "0" + "]" * 100000)
    assert command(tmp_path, capsys)[::2] == (2, "requirements.json: nested too deeply\n")
    (tmp_path / "print.json").write_text("[" * 100000 + "]" * 100000)
    save(tmp_path, FORM)
    assert texts(tmp_path, "print") == [("FAIL", "print.json: not a JSON object (or not valid JSON)")]
    code, out, err = command(save(tmp_path, {**FORM, "bad\nkey\x1b": 1}), capsys)
    assert (code, out) == (2, "") and err == "requirements.json: unknown key bad\\x0akey\\x1b\n"
    save(tmp_path, form(part_materials={"a\nb.stl": "PLA"}), [0, 0, 1])
    assert texts(tmp_path, "part") == [("FAIL", "part_materials a\\x0ab.stl: not a part of this design")]


@pytest.mark.parametrize("changes, why", [({"risks": ["child"]}, "child"), ({"consequence": "high"}, "high"),
                                          ({"risks": ["fire", "mains"], "consequence": "high"}, "fire, mains")])
def test_refusal_stops_the_design(tmp_path, capsys, changes, why):
    line = (f"FAIL req consequence refused ({why}): print-engineer does not design parts whose failure can injure someone, "
            "start a fire, or involve a road vehicle, pressure, mains power, a child or food; use a certified bought part")
    folder = shutil.copytree(AFTER, tmp_path / "after")
    save(folder, form(material="PLA", environment__max_temp_c=25, loads=[], **changes))
    assert command(folder, capsys) == (1, line + "\n", "")          # the refusal only: no CHOOSE lines
    code, out, _ = command(folder, capsys, "check")
    assert code == 1 and line in out.splitlines()
    with pytest.raises(requirements.Refused, match=re.escape(why)):
        requirements.safety_factor(form(**changes))


def test_consequence_sets_the_safety_factor(tmp_path):
    assert requirements.safety_factor(form()) == 2 and requirements.safety_factor(form(consequence="medium")) == 4
    assert texts(save(tmp_path, form(consequence="medium")), "consequence") == [
        ("PASS", "consequence medium: safety factor 4 (INFER: research proposal)")]


def test_the_skill_asks_the_risk_question_before_any_drawing():
    skill = (ROOT / "skills/print-engineer/SKILL.md").read_text(encoding="utf-8")
    draw, req = skill.index("## Draw it"), skill.index("## Requirements")
    section = skill[req:]
    assert "Requirements section below" in skill[draw:req] and skill.index("Draw it in build123d") > skill.index("Requirements section below")
    assert "Before ANY drawing" in section and "every time" in section
    assert all(f"`{r}`" in section for r in requirements.RISKS) and "stop before CAD" in section
    assert all(f"`{k}`" in section for k in requirements.KEYS) and "`injury`" in section and "`road`" in section


def test_the_guide_holds_no_property_value_and_a_valid_example(tmp_path):
    guide = (ROOT / "skills/print-engineer/references/materials.md").read_text(encoding="utf-8")
    assert not re.search(r"\d+(\.\d+)? ?(MPa|C\b|°C)", guide)
    example = json.loads(re.search(r"```json\n(.*?)```", guide, re.S)[1])
    (tmp_path / "requirements.json").write_text(json.dumps(example))
    assert requirements.load(str(tmp_path)) == form(environment__source="user: measured enclosure air")
    assert all(f"`{risk}`" in guide for risk in requirements.RISKS)


@pytest.mark.parametrize("material, temp, status, text", [
    ("PLA", 60, "FAIL", "heat PLA: 60 C is not below 57.6 C (HDT 1.8 MPa, Polymaker PolyLite PLA Pro TDS V5.1)"),
    ("PETG-CF", 60, "PASS", "heat PETG-CF: 60 C is below 68 C (HDT 1.8 MPa, Bambu PETG-CF TDS V2.0)"),
    ("PETG-CF", 68, "FAIL", "heat PETG-CF: 68 C is not below 68 C (HDT 1.8 MPa, Bambu PETG-CF TDS V2.0)"),
    ("ABS", 100, "NOTE", "heat ABS: no sourced HDT; heat under load not proven (Tg 105 C; Prusa annealing blog, HDT not sourced); "
                         "test piece: hang the real load at 100 C for 1 week"),
    ("ABS", 105, "FAIL", "heat ABS: 105 C is not below 105 C (Tg, Prusa annealing blog, HDT not sourced)"),
    ("ABS", 200, "FAIL", "heat ABS: 200 C is not below 105 C (Tg, Prusa annealing blog, HDT not sourced)"),
    ("ABS", 60, "NOTE", "heat ABS: no sourced HDT; heat under load not proven (Tg 105 C; Prusa annealing blog, HDT not sourced); "
                        "test piece: hang the real load at 60 C for 1 week"),
    ("TPU-95A", 60, "NOTE", "heat TPU-95A: no sourced softening temperature; test piece: hang the real load at 60 C for 1 week")])
def test_heat(tmp_path, material, temp, status, text):
    assert texts(save(tmp_path, form(material=material, environment__max_temp_c=temp)), "heat") == [(status, text)]


def test_heat_chooser(tmp_path):
    none = ("NOTE", "choose none: no printed material passes heat: use a bought metal part (research P5)")
    rows = texts(save(tmp_path, form(environment__max_temp_c=200)), "choose", chooser=True)
    assert rows[-1] == none and [s for s, _ in rows[:-1]] == ["FAIL"] * 6 + ["NOTE"]
    rows = texts(save(tmp_path, form()), "choose", chooser=True)
    assert none not in rows and [s for s, _ in rows] == ["FAIL"] + ["PASS"] * 3 + ["NOTE", "PASS", "NOTE"]


def test_environment_and_motion_notes(tmp_path):
    folder = save(tmp_path, form(part_materials={"a.stl": "PLA", "b.stl": "ASA", "c.stl": "PAHT-CF"}, loads="none",
                                 environment__outdoor_sun=True, environment__humid=True, motion__speed_rpm=30))
    assert texts(folder, "uv") == [
        ("NOTE", "uv PAHT-CF: no sourced outdoor data"), ("NOTE", "uv PETG-CF: no sourced outdoor data"),
        ("NOTE", "uv PLA: UV-B 24 h: -5.3% tensile (PMC8659210, snippet, INFER); research P5 picks ASA for outdoor parts")]
    assert texts(folder, "humid") == [
        ("NOTE", "humid PAHT-CF: conditioned strength not sourced for PAHT-CF; SUNLU PA6-CF kept 56% of dry strength "
                 "(CNC Kitchen, one test); test piece: dry vs wet coupon")]
    assert texts(folder, "motion") == [
        ("NOTE", "motor or friction heat: put the measured surface temperature in environment.max_temp_c")]
    assert texts(folder, "loads") == [("NOTE", "no loads declared")]
    assert texts(folder, "creep") == texts(folder, "layers") == []


def test_an_unused_default_material_is_not_judged(tmp_path):
    """The default PLA is hot-failing, but print.json lists only hook.stl, which overrides it."""
    save(tmp_path, form(material="PLA", part_materials={"hook.stl": "PETG-CF"}, environment__max_temp_c=60), [0, 0, 1])
    assert texts(tmp_path, "heat") == [("PASS", "heat PETG-CF: 60 C is below 68 C (HDT 1.8 MPa, Bambu PETG-CF TDS V2.0)")]
    assert [t for _, t in texts(tmp_path, "slicer")] == [
        'slicer: slicing uses the --printer filament, not PETG-CF; give --printer a project made with "Generic PETG-CF @BBL A1" (not automatic yet)']
    (tmp_path / "print.json").write_text(json.dumps({"parts": {"hook.stl": {"up": [0, 0, 1]}, "arm.stl": {}}}))
    assert [s for s, _ in texts(tmp_path, "heat")] == ["PASS", "FAIL"]       # arm.stl has no override: PLA counts


def test_creep_note_names_the_test_piece(tmp_path):
    assert texts(save(tmp_path, form(material="PLA")), "creep") == [
        ("NOTE", "creep: a steady load on a printed part has no sourced safe stress (research W3); test piece: hang the real "
                 "load 1 week at 60 C and measure the sag; creep modulus fell to 56% after 170 h at about 20 C and was still "
                 "falling (Fischbach)")]


@pytest.mark.parametrize("material, consequence, mpa, shown", [
    ("PETG-CF", "low", 0.33 * 59 / 2, "Z 19.47 MPa / SF 2 (0.33 x XY, INFER; Bambu PETG-CF TDS V2.0; "),
    ("PETG-CF", "medium", 0.33 * 59 / 4, "Z 19.47 MPa / SF 4 (0.33 x XY, INFER; Bambu PETG-CF TDS V2.0; "
                                         "TDS Z 38: probable template error (research ST b1))"),
    ("PLA", "low", 0.33 * 35.65 / 2, "Z 11.76 MPa / SF 2 ("),
    ("ASA", "low", 11 / 2, "Z 11 MPa / SF 2 (interlayer adhesion, lower of Prusament ASA TDS and PolyLite ASA TDS V5.1)")])
@pytest.mark.parametrize("up", [[0, 0, 1], [1, 0, 0], None])
def test_layers_allowed_stress_is_the_across_value(tmp_path, material, consequence, mpa, shown, up):
    """The slicer sweep may turn the part, so the row never uses the saved up (it was along for [0,0,1] and +x)."""
    (status, text), = texts(save(tmp_path, form(material=material, consequence=consequence), up), "layers")
    allowed = f"{mpa:.2f}".rstrip("0").rstrip(".")
    assert status == "NOTE" and text.startswith(f"layers hook.stl: 12.3 N, stress axis [1, 0, 0] across layers "
                                                f"(the slicer sweep may turn the part): allowed {allowed} MPa = {shown}"), text
    assert text.endswith("; stress not computed: give the row a \"check\" (references/loads.md); test piece: standing-hook pull")


def test_layers_without_a_usable_direction(tmp_path):
    parts = tmp_path / "print.json"
    save(tmp_path, FORM, [0, 0, 1])
    parts.write_text('{"parts": {"other.stl": {"up": [0, 0, 1]}}}')
    assert texts(tmp_path, "layers") == [("FAIL", "layers hook.stl: not a part of this design")]
    save(tmp_path, form(loads=[{**FORM["loads"][0], "stress_axis": [0, 0, 0]}]), [0, 0, 1])
    assert texts(tmp_path, "layers") == [("FAIL", "layers hook.stl: stress_axis is all 0")]


def test_an_unknown_part_materials_name_fails(tmp_path):
    save(tmp_path, form(part_materials={"hoook.stl": "PLA"}), [0, 0, 1])
    assert texts(tmp_path, "part") == [("FAIL", "part_materials hoook.stl: not a part of this design")]


@pytest.mark.skipif(orca.find() is None, reason="OrcaSlicer not installed")
def test_layers_ignore_the_up_that_orient_wrote(tmp_path, capsys):
    bar = trimesh.creation.box((60, 10, 5))
    bar.apply_translation([30, 5, 2.5])
    bar.export(tmp_path / "hook.stl")
    assert cli.main(["orient", str(tmp_path / "hook.stl"), "--write"]) == 0
    up = json.loads((tmp_path / "print.json").read_text())["parts"]["hook.stl"]["up"]
    code, out, _ = command(save(tmp_path, form(loads=[FORM["loads"][0], {**FORM["loads"][0], "stress_axis": "+z"}])), capsys)
    assert code == 0
    for axis in ([1, 0, 0], [0, 0, 1]):
        assert f"NOTE req layers hook.stl: 12.3 N, stress axis {axis} across layers (the slicer sweep may turn the part): allowed " in out, out


def test_mates_must_name_the_material_of_one_of_their_parts(tmp_path):
    folder = shutil.copytree(AFTER, tmp_path / "after")
    save(folder, form(material="PLA", loads=[]))
    assert texts(folder, "mate") == [
        ("FAIL", "mate pin.stl~base.stl says PETG-CF; requirements.json gives pin.stl PLA and base.stl PLA")]
    save(folder, form(material="PLA", loads=[], environment__max_temp_c=50, part_materials={"pin.stl": "PETG-CF"}))
    rows = requirements.rows(str(folder))       # pin.stl is stock: a material of its own, but never sliced
    assert [r["text"] for r in rows if r["status"] == "FAIL" or r["kind"] == "slicer"] == []
    assert "heat PETG-CF: 50 C is below" in str(rows)
    save(folder, form(material="PETG-CF", loads=[], part_materials={"pin.stl": "PETG-CF"}, environment__max_temp_c=25))
    assert len(texts(folder, "slicer")) == 1    # the printed parts are PETG-CF too


def test_a_snap_mate_material_must_be_the_flexing_part_a(tmp_path):
    save(tmp_path, form(loads=[], part_materials={"clip.stl": "PLA"}))      # default PETG-CF is the socket
    snap = {"a": "clip.stl", "b": "socket.stl", "kind": "snap", "material": "PETG-CF"}
    (tmp_path / "mates.json").write_text(json.dumps([snap, {**snap, "kind": "pin"}]))
    assert texts(tmp_path, "mate") == [
        ("FAIL", "mate clip.stl~socket.stl says PETG-CF; requirements.json gives clip.stl PLA")]


def test_mates_bought_unknown_and_missing_materials(tmp_path):
    save(tmp_path, form(loads=[]))
    (tmp_path / "mates.json").write_text(json.dumps([
        {"a": "bought:servo", "b": "hook.stl", "kind": "slide", "material": "PLA"},
        {"a": "bought:servo", "b": "bought:horn", "kind": "slide", "material": "PLA"},
        {"a": "hook.stl", "b": "arm.stl", "kind": "slide", "material": "WOOD"},
        {"a": "hook.stl", "b": "arm.stl", "kind": "slide"}, 5]))
    first, second = texts(tmp_path, "mate")
    assert first == ("FAIL", "mate bought:servo~hook.stl says PLA; requirements.json gives hook.stl PETG-CF")
    assert second[0] == "FAIL" and second[1].startswith("mate hook.stl~arm.stl says WOOD: no material row; known: PLA, ")
    (tmp_path / "mates.json").write_text("{")
    assert texts(tmp_path, "mate") == []


def test_an_absent_file_changes_nothing_and_a_good_one_is_in_check(tmp_path, capsys):
    folder = shutil.copytree(AFTER, tmp_path / "after")
    assert requirements.rows(str(folder)) == []
    code, before, _ = command(folder, capsys, "check")
    assert code == 0 and " req " not in before
    (folder / "mates.json").write_text((folder / "mates.json").read_text().replace("PETG-CF", "PLA"))
    save(folder, form(material="PLA", environment__max_temp_c=25, loads=[]))
    code, after, _ = command(folder, capsys, "check")
    assert code == 0 and "PASS req heat PLA: 25 C is below 57.6 C" in after and "CHOOSE" not in after
    assert json.loads((folder / "check.json").read_text())["requirements"] == requirements.rows(str(folder))


def _falls_apart(tmp_path, print_parts):
    import shutil
    shutil.copytree("examples/falls-apart/after", tmp_path, dirs_exist_ok=True)
    (tmp_path / "print.json").write_text(json.dumps({"parts": {p: {} for p in print_parts}}))
    req = form(material="PLA", part_materials={"base.stl": "PETG-CF"}, loads="none", environment__max_temp_c=60)
    return save(tmp_path, req)


def test_a_part_missing_from_print_json_still_gets_the_default_material(tmp_path):
    folder = _falls_apart(tmp_path, ["base.stl"])      # part.stl and the stock pin.stl use the PLA default
    assert ("FAIL", "heat PLA: 60 C is not below 57.6 C (HDT 1.8 MPa, Polymaker PolyLite PLA Pro TDS V5.1)") in texts(folder, "heat")


def test_a_stock_part_on_the_default_material_is_judged(tmp_path):
    folder = _falls_apart(tmp_path, ["base.stl", "part.stl"])
    req = form(material="PLA", part_materials={"base.stl": "PETG-CF", "part.stl": "PETG-CF"}, loads="none", environment__max_temp_c=60)
    save(tmp_path, req)
    assert [s for s, t in texts(folder, "heat") if "PLA" in t] == ["FAIL"]


def test_a_part_only_mates_json_names_is_judged(tmp_path):
    # print-in-place: no assembly.json; mates.json joins base.stl and arm.stl, print.json lists only base.stl
    (tmp_path / "mates.json").write_text(json.dumps([{"a": "base.stl", "b": "arm.stl", "kind": "pin", "material": "PETG-CF"}]))
    (tmp_path / "print.json").write_text(json.dumps({"parts": {"base.stl": {}}}))
    save(tmp_path, form(material="PLA", part_materials={"base.stl": "PETG-CF"}, loads="none", environment__max_temp_c=60))
    assert [s for s, t in texts(tmp_path, "heat") if "PLA" in t] == ["FAIL"]


def test_an_unknown_part_materials_name_fails_without_print_json(tmp_path):
    import shutil
    shutil.copytree("examples/falls-apart/after", tmp_path, dirs_exist_ok=True)
    (tmp_path / "print.json").unlink(missing_ok=True)
    save(tmp_path, form(material="PETG-CF", part_materials={"prat.stl": "PLA"}, loads="none", environment__max_temp_c=60))
    assert ("FAIL", "part_materials prat.stl: not a part of this design") in texts(tmp_path, "part")
