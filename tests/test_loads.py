"""Load checks (loads.py): published oracles, mutations that must turn them red, honest test-piece NOTEs, the snap switch, the schema."""
import ast
import copy
import json
import math
import types
from pathlib import Path

import pytest

from print_engineer import hold, loads, materials, requirements, strength

LOADS_PY = Path(loads.__file__)


def O1(m):
    assert round(m.snap_thickness(0.02, 19, 2.4, "tapered"), 2) == 3.28
    f = m.snap_force(9.5, 3.28, 1815, 0.02, 19)
    assert round(f, 1) == 32.5
    assert round(m.ramp_factor(0.6, 30), 1) == 1.8
    assert round(32.5 * 1.8, 1) == 58.5
    assert abs(f * m.ramp_factor(0.6, 30) - 58.5) / 58.5 < 0.005


def O2(m):
    assert round(m.bending_stress(32.5, 19, 9.5, 3.28), 1) == 36.3 == round(1815 * 0.02, 1)


def O3(m):
    assert round(m.snap_strain(1.2, 1.5, 20, "constant") * 100, 3) == 0.675


def O4(m):
    assert round(m.ramp_factor(0.3, 30), 2) == 1.06
    assert round(5 * m.ramp_factor(0.3, 30), 1) == 5.3


def O5(m):
    for d, t, force, shear, bearing in ((3, 6, 50, 3.5, 2.8), (4, 6, 120, 4.8, 5.0), (3, 4, 200, 14.1, 16.7)):
        assert round(m.pin_shear(force, d), 1) == shear
        assert round(m.pin_bearing(force, d, t), 1) == bearing


def O6(m):
    pcr = m.euler_load(29000, 16.7, "pinned-pinned", 96)
    assert round(pcr, 1) == 518.6
    assert round(min(pcr, 50 * 8.84)) == 442


def O7(m):
    assert m.ROARK_RECT == {1.0: (0.208, 0.141), 1.5: (0.231, 0.196), 2.0: (0.246, 0.229)}
    assert round(m.torsion_rect(2000, 10, 10), 1) == 9.6
    assert round(m.torsion_round(2000, 10), 1) == 10.2
    assert round(m.torsion_round(4800, 5), 1) == 195.6


def O8(m):
    assert abs(m.lewis_load(38.1, 3.175, 0.296, 69, 3.2) - 1620) / 1620 <= 0.001


def O9(m):
    p, v, x = m.pv(20, 3, 6, 60)
    assert (round(p, 2), round(v, 4), round(x, 4)) == (1.11, 0.0094, 0.0105)
    p, v, x = m.pv(400, 20, 20, 100)
    assert (round(p, 3), round(v, 4), round(x, 3)) == (1.0, 0.1047, 0.105)


ORACLES = (O1, O2, O3, O4, O5, O6, O7, O8, O9)


@pytest.mark.parametrize("oracle", ORACLES, ids=lambda f: f.__name__)
def test_oracle(oracle):
    oracle(loads)


def test_oracle_rows():
    assert loads.table_errors(loads.rows()) == []
    values = {(r["kind"], r["material"], (r["at"] or {}).get("wd")): r["value"] for r in loads.rows()}
    assert [values[("pin-bearing", "PLA", w)] for w in (3, 6, 9, 12)] == [60, 107, 143, 184]
    assert [values[("pin-bearing", "ABS", w)] for w in (3, 6, 9, 12)] == [61, 117, 154, 189]
    assert (values[("yield-strain", "PETG", None)], values[("yield-strain", "ASA", None)],
            values[("modulus", "PETG", None)], values[("pv-limit", "iglidur-G", None)]) == (3.5, 3.4, 1700, 0.42)


def test_oracle_rows_positive_control():
    rows = copy.deepcopy(loads.rows())
    rows[0]["source"] = ""
    rows.append(copy.deepcopy(rows[1]))
    errors = loads.table_errors(rows)
    assert any("blank" in e for e in errors) and any("duplicate" in e for e in errors)


