"""The mechanism chooser: `print-engineer choose` and references/mechanisms.json."""
import copy
import json
import re
import shutil
from pathlib import Path

import pytest

from print_engineer import cli, mechanisms, requirements

# A5 of the build plan: the row ids in order, their labels and ranges. A change to the table must change this list.
IDS = ["press-fit-lip", "captive-housing", "split-block", "retainer-plate", "printed-bearing", "iglidur-printed", "igus-bush", "needle-roller", "steel-pin-hole", "cantilever-snap", "tapered-snap", "snap-often", "annular-torsional", "bump-detent", "living-hinge", "flexure-pivot", "bistable", "leaf-spring", "compression-spring", "tpu-bumper", "rubber-band", "bayonet", "magnet-latch", "ball-catch", "toggle-latch", "ratchet-pawl", "slide-lock", "quick-release-pin", "rod-pivot", "pip-barrel-hinge", "snap-in-hinge", "friction-hinge", "spur-gear", "helical", "herringbone", "gt2-belt", "set-screw-round", "d-bore", "printed-shaft", "clamp-collar", "planetary-1", "cpg", "planetary-2", "wolfrom", "cycloidal", "strain-wave", "lead-screw", "belt-linear", "slider-crank", "cam-follower", "crank-rocker", "double-rocker", "toggle", "geneva", "swing-idler", "inline-tensioner", "eccentric-spacer", "eccentric-cam-clamp", "rim-tpu-tyre", "airless-tpu", "e-clip", "printed-cap", "track-links", "plain-lip", "tpu-gasket", "o-ring-groove", "dense-walls", "epoxy-coat", "vapour-smoothing", "cable-gland", "pcb-standoff", "lid-lugs", "vent-louvre", "light-pipe", "button-cap", "port-cutout", "bend-radius", "strain-relief", "twist-not-bend", "groove-guide", "insert-screw", "nylon-nut", "thread-locker", "split-clamp", "butt-glue", "pins-glue", "dovetail-interlock", "bolted-flange", "split-line"]
LABELS = {"press-fit-lip": "anecdote", "captive-housing": "KNOW", "split-block": "KNOW", "retainer-plate": "KNOW snippet", "printed-bearing": "KNOW snippet", "iglidur-printed": "KNOW", "igus-bush": "KNOW-src", "needle-roller": "KNOW snippet", "steel-pin-hole": "anecdote", "cantilever-snap": "KNOW", "tapered-snap": "KNOW", "snap-often": "KNOW", "annular-torsional": "KNOW", "bump-detent": "KNOW", "living-hinge": "KNOW", "flexure-pivot": "KNOW", "bistable": "KNOW", "leaf-spring": "KNOW", "compression-spring": "KNOW", "tpu-bumper": "KNOW snippet", "rubber-band": "KNOW snippet", "bayonet": "KNOW snippet", "magnet-latch": "KNOW", "ball-catch": "VENDOR", "toggle-latch": "KNOW snippet", "ratchet-pawl": "KNOW", "slide-lock": "KNOW snippet", "quick-release-pin": "KNOW", "rod-pivot": "KNOW snippet", "pip-barrel-hinge": "VENDOR", "snap-in-hinge": "KNOW snippet", "friction-hinge": "KNOW snippet", "spur-gear": "KNOW-src", "helical": "KNOW-src", "herringbone": "KNOW-src", "gt2-belt": "anecdote", "set-screw-round": "KNOW snippet", "d-bore": "anecdote", "printed-shaft": "KNOW", "clamp-collar": "KNOW", "planetary-1": "KNOW-src", "cpg": "KNOW-src", "planetary-2": "KNOW-src", "wolfrom": "KNOW-src", "cycloidal": "INFER", "strain-wave": "anecdote", "lead-screw": "VENDOR", "belt-linear": "anecdote", "slider-crank": "KNOW", "cam-follower": "KNOW snippet", "crank-rocker": "KNOW", "double-rocker": "KNOW", "toggle": "INFER", "geneva": "KNOW", "swing-idler": "KNOW snippet", "inline-tensioner": "KNOW", "eccentric-spacer": "VENDOR", "eccentric-cam-clamp": "anecdote", "rim-tpu-tyre": "anecdote", "airless-tpu": "anecdote", "e-clip": "KNOW", "printed-cap": "KNOW", "track-links": "KNOW", "plain-lip": "KNOW", "tpu-gasket": "KNOW", "o-ring-groove": "anecdote", "dense-walls": "KNOW", "epoxy-coat": "anecdote", "vapour-smoothing": "anecdote", "cable-gland": "anecdote", "pcb-standoff": "anecdote", "lid-lugs": "KNOW", "vent-louvre": "VENDOR", "light-pipe": "anecdote", "button-cap": "anecdote", "port-cutout": "INFER", "bend-radius": "KNOW", "strain-relief": "KNOW", "twist-not-bend": "KNOW", "groove-guide": "KNOW", "insert-screw": "KNOW snippet", "nylon-nut": "KNOW", "thread-locker": "KNOW", "split-clamp": "KNOW snippet", "butt-glue": "KNOW", "pins-glue": "KNOW", "dovetail-interlock": "KNOW snippet", "bolted-flange": "KNOW", "split-line": "VENDOR"}
RANGES = {"living-hinge": {"cycles": [0, 857]}, "flexure-pivot": {"rotation_deg": [0, 6]}, "magnet-latch": {"load_n": [1, 10]}, "ball-catch": {"load_n": [1, 20]}, "spur-gear": {"ratio": [0, 5]}, "gt2-belt": {"ratio": [2, 5]}, "planetary-1": {"ratio": [3, 7.2]}, "cpg": {"ratio": [7.2, 15]}, "planetary-2": {"ratio": [15, 32]}, "wolfrom": {"ratio": [4, 60]}, "cycloidal": {"ratio": [10, None]}, "eccentric-spacer": {"travel_mm": [0, 1.5]}}
LIMITS = {"iglidur-printed": {"max_temp_c": [None, 65]}}
FORM = {
    "consequence": "low", "if_it_breaks": "the spool drops onto the printer bed", "risks": [],
    "material": "PETG-CF", "part_materials": {},
    "environment": {"max_temp_c": 50, "outdoor_sun": False, "humid": False, "source": "user: enclosure air 50 C"},
    "motion": {"torque_nm": "none", "speed_rpm": "none", "travel_mm": "none", "cycles": "none", "source": "user"},
    "loads": "none"}


