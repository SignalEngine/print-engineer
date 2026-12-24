import pathlib
import shutil

import pytest

from print_engineer import design, look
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