MUTATIONS = [  # (old text, new text, the oracle that must go red)
    ("l ** 2 / y", "l / y", O1), ('"tapered": 1.09', '"tapered": 1.0', O1), ("b * h ** 2 * es", "b * h ** 3 * es", O1),
    ("(1 - mu * t)", "(1 + mu * t)", O1), ("6 * force * length", "4 * force * length", O2),
    ("(2 * math.pi * d ** 2 / 4)", "(math.pi * d ** 2 / 4)", O5), ("force / (d * t)", "force / (2 * d * t)", O5),
    ("math.pi ** 2 * e * i", "math.pi * e * i", O6), ("16 * t / (math.pi", "32 * t / (math.pi", O7),
    ("1.0: (0.208, 0.141)", "1.0: (0.141, 0.208)", O7),
    ("(KV_CONSTANT + v) / KV_CONSTANT", "KV_CONSTANT / (KV_CONSTANT + v)", O8),
    ("rpm / 60000", "rpm / 6000", O9), ('"constant": 2 / 3', '"constant": 0.5', O3)]


def fresh(text):
    m = types.ModuleType("loads_mutated")
    m.__file__ = str(LOADS_PY)
    exec(compile(text, str(LOADS_PY), "exec"), m.__dict__)
    return m


def test_mutation_unmutated_passes():
    for oracle in ORACLES:
        oracle(fresh(LOADS_PY.read_text()))


@pytest.mark.parametrize("old,new,oracle", MUTATIONS, ids=[m[0] for m in MUTATIONS])
def test_mutation(old, new, oracle):
    text = LOADS_PY.read_text()
    assert text.count(old) == 1, old
    with pytest.raises(AssertionError):
        oracle(fresh(text.replace(old, new)))


# ---- honesty: requirements.rows ------------------------------------------------------------------------
def req(rows, material="PETG", consequence="low"):
    return {"consequence": consequence, "if_it_breaks": "a clip lets go", "risks": [], "material": material, "part_materials": {},
            "environment": {"max_temp_c": 30, "outdoor_sun": False, "humid": False, "source": "user"},
            "motion": {"torque_nm": "none", "speed_rpm": "none", "travel_mm": "none", "cycles": "none", "source": ""},
            "loads": rows}


def judged(tmp_path, rows, **kw):
    (tmp_path / "requirements.json").write_text(json.dumps(req(rows, **kw)))
    return [(r["status"], r["text"]) for r in requirements.rows(str(tmp_path)) if r["kind"] in ("load", "layers")]


def printed(tmp_path, infill=100):
    (tmp_path / "print.json").write_text(json.dumps({"parts": {"p.stl": {"up": [0, 0, 1], "infill": infill}}}))


def one(tmp_path, row, **kw):
    out = judged(tmp_path, [{"part": "p.stl", "source": "user: drawing", **row}], **kw)
    return out[0]


SNAP = {"check": "snap", "length_mm": 20, "thickness_mm": 1.5, "deflection_mm": 1.0, "repeated": False, "shape": "constant"}
PIN = {"check": "pin", "pin_d_mm": 4, "wall_mm": 6, "width_mm": 24, "edge_mm": 12, "force_n": 120, "pin": "steel"}
COUPON = {"allowable": 30, "allowable_source": "my strip 2026-12-18"}


def test_honesty_snap(tmp_path):
    status, text = one(tmp_path, {**SNAP, "layers": "along"})
    assert status == "PASS" and "computed" in text and "Prusament PETG V0 TDS" in text and "https" not in text
    for material, layers in (("PLA", "along"), ("PETG", "across")):
        status, text = one(tmp_path, {**SNAP, "layers": layers}, material=material)
        assert status == "NOTE" and "test piece required: snap strip" in text
    assert one(tmp_path, {**SNAP, "layers": "along", "deflection_mm": 8})[0] == "FAIL"