def choose(capsys, *args):
    capsys.readouterr()
    code = cli.main(["choose", *args])
    out, err = capsys.readouterr()
    return code, out, err


def ranks(out):
    return [l.split()[2].rstrip(":") for l in out.splitlines() if l.startswith("RANK ")]


def folder(tmp_path, **changes):
    req = copy.deepcopy(FORM)
    req.update(changes)
    (tmp_path / "requirements.json").write_text(json.dumps(req))
    return str(tmp_path)


def test_rows_are_the_plan():
    rows = mechanisms.ROWS
    assert [r["id"] for r in rows] == IDS
    assert {r["id"]: r["label"] for r in rows} == LABELS
    assert {r["id"]: r["ranges"] for r in rows if r["ranges"]} == RANGES
    assert {r["id"]: r["limits"] for r in rows if r["limits"]} == LIMITS
    assert mechanisms.table_errors(mechanisms.DATA) == []
    assert len(mechanisms.NO_SOURCE) == 19


def test_rows_every_row_has_a_source_a_failure_and_no_private_text():
    for r in mechanisms.ROWS:
        assert r["source"] and r["failure_mode"] and r["test_piece"] and r["use_when"], r["id"]
        assert "feedback-petgcf" not in json.dumps(r) and "repo memory" not in json.dumps(r), r["id"]
        assert "http" in r["source"] or r["id"] == "iglidur-printed", r["id"]


def test_rows_control_three_planted_errors_are_found():
    data = copy.deepcopy(mechanisms.DATA)
    data["rows"][0]["source"] = ""
    data["rows"][2]["id"] = data["rows"][1]["id"]
    data["rows"][3]["ranges"] = {"ratio": [9, 3]}
    assert len(mechanisms.table_errors(data)) == 3


@pytest.mark.parametrize("key", ["problems", "ranges", "limits", "wants", "avoid_when", "requires", "library_part"])
def test_rows_missing_rank_inputs_are_reported(key):
    data = copy.deepcopy(mechanisms.DATA)
    del data["rows"][0][key]
    assert any("press-fit-lip: missing key " + key == e for e in mechanisms.table_errors(data))


