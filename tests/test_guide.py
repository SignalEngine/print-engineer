"""Assembly guide: the insert paths and the text come from the data; the example guides are committed and current."""
import json
import shutil
from pathlib import Path

import pytest
import trimesh

from print_engineer import cli, guide

ROOT = Path(__file__).resolve().parents[1]
DRAWER = ROOT / "examples" / "drawer-rattle" / "after"
PIN = ROOT / "examples" / "falls-apart" / "after"
needs_renderer = pytest.mark.skipif(not (shutil.which("f3d") and shutil.which("ffmpeg")), reason="f3d or ffmpeg not installed")


def moves(plan):
    return [[(p["part"], p["move"]) for p in step["parts"]] for step in plan]


def test_drawer_steps_in_order_with_their_paths():
    assert moves(guide.plan(str(DRAWER))) == [
        [("torso.stl", "+z")],
        [("foot_r.stl", "+z"), ("foot_l.stl", "+z")],
        [("lid_r0.stl", "+z"), ("lid_r1.stl", "+z"), ("lid_l0.stl", "+z"), ("lid_l1.stl", "+z")],
        [("drawer.stl", "-y")]]       # its motion axis, reversed


def test_a_motion_part_starts_at_the_end_of_its_travel():
    drawer = guide.plan(str(DRAWER))[3]["parts"][0]
    assert drawer["start"] == (0, 31.8, 0)


def test_pin_goes_in_from_above():
    assert moves(guide.plan(str(PIN))) == [[("base.stl", "-z")], [("pin.stl", "-z")], [("part.stl", "-z")]]


def test_glue_is_listed_at_the_step_that_completes_the_pair():
    text = guide.markdown(guide.plan(str(DRAWER)))
    first, second, third, fourth = text.split("\n## Step ")[1:]
    assert "glue" not in first and "glue" not in fourth
    assert "glue: torso.stl to foot_r.stl" in second and "glue: torso.stl to foot_l.stl" in second
    assert "glue: foot_r.stl to lid_r0.stl" in third and "glue: foot_l.stl to lid_l1.stl" in third
    assert "Turn the assembly so that its +z side faces down." in first
    assert "faces down" not in fourth


def blocks(tmp_path, step_extra=None, join=None, kind="glue", down="-z"):
    """A base, then a block set on top of it."""
    box = trimesh.creation.box((10, 10, 10))
    box.export(tmp_path / "a.stl")
    box.apply_translation((0, 0, 10.15))
    box.export(tmp_path / "b.stl")
    (tmp_path / "mates.json").write_text(json.dumps([{"a": "a.stl", "b": "b.stl", "kind": kind, "material": "PLA"}]))
    steps = [{"add": ["a.stl"], "down": down}, {"add": ["b.stl"], **(step_extra or {})}]
    (tmp_path / "assembly.json").write_text(json.dumps({"steps": steps, "fixed": ["a.stl"]}))
    if join:
        (tmp_path / "print-engineer.json").write_text(json.dumps({"join": join}))
    return str(tmp_path)


def test_written_and_automatic_entries(tmp_path):
    extra = {"tools": ["clamp"], "consumables": ["tape"], "note": "Hold for one minute."}
    step = guide.plan(blocks(tmp_path, extra, join="insert", kind="snap"))[1]
    assert step["tools"] == ["clamp", "soldering iron + insert tip"] and step["consumables"] == ["tape"]
    assert step["notes"] == ["Hold for one minute.", "press until it clicks"]
    text = guide.markdown(guide.plan(str(tmp_path)))
    assert "Tools: clamp, soldering iron + insert tip" in text and "Consumables: tape" in text


def test_a_moving_fit_is_not_an_insert_joint(tmp_path):
    assert guide.plan(blocks(tmp_path, join="insert", kind="slide"))[1]["tools"] == []


def test_several_exits_take_the_one_along_down(tmp_path):
    first = guide.plan(blocks(tmp_path, down="+x"))[0]["parts"][0]      # nothing is there yet: every way is free
    assert first["move"] == "+x" and first["start"][0] < 0


def test_a_part_with_no_way_in_is_said_so(tmp_path):
    cube = trimesh.creation.box((10, 10, 10))
    shell = trimesh.creation.box((20, 20, 20)).difference(trimesh.creation.box((11, 11, 11)))
    shell.export(tmp_path / "shell.stl")
    cube.export(tmp_path / "cube.stl")
    (tmp_path / "mates.json").write_text("[]")
    (tmp_path / "assembly.json").write_text(json.dumps(
        {"steps": [{"add": ["shell.stl"], "down": "-z"}, {"add": ["cube.stl"]}], "fixed": ["shell.stl"]}))
    plan = guide.plan(str(tmp_path))
    assert plan[1]["parts"][0]["move"] is None and plan[1]["parts"][0]["start"] == (0, 0, 0)
    assert "cube.stl: no way in at step 2" in guide.markdown(plan)


def test_a_bad_step_entry_exits_2(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(guide.shutil, "which", lambda name: "/somewhere/" + name)
    assert cli.main(["guide", blocks(tmp_path, {"tools": "clamp"})]) == 2
    assert "tools" in capsys.readouterr().err


@pytest.mark.parametrize("missing", ["f3d", "ffmpeg"])
def test_a_missing_program_exits_2(missing, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(guide.shutil, "which", lambda name: None if name == missing else "/somewhere/" + name)
    assert cli.main(["guide", blocks(tmp_path)]) == 2
    assert f"{missing} not found" in capsys.readouterr().err
    assert not (tmp_path / "guide").exists()


@pytest.mark.parametrize("folder", [DRAWER, PIN])
def test_the_committed_guide_is_current(folder):
    out = folder / "guide"
    plan = guide.plan(str(folder))
    assert (out / "guide.md").read_text(encoding="utf-8") == guide.markdown(plan)
    for number in range(1, len(plan) + 1):
        assert (out / f"step-{number}.png").stat().st_size > 2000
    assert (out / "assembly.gif").stat().st_size < 3_000_000 and (out / "assembly.mp4").stat().st_size < 3_000_000


@needs_renderer
def test_guide_writes_the_pictures_and_the_animation(tmp_path, capsys):
    path = blocks(tmp_path)
    assert cli.main(["guide", path]) == 0
    assert sorted(p.name for p in (tmp_path / "guide").iterdir()) == [
        "assembly.gif", "assembly.mp4", "guide.md", "step-1.png", "step-2.png"]