def test_honesty_pin(tmp_path):
    assert "pin coupon" in one(tmp_path, PIN)[1] and one(tmp_path, PIN)[0] == "NOTE"
    printed(tmp_path)
    status, text = one(tmp_path, PIN, material="PLA")
    assert status == "PASS" and "allowed 53.5 MPa" in text and "steel pin shear" in text and "below" not in text
    assert "below the W/D 6, e/D 3 guide (MDPI)" in one(tmp_path, {**PIN, "width_mm": 16, "edge_mm": 6}, material="PLA")[1]
    assert one(tmp_path, {**PIN, "pin": "printed"}, material="PLA")[0] == "NOTE"
    assert "pin coupon" in one(tmp_path, {**PIN, "width_mm": 8, "edge_mm": 4}, material="PLA")[1]


def test_honesty_other_checks(tmp_path):
    strut = {"check": "buckling", "length_mm": 100, "end": "pinned-pinned", "section": "rect", "force_n": 50, "width_mm": 10, "thickness_mm": 4}
    assert "compression test of the real strut" in one(tmp_path, strut, material="PLA")[1]
    status, text = one(tmp_path, {**strut, "layers": "along"})
    assert status in ("PASS", "FAIL") and "computed" in text and "fails by buckling" in text
    assert "fails by yield (crush)" in one(tmp_path, {**strut, "layers": "along", "length_mm": 10})[1]
    tors = {"check": "torsion", "torque_nm": 2, "section": "rect", "width_mm": 10, "thickness_mm": 10}
    assert "torque coupon" in one(tmp_path, tors)[1]
    assert "D-flat" in one(tmp_path, {"check": "torsion", "torque_nm": 2, "section": "d-flat", "d_mm": 5})[1]
    assert "torque coupon" in one(tmp_path, {**tors, "width_mm": 12, "thickness_mm": 10})[1]
    assert "your coupon" in one(tmp_path, {**tors, **COUPON})[1]
    gear = {"check": "gear", "teeth": 20, "module_mm": 2, "face_mm": 8, "torque_nm": 0.5, "rpm": 60}
    assert "gear tooth break coupon" in one(tmp_path, gear)[1] and "tooth root stress in MPa" in one(tmp_path, gear)[1]
    assert "your coupon" in one(tmp_path, {**gear, **COUPON, "lewis_y": 0.3, "lewis_y_source": "Shigley table 14-2"})[1]
    bush = {"check": "bush", "bore_mm": 20, "length_mm": 20, "force_n": 400, "rpm": 100}
    assert "wear coupon" in one(tmp_path, {**bush, "bush": "printed"})[1]
    assert one(tmp_path, {**bush, "bush": "iglidur-G"})[0] == "PASS"
    status, text = one(tmp_path, {"check": "creep", "force_n": 10})
    assert status == "NOTE" and "hang test required" in text and " at 30 C" in text
    assert loads.judge({"part": "p", "check": "creep", "force_n": 10}, "PETG", 2, None)[1].count(" at ") == 0
    assert "your coupon" in one(tmp_path, {"check": "beam", "length_mm": 20, "width_mm": 10, "thickness_mm": 3, "force_n": 5, **COUPON})[1]


def test_honesty_layers_along_is_a_claim(tmp_path):
    out = judged(tmp_path, [{"part": "p.stl", "source": "u", "check": "creep", "force_n": 1, "layers": "along"}])
    assert any("layers along is your claim" in t for _, t in out)


def test_honesty_every_computed_text_has_a_source(tmp_path):
    printed(tmp_path)
    texts = [one(tmp_path, r, material="PLA")[1] for r in (PIN, {**SNAP, **COUPON})]
    texts.append(one(tmp_path, {"check": "beam", "length_mm": 20, "width_mm": 10, "thickness_mm": 3, "force_n": 5})[1])
    for t in texts:
        assert "computed" in t and "(" in t and (" (F" in t or "your coupon" in t), t


def literals(source):
    return {n.value for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Constant) and type(n.value) in (int, float)}


def test_honesty_no_table_number_is_copied_into_the_code():
    values = {r["value"] for r in loads.rows()}
    assert not values & literals(LOADS_PY.read_text())
    assert values & literals(LOADS_PY.read_text() + "\nX = 107\n")      # positive control