@pytest.mark.parametrize("change, text", [
    (lambda r: r.update(label="KNOWN"), "label"), (lambda r: r.update(problems=["nope"]), "problem"),
    (lambda r: r.update(wants=["nope"]), "need word"), (lambda r: r["ranges"].update(volts=[1, 2]), "number name"),
    (lambda r: r.update(library_part="nope"), "library_part"), (lambda r: r.update(source="no link"), "no link")])
def test_rows_table_errors_name_each_kind(change, text):
    data = copy.deepcopy(mechanisms.DATA)
    change(data["rows"][0])
    assert any(text in e for e in mechanisms.table_errors(data))


def test_rows_back_reference_rows_carry_a_link():
    for r in mechanisms.ROWS:
        if " -> http" in r["source"]:
            assert re.search(r"-> https?://\S+$", r["source"]), r["id"]


# G3: five problems from real builds, --consequence low
def test_real_a_rack_and_pinion_is_listed_unranked(capsys):
    code, out, _ = choose(capsys, "--problem", "convert-motion", "--consequence", "low")
    assert code == 0 and ranks(out)[0] == "lead-screw" and "NO-SOURCE rack and pinion" in out
    assert "RANK 1 lead-screw" in out
    code, out, _ = choose(capsys, "--problem", "rotate-continuous", "--consequence", "low")
    assert ranks(out)[0] == "spur-gear"


def test_real_b_tracked_drive(capsys):
    code, out, _ = choose(capsys, "--problem", "rotate-continuous", "--ratio", "2", "--torque-nm", "0.06",
                          "--speed-rpm", "45", "--consequence", "low")
    assert code == 0 and ranks(out)[:2] == ["spur-gear", "gt2-belt"]
    assert "ratio=2 (flag) torque_nm=0.06 (flag) speed_rpm=45 (flag)" in out
    assert [l for l in out.splitlines() if l.startswith("SECOND gt2-belt wins")][0].count("far-shafts") >= 1
    _, out, _ = choose(capsys, "--problem", "roll-on-ground", "--need", "tracked", "--consequence", "low")
    assert ranks(out)[0] == "track-links"


def test_real_c_hinged_lid(capsys):
    code, out, _ = choose(capsys, "--problem", "rotate-limited", "--rotation-deg", "110", "--consequence", "low")
    assert code == 0 and ranks(out)[0] == "rod-pivot" and "  part pin" in out
    assert "OUT flexure-pivot: rotation_deg 110 outside [0, 6]" in out
    assert "OUT living-hinge: needs all of: no-assembly" in out


def test_real_d_diff_housing_from_a_folder(tmp_path, capsys):
    code, out, _ = choose(capsys, folder(tmp_path), "--problem", "hold-bearing", "--need", "service")
    assert code == 0 and ranks(out)[0] == "split-block" and re.search(r"^RANK 1 split-block: .* - score 1 - ", out, re.M)
    assert "max_temp_c=50 (file)" in out
    assert "OUT press-fit-lip: avoid when: service" in out and "OUT captive-housing: avoid when: service" in out


def test_real_e_ratchet_head(capsys):
    _, out, _ = choose(capsys, "--problem", "lock-open-close", "--need", "one-way", "--consequence", "low")
    assert ranks(out)[0] == "ratchet-pawl"


@pytest.mark.parametrize("row, word", [("split-block", "service"), ("ratchet-pawl", "one-way")])
def test_real_control_a_row_without_its_want_loses(capsys, monkeypatch, row, word):
    rows = copy.deepcopy(mechanisms.ROWS)
    for r in rows:
        if r["id"] == row:
            r["wants"] = [w for w in r["wants"] if w != word]
    problem = "hold-bearing" if row == "split-block" else "lock-open-close"
    ranked, _, _ = mechanisms.rank(problem, {}, [word], rows)
    assert ranked[0]["id"] != row or ranked[0]["score"] == 0     # split-block still leads by research order, with score 0


def top(ratio, *needs):
    ranked, out, _ = mechanisms.rank("reduce-speed", {"ratio": ratio}, list(needs))
    return (ranked[0]["id"] if ranked else None), {r["id"]: why for r, why in out}


