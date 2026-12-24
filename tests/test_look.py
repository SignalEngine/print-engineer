import pathlib
import shutil
import subprocess

import pytest
import trimesh

from print_engineer import design, look, render
from print_engineer.cli import main

needs_renderer = pytest.mark.skipif(not (shutil.which("f3d") and shutil.which("ffmpeg")), reason="f3d or ffmpeg not installed")
AFTER = pathlib.Path(__file__).resolve().parents[1] / "examples" / "falls-apart" / "after"


class Block:
    def __init__(self, volume):
        self.volume = volume

    def __sub__(self, tool):
        return Block(self.volume - tool.volume)


def test_cut_takes_each_tool_off_and_names_the_one_that_missed():
    assert design.cut(Block(100), Block(10), Block(20)).volume == 70
    with pytest.raises(ValueError, match="cut 2 removed nothing"):
        design.cut(Block(100), Block(10), Block(0))


def test_cut_works_with_a_volume_call():
    class Solid(Block):
        def __init__(self, v):
            self.v = v
            self.volume = lambda: self.v

        def __sub__(self, tool):
            return Solid(self.v - tool.v)

    assert design.cut(Solid(5), Solid(1)).v == 4


@needs_renderer
def test_look_writes_the_sheet_and_one_line_per_tile(tmp_path, capsys):
    folder = tmp_path / "d"
    shutil.copytree(AFTER, folder)
    assert main(["look", str(folder)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "LOOK row 1 column 1: the assembly from -x -y above"
    assert lines[4] == "LOOK row 2 column 1: base.stl from -x -y above"
    assert len(lines) == 8 and (folder / "look.png").stat().st_size > 1000


@needs_renderer
def test_a_failed_tile_leaves_no_look_png(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "d"
    shutil.copytree(AFTER, folder)
    (folder / "look.png").write_bytes(b"old")

    def boom(*a, **k):
        raise RuntimeError("f3d failed: no display")

    monkeypatch.setattr(look.render, "picture", boom)
    assert look.main(str(folder)) == 2
    assert not (folder / "look.png").exists()
    assert capsys.readouterr().err == "look not drawn: RuntimeError: f3d failed: no display\n"


@pytest.mark.parametrize("version, names", [
    ("F3D 2.2.1\n\nVersion: 2.2.1", ("--dry-run", "--bg-color")),
    ("F3D 3.1.0\n", ("--no-config", "--background-color")),
    ("F3D 10.0.0\n", ("--no-config", "--background-color")),
    ("no version here", ("--dry-run", "--bg-color")),
])
def test_f3d_3_gets_its_new_option_names(tmp_path, version, names):
    """f3d 3 (Debian 13) refuses the names f3d 2 (Ubuntu 24.04) knows."""
    fake = tmp_path / "f3d"
    fake.write_text(f"#!/bin/sh\ncat <<'E'\n{version}\nE\n")
    fake.chmod(0o755)
    assert render._names(str(fake)) == names


def test_the_virtual_screen_stays_up_between_f3d_s_two_connections(tmp_path, monkeypatch):
    seen = []

    def run(command, **_):
        seen.append(command)
        (tmp_path / "a.png").write_bytes(b"x")
        return subprocess.CompletedProcess(command, 0, "F3D 3.1.0", "")

    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.setattr(render.sys, "platform", "linux")
    monkeypatch.setattr(render.shutil, "which", lambda name: name)
    monkeypatch.setattr(render.subprocess, "run", run)
    render.picture([(trimesh.creation.box((1, 1, 1)), render.GREY)], str(tmp_path / "a.png"))
    assert seen[-1][:4] == ["xvfb-run", "-a", "-s", "-screen 0 1280x1024x24 -noreset"]


def test_a_missing_viewer_program_is_not_an_error(tmp_path, monkeypatch, capsys):
    from print_engineer import view
    monkeypatch.delenv("CAD_BIN", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(view.check, "input_error", lambda folder: None)
    monkeypatch.setattr(view, "glb", lambda folder, path: None)
    assert view.main(str(tmp_path)) == 0
    assert "the cad viewer is not installed" in capsys.readouterr().out
    monkeypatch.setenv("CAD_BIN", "no-such-viewer")            # asked for by name: still an error
    assert view.main(str(tmp_path)) == 2
    monkeypatch.setattr(view, "link", lambda path: 1 / 0)       # a viewer that breaks still is
    assert view.main(str(tmp_path)) == 2