# ---- snap mates ------------------------------------------------------------------------------------------
def mate(**changes):
    return {"a": "cap.stl", "b": "plate.stl", "kind": "snap", "feature": "cantilever", "length_mm": 20, "thickness_mm": 1.5,
            "width_mm": 10, "material": "PETG", "layers": "along", "repeated": False, "deflection_mm": 1.0, "force_n": None, **changes}


def test_snap_mate_petg_along_is_computed_and_the_cap_holds():
    ok, text = hold.snap(mate())
    assert ok and "computed" in text and "yield strain x 0.7" in text
    assert hold.snap(mate(deflection_mm=8))[0] is False
    assert hold.snap(mate(repeated=True))[1].count("x 0.6") == 1


def test_snap_mate_pla_keeps_its_verdict_and_adds_the_note():
    pla = mate(material="PLA")
    old = strength.check(pla)
    ok, text = hold.snap(pla)
    assert ok == old[0] and text.startswith(old[1]) and "test piece required: snap strip" in text
    over = mate(material="PLA", deflection_mm=5)
    assert hold.snap(over)[0] is False and strength.check(over)[0] is False      # positive control: still FAILs


def test_snap_mate_coupon_and_validation():
    ok, text = hold.snap(mate(material="PLA", allowable_pct=2, allowable_source="my strip"))
    assert ok and "your coupon: my strip" in text
    for bad in ({"allowable_pct": 2}, {"allowable_pct": 2, "allowable_source": ""}, {"allowable_pct": -1, "allowable_source": "x"}):
        with pytest.raises(ValueError):
            hold.snap(mate(material="PLA", **bad))


def test_snap_mate_proven_parts_pass():
    for p in strength.PROVEN_SNAPS:
        ok, text = hold.snap(mate(material=p["material"], layers=p["layers"], length_mm=p["length_mm"], thickness_mm=p["thickness_mm"],
                                   deflection_mm=p["deflection_mm"]))
        assert ok and text.startswith("proven by "), text


def test_snap_mate_force_path_needs_the_safety_factor():
    force = mate(deflection_mm=None, force_n=2)
    ok, text = hold.snap(force)
    assert not ok and "needs requirements.json" in text
    ok, text = hold.snap(force, 2)
    assert ok and "bending" in text and "SF 2" in text and "(F5)" in text


# ---- schema ------------------------------------------------------------------------------------------------
VALID = {
    "snap": SNAP, "beam": {"check": "beam", "length_mm": 20, "width_mm": 10, "thickness_mm": 3, "force_n": 5}, "pin": PIN,
    "buckling": {"check": "buckling", "length_mm": 100, "end": "pinned-pinned", "section": "rect", "force_n": 50, "width_mm": 10, "thickness_mm": 4},
    "torsion": {"check": "torsion", "torque_nm": 2, "section": "round", "d_mm": 5},
    "gear": {"check": "gear", "teeth": 20, "module_mm": 2, "face_mm": 8, "torque_nm": 0.5, "rpm": 60},
    "bush": {"check": "bush", "bore_mm": 20, "length_mm": 20, "force_n": 400, "rpm": 100, "bush": "iglidur-G"},
    "creep": {"check": "creep", "force_n": 10}}


def loaded(tmp_path, row):
    (tmp_path / "requirements.json").write_text(json.dumps(req([row])))
    return requirements.load(str(tmp_path))


@pytest.mark.parametrize("kind", VALID)
def test_schema_valid_row_loads_and_each_dropped_key_is_named(tmp_path, kind):
    row = {"part": "p.stl", "source": "user", **VALID[kind]}
    assert loaded(tmp_path, row)["loads"] == [row]
    for key in set(row) - {"check"}:       # without "check" a row is an old-form row
        with pytest.raises(ValueError, match=rf"loads\[0\]\.{key} missing"):
            loaded(tmp_path, {k: v for k, v in row.items() if k != key})