def test_cycloid_only_with_compact_and_shock_above_ten():
    first, out = top(8, "compact", "shock")
    assert first == "cpg" and out["cycloidal"] == "ratio 8 outside [10, -]"
    first, out = top(20)
    assert first == "planetary-2" and out["cycloidal"] == "needs all of: compact, shock"
    assert top(20, "compact", "shock")[0] == "cycloidal"
    assert top(20, "compact", "shock", "efficiency")[1]["cycloidal"] == "avoid when: efficiency"
    assert top(20, "compact", "shock", "low-backlash")[1]["cycloidal"] == "avoid when: low-backlash"
    assert top(20, "compact", "shock", "no-bought-parts")[1]["cycloidal"] == "avoid when: no-bought-parts"
    assert [top(r, "x")[0] for r in (5, 6, 45)] == ["spur-gear", "planetary-1", "wolfrom"]
    assert top(5)[0] == "spur-gear" and top(6)[0] == "planetary-1" and top(45)[0] == "wolfrom"
    for tenths in range(10, 100):
        assert top(tenths / 10, "compact", "shock")[0] != "cycloidal", tenths


def test_cycloid_control_a_low_lo_turns_it_red():
    rows = copy.deepcopy(mechanisms.ROWS)
    next(r for r in rows if r["id"] == "cycloidal")["ranges"]["ratio"][0] = 5
    ranked, _, _ = mechanisms.rank("reduce-speed", {"ratio": 8}, ["compact", "shock"], rows)
    assert ranked[0]["id"] == "cycloidal"


def test_refusal_text_is_the_requirements_text(tmp_path):
    f = folder(tmp_path, risks=["child"])
    row = next(r for r in requirements.rows(f) if r["kind"] == "consequence")
    assert row["text"] == mechanisms.REFUSED.format("child")


@pytest.mark.parametrize("changes", [{"risks": ["child"]}, {"consequence": "high"}])
def test_refusal_from_a_folder(tmp_path, capsys, changes):
    code, out, _ = choose(capsys, folder(tmp_path, **changes), "--problem", "seal")
    assert code == 1 and out.splitlines()[0].startswith("REFUSED") and len(out.splitlines()) == 1 and "RANK" not in out


def test_refusal_by_flag_and_its_control(capsys):
    code, out, _ = choose(capsys, "--problem", "seal", "--consequence", "high")
    assert code == 1 and out.startswith("REFUSED") and "RANK" not in out
    code, out, _ = choose(capsys, "--problem", "seal", "--consequence", "low", "--risk", "food")
    assert code == 1 and out.startswith("REFUSED")
    code, out, _ = choose(capsys, "--problem", "seal", "--consequence", "low")
    assert code == 0 and "RANK 1" in out


def test_refusal_precedes_bad_number_and_unknown_need(tmp_path, capsys):
    code, out, _ = choose(capsys, folder(tmp_path, risks=["child"]), "--problem", "seal", "--ratio", "0")
    assert code == 1 and out.startswith("REFUSED")
    code, out, _ = choose(capsys, "--problem", "seal", "--consequence", "high", "--need", "bogus", "--ratio", "0")
    assert code == 1 and out.startswith("REFUSED")


@pytest.mark.parametrize("args, text", [
    (["--problem", "seal"], "--consequence"), (["--problem", "seal", "--consequence", "low", "--need", "bogus"], "unknown need bogus"),
    (["--problem", "seal", "--consequence", "low", "--ratio", "-1"], "ratio must be a number over 0"),
    (["--problem", "seal", "--consequence", "low", "--ratio", "0"], "ratio must be a number over 0"),
    (["--problem", "seal", "--consequence", "low", "--ratio", "nan"], "ratio must be a number over 0"),
    (["--problem", "seal", "--consequence", "low", "--ratio", "inf"], "ratio must be a number over 0"),
    (["--problem", "seal", "--consequence", "low", "--max-temp-c", "nan"], "numbers must be finite"),
    (["--problem", "seal", "--consequence", "low", "--max-temp-c=-inf"], "numbers must be finite"),
    (["--problem", "seal", "--consequence", "low", "--load-n", "-1"], "finite and 0 or more")])
def test_input_problems_exit_2(capsys, args, text):
    code, out, err = choose(capsys, *args)
    assert code == 2 and text in err and out == ""


def test_input_a_folder_problems(tmp_path, capsys):
    code, _, err = choose(capsys, str(tmp_path), "--problem", "seal")
    assert code == 2 and "requirements.json: missing" in err
    code, _, err = choose(capsys, str(tmp_path / "nope"), "--problem", "seal")
    assert code == 2 and "not a folder" in err
    code, _, err = choose(capsys, folder(tmp_path), "--problem", "seal", "--consequence", "low")
    assert code == 2 and "not both" in err
    (tmp_path / "requirements.json").write_text("{")
    code, _, err = choose(capsys, str(tmp_path), "--problem", "seal")
    assert code == 2 and "not valid JSON" in err and len(err.splitlines()) == 1