def test_schema_enums_numbers_and_extras(tmp_path):
    row = {"part": "p.stl", "source": "user", **VALID["snap"]}
    for bad, match in (({"check": "wobble"}, "check must be one of"), ({"shape": "round"}, "shape must be one of"),
                       ({"layers": "up"}, "layers must be one of"), ({"repeated": "no"}, "repeated must be true or false"),
                       ({"length_mm": 0}, "length_mm must be a number above 0"), ({"colour": "red"}, "unknown key loads\\[0\\]\\.colour"),
                       ({"allowable": 3}, "snap: coupon needs both allowable and allowable_source")):
        with pytest.raises(ValueError, match=match):
            loaded(tmp_path, {**row, **bad})
    with pytest.raises(ValueError, match="section must be rect"):
        loaded(tmp_path, {"part": "p", "source": "u", **{**VALID["buckling"], "section": "round"}})


def test_schema_old_rows_load_as_before(tmp_path):
    old = {"part": "hook.stl", "force_n": 12.3, "stress_axis": "+x", "source": "user"}
    assert loaded(tmp_path, old)["loads"] == [old]
    (_, text), = judged(tmp_path, [old])
    assert text.endswith('give the row a "check" (references/loads.md); test piece: standing-hook pull')


# ---- review round 1 ----------------------------------------------------------------------------------------
def refused(tmp_path, row, match):
    with pytest.raises(ValueError, match=match):
        loaded(tmp_path, {"part": "p.stl", "source": "u", **row})


def test_r1_mate_coupon_beats_a_proven_part():
    p = strength.PROVEN_SNAPS[0]
    keep = dict(material=p["material"], layers=p["layers"], length_mm=p["length_mm"], thickness_mm=p["thickness_mm"], deflection_mm=p["deflection_mm"])
    assert hold.snap(mate(**keep))[0] is True        # positive control
    ok, text = hold.snap(mate(**keep, allowable_pct=0.5, allowable_source="failed strip"))
    assert ok is False and "your coupon: failed strip" in text
    assert hold.snap(mate(**keep, allowable_pct=50, allowable_source="strip"))[0] is True


def test_r1_bush_and_printed_pin_coupons(tmp_path):
    bush = {"check": "bush", "bore_mm": 20, "length_mm": 20, "force_n": 400, "rpm": 100, "bush": "iglidur-G"}
    for kind in ("iglidur-G", "printed"):
        status, text = one(tmp_path, {**bush, "bush": kind, "allowable": 0.05, "allowable_source": "measured failure"})
        assert status == "FAIL" and "your coupon: measured failure" in text, (kind, text)
        assert one(tmp_path, {**bush, "bush": kind, "allowable": 5, "allowable_source": "wear test"})[0] == "PASS"
    printed(tmp_path)
    for pin in ("printed", "steel"):
        row = {**PIN, "pin": pin}
        assert one(tmp_path, {**row, "allowable": 0.05, "allowable_source": "measured failure"}, material="PLA")[0] == "FAIL"
        status, text = one(tmp_path, {**row, "allowable": 1000, "allowable_source": "pin coupon"}, material="PLA")
        assert status == "PASS" and "your coupon: pin coupon" in text
    assert one(tmp_path, {**PIN, "pin": "printed"}, material="PLA")[0] == "NOTE"      # no coupon: still a test piece


def test_r1_coupon_where_no_formula_is_refused(tmp_path):
    tors = {"check": "torsion", "torque_nm": 2, "section": "rect", "width_mm": 12, "thickness_mm": 10, **COUPON}
    refused(tmp_path, tors, "torsion: allowable cannot be used here: torsion rect .* has no formula here, so a coupon cannot be judged")
    refused(tmp_path, {"check": "torsion", "torque_nm": 2, "section": "d-flat", "d_mm": 5, **COUPON}, "torsion: allowable cannot be used here")
    refused(tmp_path, {"check": "creep", "force_n": 10, **COUPON}, "creep: allowable cannot be used here")
    loaded(tmp_path, {"part": "p.stl", "source": "u", **{**tors, "width_mm": 10}})       # a/b 1: a coupon is fine
    for bad in ({"allowable_source": "x"}, {"allowable": 3, "allowable_source": " "}, {"allowable": 3, "allowable_source": 5}):
        refused(tmp_path, {**VALID["beam"], **bad}, "beam: coupon needs both allowable and allowable_source")
    with pytest.raises(ValueError, match="allowable_pct cannot be used here"):
        hold.snap(mate(deflection_mm=None, force_n=2, allowable_pct=2, allowable_source="x"), 2)
    with pytest.raises(ValueError, match="coupon needs both allowable_pct and allowable_source"):
        hold.snap(mate(allowable_pct=2, allowable_source=""))


def test_r1_gear_coupon_is_stress_in_mpa(tmp_path):
    gear = {**VALID["gear"], "lewis_y": 0.3, "lewis_y_source": "gear table"}
    assert "tooth root stress in MPa" in Path(loads.__file__).parent.joinpath("..", "skills", "print-engineer", "references", "loads.md").read_text()
    # 80 MPa root stress, SF 2 -> 40 MPa x 8 x 2 x 0.3 / V = 188 N (the old doc let a user enter a failing load of 80 N here)
    assert "allowed 188" in one(tmp_path, {**gear, "torque_nm": 2, "allowable": 80, "allowable_source": "root stress"})[1]


@pytest.mark.parametrize("bad", ([], {}, ["snap"], None, 3))
def test_r1_enum_values_of_any_type_are_one_line_errors(tmp_path, bad):
    for key, base in (("check", VALID["snap"]), ("section", VALID["torsion"]), ("shape", VALID["snap"]), ("layers", VALID["snap"]),
                      ("pin", PIN), ("bush", VALID["bush"]), ("end", VALID["buckling"])):
        row = {"part": "p.stl", "source": "u", **base, key: bad}
        (tmp_path / "requirements.json").write_text(json.dumps(req([row])))
        found = requirements.rows(str(tmp_path))
        assert found[0]["status"] == "FAIL" and found[0]["kind"] == "file" and "\n" not in found[0]["text"], (key, found)
        assert requirements.mate_factor(str(tmp_path)) is None
    for key in ("shape", "material"):
        if bad is not None:
            with pytest.raises(ValueError):
                hold.snap(mate(**{key: bad}))


def test_r1_overflow_is_a_fail_never_a_pass(tmp_path):
    bush = {"check": "bush", "bore_mm": 1e200, "length_mm": 1e200, "force_n": 1e300, "rpm": 1e100, "bush": "iglidur-G"}
    beam = {"check": "beam", "length_mm": 20, "width_mm": 10, "thickness_mm": 3, "force_n": 5, "layers": "along"}
    for row in (bush, {**beam, "thickness_mm": 1e-200}, {**beam, "thickness_mm": 1e200}, {**beam, "force_n": 1e-300, "length_mm": 1e-300},
                {**VALID["gear"], "module_mm": 1e200, "teeth": 10 ** 200, "lewis_y": 0.3, "lewis_y_source": "t", **COUPON}):
        status, text = one(tmp_path, row)
        assert status == "FAIL" and "numbers too large to judge" in text, (row, text)
    ok, text = hold.snap(mate(length_mm=1e200))
    assert ok is False and "numbers too large to judge" in text
    assert hold.snap(mate(length_mm=1e-200, thickness_mm=1e200))[0] is False
    assert one(tmp_path, beam)[0] in ("PASS", "FAIL") and "too large" not in one(tmp_path, beam)[1]     # positive control


def test_r1_teeth_are_whole_numbers(tmp_path):
    gear = {**VALID["gear"], "lewis_y": 0.3, "lewis_y_source": "t", **COUPON}
    refused(tmp_path, {**gear, "teeth": 3.5}, "teeth must be a whole number")
    refused(tmp_path, {**gear, "teeth": 0}, "teeth")
    loaded(tmp_path, {"part": "p.stl", "source": "u", **gear})