def test_input_a_flag_overrides_the_file(tmp_path, capsys):
    _, out, _ = choose(capsys, folder(tmp_path), "--problem", "hold-bearing", "--max-temp-c", "70")
    assert "max_temp_c=70 (flag)" in out and "OUT iglidur-printed: max_temp_c 70 outside [-, 65]" in out


def test_ask_and_second(capsys):
    _, out, _ = choose(capsys, "--problem", "reduce-speed", "--consequence", "low")
    lines = out.splitlines()
    assert "ASK ratio: the pick changes with it" in lines
    assert lines.index("ASK ratio: the pick changes with it") < min(i for i, l in enumerate(lines) if l.startswith("RANK 1"))
    _, out, _ = choose(capsys, "--problem", "reduce-speed", "--ratio", "8", "--consequence", "low")
    assert "ASK" not in out
    _, out, _ = choose(capsys, "--problem", "route-cable", "--consequence", "low")
    assert "SECOND strain-relief: ranked lower by research order only" in out


def test_second_one_candidate_prints_no_line(capsys):
    _, out, _ = choose(capsys, "--problem", "clamp-to-object", "--consequence", "low")
    assert "SECOND" not in out and ranks(out) == ["split-clamp"]


def second_line(capsys, *args):
    _, out, _ = choose(capsys, "--consequence", "low", *args)
    return [l for l in out.splitlines() if l.startswith("SECOND")], out


def apply_and_rank(capsys, args, extra):
    _, out, _ = choose(capsys, "--consequence", "low", *args, *extra)
    return ranks(out)


# every counterfactual in a SECOND line is applied and the table ranked again
@pytest.mark.parametrize("args", [
    ["--problem", "reduce-speed", "--ratio", "8"], ["--problem", "rotate-continuous", "--need", "quiet"],
    ["--problem", "rotate-continuous"], ["--problem", "reduce-speed", "--ratio", "5", "--need", "no-bought-parts"],
    ["--problem", "hold-bearing", "--need", "wear-rated"], ["--problem", "adjust", "--travel-mm", "40"],
    ["--problem", "lock-open-close", "--need", "often", "--need", "round"]])
def test_second_every_clause_is_applied_and_flips(capsys, args):
    lines, out = second_line(capsys, *args)
    first, runner = ranks(out)[:2]
    assert len(lines) == 1 and lines[0].startswith(f"SECOND {runner}")
    if " wins if " not in lines[0]:
        assert "research order only" in lines[0] or "scored" in lines[0]
        return
    for clause in lines[0].split(" wins if ")[1].split("; or "):
        if clause.startswith("you also need: "):
            extra = ["--need", clause.split(": ")[1]]
        elif " is over " in clause or " is under " in clause:
            key, rest = clause.split(" is ")
            word, bound = rest.split()
            val = str(float(bound) + (1 if word == "over" else -1))
            extra = ["--" + key.replace("_", "-"), val]
        else:
            key, val = clause.split("=")
            extra = ["--" + key.replace("_", "-"), val]
        got = apply_and_rank(capsys, args, extra)
        assert got and got[0] == runner, (clause, got)


def test_second_old_false_advice_is_gone(capsys):
    lines, _ = second_line(capsys, "--problem", "reduce-speed", "--ratio", "8")
    assert "outside" not in lines[0]
    lines, _ = second_line(capsys, "--problem", "rotate-continuous", "--need", "quiet")
    assert "more-load" not in lines[0]
    lines, _ = second_line(capsys, "--problem", "rotate-continuous")
    assert "far-shafts" not in lines[0]
    lines, _ = second_line(capsys, "--problem", "adjust", "--travel-mm", "40")
    assert "belt-tension" not in lines[0]
    lines, _ = second_line(capsys, "--problem", "reduce-speed", "--ratio", "5", "--need", "no-bought-parts")
    assert "no single number" not in lines[0] and "ratio=" in lines[0]
    lines, out = second_line(capsys, "--problem", "hold-bearing", "--need", "wear-rated")
    assert "ASK max_temp_c" in out and lines == ["SECOND igus-bush wins if max_temp_c is over 65"]