def test_r1_pin_strengths_need_the_specimen_infill(tmp_path):
    big = {**PIN, "force_n": 1200}
    status, text = one(tmp_path, big, material="PLA")        # no print.json: the part's infill is unknown
    assert status == "NOTE" and "100% infill" in text and "pin coupon" in text
    printed(tmp_path, 0)
    assert one(tmp_path, big, material="PLA")[0] == "NOTE"
    printed(tmp_path, 100)
    assert one(tmp_path, big, material="PLA")[0] == "PASS"       # positive control: the specimen's own infill judges
    assert "double shear assumed" in one(tmp_path, PIN, material="PLA")[1]
    rows_ = [dict(r) for r in loads.rows()]
    for r in rows_:
        if r["kind"] == "pin-bearing":
            r["source"] = r["source"].replace("100% infill, ", "")
    old = loads.rows
    loads.rows = lambda: rows_
    try:
        printed(tmp_path, 0)
        assert "your print settings not compared" in one(tmp_path, PIN, material="PLA")[1]
    finally:
        loads.rows = old


def test_r2_pin_specimen_uses_the_exported_infill(tmp_path):
    big = {**PIN, "force_n": 1200}
    printed(tmp_path, 15)       # declared 15%, saved winner 100%: export or a fresh sweep may print either, so no strength
    sweep = lambda rows: (tmp_path / "sweep.json").write_text(json.dumps({"printer": "x", "parts": {"p.stl": {"winner": 0, "rows": rows}}}))
    sweep([{"status": "PASS", "up": [0, 0, 1], "supports": "none", "infill": 100}])
    assert one(tmp_path, big, material="PLA")[0] == "NOTE"
    printed(tmp_path, 100)
    assert one(tmp_path, big, material="PLA")[0] == "PASS"       # positive control: both say 100%
    printed(tmp_path, 15)
    sweep([{"status": "PASS", "up": [0, 0, 1], "supports": "none", "infill": 15}])
    assert one(tmp_path, big, material="PLA")[0] == "NOTE"
    printed(tmp_path, 100)      # the failing input of review r2: declared 100%, exported 15%
    assert one(tmp_path, big, material="PLA")[0] == "NOTE"
    (tmp_path / "sweep.json").write_text("{not json")
    assert one(tmp_path, big, material="PLA")[0] == "NOTE"       # unreadable sweep: infill unknown, test piece


def test_r2_printed_pin_coupon_does_not_say_steel(tmp_path):
    status, text = one(tmp_path, {**PIN, "pin": "printed", **COUPON}, material="PLA")
    assert status in ("PASS", "FAIL") and "steel" not in text, text
    assert "steel pin shear" in one(tmp_path, {**PIN, **COUPON}, material="PLA")[1]     # positive control


def test_r1_coupon_source_cannot_forge_a_line():
    ok, text = hold.snap(mate(material="PLA", allowable_pct=2, allowable_source="strip\nFAIL forged\x1b[2J"))
    assert "\n" not in text and "\x1b" not in text and "\\x1b" in text


def test_r1_check_prints_one_line_per_status(capsys):
    from print_engineer import check
    check._say("PASS x (strip\nFAIL forged\x1b[2J)")
    out = capsys.readouterr().out
    assert out.count("\n") == 1 and "\x1b" not in out


def test_r1_a_snap_material_with_no_numbers_is_a_fail_line():
    ok, text = hold.snap(mate(material="ABS"))
    assert ok is False and text == "ABS: no strength numbers for a snap; give allowable_pct + allowable_source from a snap strip"
    assert hold.snap(mate(material="ABS", allowable_pct=2, allowable_source="strip"))[0] is True       # the coupon closes it


def test_r3_malformed_sweep_row_is_a_note_not_a_crash(tmp_path):
    printed(tmp_path, 100)
    for rows in (["x"], "abc", [None], [{"status": "PASS"}]):
        (tmp_path / "sweep.json").write_text(json.dumps({"parts": {"p.stl": {"winner": 0, "rows": rows}}}))
        assert one(tmp_path, {**PIN, "force_n": 1200}, material="PLA")[0] == "NOTE", rows