def test_second_numeric_probe_without_user_value_and_rank_one(capsys):
    lines, _ = second_line(capsys, "--problem", "rotate-continuous", "--need", "more-load", "--need", "no-thrust-bearing")
    assert any("ratio=2" in clause or "ratio=5" in clause for clause in lines[0].split("wins if ")[-1].split("; or "))


def test_generic_pivot_flags_the_narrow_flexure_range_as_unchecked(capsys):
    # no rotation given: the flexure may lead, but its RANK line must say the 0-6 degree range is unchecked
    code = cli.main(["choose", "--problem", "rotate-limited", "--consequence", "low"])
    out = capsys.readouterr().out
    rank1 = next(l for l in out.splitlines() if l.startswith("RANK 1 "))
    assert code == 0 and "ASK rotation_deg" in out and "(unchecked: rotation_deg" in rank1


def test_second_a_lower_score_is_not_research_order(capsys):
    lines, _ = second_line(capsys, "--problem", "lock-open-close", "--need", "often", "--need", "round")
    assert "research order" not in lines[0] and "scored 1 vs 2" in lines[0] and "bayonet matched" in lines[0]
    lines, _ = second_line(capsys, "--problem", "rotate-continuous", "--need", "quiet", "--need", "no-thrust-bearing")
    # a probe inside spur-gear's own ratio range now makes it RANK 1, so SECOND names it
    assert lines == ["SECOND spur-gear wins if ratio=5"]
    assert mechanisms.rank("rotate-continuous", {"ratio": 5}, ["quiet", "no-thrust-bearing"])[0][0]["id"] == "spur-gear"


def test_second_one_candidate_returns_nothing():
    assert mechanisms.second("clamp-to-object", {}, []) == []


def test_ask_a_limit_without_its_number(capsys):
    _, out, _ = choose(capsys, "--problem", "hold-bearing", "--need", "wear-rated", "--consequence", "low")
    lines = out.splitlines()
    assert lines.count("ASK max_temp_c: the pick changes with it") == 1
    assert lines.index("ASK max_temp_c: the pick changes with it") < min(i for i, l in enumerate(lines) if l.startswith("RANK 1"))
    assert [l for l in lines if l.startswith("RANK") and "iglidur-printed" in l][0].endswith("(unchecked: max_temp_c)")
    _, out, _ = choose(capsys, "--problem", "hold-bearing", "--need", "wear-rated", "--consequence", "low", "--max-temp-c", "20")
    assert "ASK" not in out and "unchecked" not in out


def test_ask_is_once_per_key_across_rows(capsys):
    _, out, _ = choose(capsys, "--problem", "hold-bearing", "--consequence", "low")
    assert out.count("ASK max_temp_c") == 1


def test_number_domains(capsys):
    code, out, _ = choose(capsys, "--problem", "hold-bearing", "--max-temp-c", "-5", "--consequence", "low")
    assert code == 0 and "max_temp_c=-5 (flag)" in out
    code, _, err = choose(capsys, "--problem", "reduce-speed", "--ratio", "0", "--consequence", "low")
    assert code == 2 and "over 0" in err


def test_error_text_is_one_clean_line(capsys, tmp_path):
    code, _, err = choose(capsys, "--problem", "seal", "--consequence", "low", "--need", "bad\nRANK 1 invented\x1b[31m")
    assert code == 2 and len(err.splitlines()) == 1 and "\x1b" not in err and "\\x1b" in err
    code, _, err = choose(capsys, str(tmp_path / "bad\nsecond"), "--problem", "seal")
    assert code == 2 and len(err.splitlines()) == 1


# rows whose construction needs a bought part, tagged by hand from each row's parts/use_when text
BOUGHT_IDS = {"split-clamp", "split-block", "retainer-plate", "set-screw-round", "d-bore", "clamp-collar", "swing-idler",
              "pcb-standoff", "button-cap", "strain-relief", "bolted-flange", "butt-glue", "pins-glue", "inline-tensioner"}
BOUGHT_BEFORE = {"ball-catch", "belt-linear", "cable-gland", "compression-spring", "cycloidal", "e-clip", "eccentric-spacer",
                 "epoxy-coat", "gt2-belt", "igus-bush", "insert-screw", "magnet-latch", "needle-roller", "nylon-nut",
                 "o-ring-groove", "press-fit-lip", "rod-pivot", "rubber-band", "steel-pin-hole", "strain-wave",
                 "thread-locker", "track-links"}


def test_no_bought_parts_tags_are_the_list():
    tagged = {r["id"] for r in mechanisms.ROWS if "no-bought-parts" in r["avoid_when"]}
    assert BOUGHT_IDS <= tagged and tagged == BOUGHT_IDS | BOUGHT_BEFORE


@pytest.mark.parametrize("row", sorted(BOUGHT_IDS))
def test_no_bought_parts_drops_each_hardware_row(row):
    r = next(x for x in mechanisms.ROWS if x["id"] == row)
    for problem in r["problems"]:
        ranked, out, _ = mechanisms.rank(problem, {}, list(r["requires"]) + ["no-bought-parts"])
        assert row not in [x["id"] for x in ranked]


def test_no_bought_parts_split_clamp_is_not_ranked(capsys):
    code, out, _ = choose(capsys, "--problem", "clamp-to-object", "--need", "no-bought-parts", "--consequence", "low")
    assert "RANK" not in out and "OUT split-clamp: avoid when: no-bought-parts" in out


def test_pin_text_names_the_measured_pin():
    for rid in ("steel-pin-hole", "rod-pivot"):
        r = next(x for x in mechanisms.ROWS if x["id"] == rid)
        assert "1.75 mm filament pin turns in a 2.3 mm hole, seized in 2.0" in r["source"] and "PETG-CF" in r["source"], rid
        m = re.search(r"pin \+ ([\d.]+) to ([\d.]+) mm \(diametral\)", r["test_piece"])
        assert m and float(m[1]) <= 2.3 - 1.75 <= float(m[2]), rid
        assert "2.0 pin" not in json.dumps(r)


def test_changelog_counts_equal_the_data():
    text = (Path(__file__).parent.parent / "CHANGELOG.md").read_text(encoding="utf-8")
    unreleased = text.split("\n## ")[1]
    m = re.search(r"(\d+) rows \((\d+) with a link, (\d+) cites a named igus data sheet\), (\d+) problem groups, (\d+) no-source", unreleased)
    assert m
    rows = mechanisms.ROWS
    assert [int(x) for x in m.groups()] == [len(rows), sum("http" in r["source"] for r in rows),
                                            sum("http" not in r["source"] for r in rows),
                                            len({p for r in rows for p in r["problems"]}), len(mechanisms.NO_SOURCE)]


def test_none_fits_exits_1(capsys):
    code, out, _ = choose(capsys, "--problem", "reduce-speed", "--ratio", "200", "--need", "no-bought-parts", "--consequence", "low")
    assert code == 1 and "NONE: no sourced row fits" in out


def test_the_row_file_is_shipped_as_package_data():
    assert (Path(mechanisms.__file__).parent / "references" / "mechanisms.json").is_file()


def _picks(problem, needs, **nums):
    return [r["id"] for r in mechanisms.rank(problem, nums, needs)[0]]


def test_r3_every_bound_clause_is_proven_by_a_rerank(capsys):
    for problem, needs in (("reduce-speed", ["low-backlash"]), ("lock-open-close", ["quiet"]), ("lock-open-close", ["tool-free"]),
                           ("rotate-continuous", ["low-backlash"]), ("rotate-continuous", ["efficiency"])):
        line = mechanisms.second(problem, {}, needs)
        if not line or " wins if " not in line[0]:
            continue
        runner = line[0].split()[1]
        for clause in line[0].split(" wins if ")[1].split("; or "):
            m = re.fullmatch(r"(\w+) is (over|under) (-?[\d.e+]+)", clause)
            if m:
                key, word, bound = m.group(1), m.group(2), float(m.group(3))
                probe = bound + 1 if word == "over" else (bound - 1 if key == "max_temp_c" else bound / 2)
                assert _picks(problem, needs, **{key: probe})[0] == runner, (problem, needs, clause)
            else:
                key, value = clause.split("=") if "=" in clause else (None, None)
                if key:
                    assert float(value) > 0 or key != "ratio", clause       # never a value the CLI rejects
                    assert _picks(problem, needs, **{key: float(value)})[0] == runner, (problem, needs, clause)
    assert "ratio is over 5" not in mechanisms.second("reduce-speed", {}, ["low-backlash"])[0]   # review r3 false clause


def test_r3_risk_without_consequence_is_refused(capsys):
    code = cli.main(["choose", "--problem", "seal", "--risk", "child"])
    assert code == 1 and capsys.readouterr().out.startswith("REFUSED")
    assert cli.main(["choose", "--problem", "seal"]) == 2       # positive control: neither given is still an input error
