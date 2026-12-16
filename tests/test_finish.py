import os
import sys
from types import SimpleNamespace

import pytest

from print_engineer import finish


@pytest.fixture(autouse=True)
def _no_around(monkeypatch):
    """These tests are about the stages; tests/test_around.py covers the around check."""
    monkeypatch.setattr(finish.around, "error", lambda folder: None)


STAGES = ("check", "look", "printable", "slice-sweep", "export", "guide", "view")


def test_runs_stages_in_order_with_only_allowed_flags_and_check_environment(tmp_path, monkeypatch, capsys):
    (tmp_path / "assembly.json").touch()
    calls = []

    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(finish.subprocess, "run", run)
    monkeypatch.setenv("ENG_VIEW", "yes")

    assert finish.run(str(tmp_path), printer="Prusa MK4", orca="/opt/orca") == 0

    assert [call[0][6] for call in calls] == list(STAGES)
    for stage, (argv, kwargs) in zip(STAGES, calls):
        assert argv[:6] == [sys.executable, "-I", "-B", "-c", finish.CHILD, finish.PACKAGE_ROOT]
        assert argv[6] == stage
        assert argv[-2:] == ["--", str(tmp_path)]
        if stage in ("printable", "slice-sweep", "export"):
            assert argv[7:-2] == ["--printer=Prusa MK4", "--orca=/opt/orca"]
        else:
            assert argv[7:-2] == []
        if stage == "check":
            assert kwargs["env"]["ENG_VIEW"] == "0"
            assert kwargs["env"] is not os.environ
        else:
            assert "env" not in kwargs
    assert capsys.readouterr().out == "".join(f"finish: {stage}\n" for stage in STAGES) + "finish: done\n" + f"LOOK: open {tmp_path / 'look.png'}\nName only features you can see in it.\n"


@pytest.mark.parametrize("failed_stage", STAGES)
def test_stops_immediately_at_first_failed_stage(tmp_path, monkeypatch, capsys, failed_stage):
    (tmp_path / "assembly.json").touch()
    calls = []

    def run(argv, **kwargs):
        calls.append(argv[6])
        return SimpleNamespace(returncode=1 if argv[6] == failed_stage else 0)

    monkeypatch.setattr(finish.subprocess, "run", run)
    assert finish.run(str(tmp_path)) == 1
    assert calls == list(STAGES[: STAGES.index(failed_stage) + 1])
    output = capsys.readouterr()
    assert output.out.endswith(f"finish: {failed_stage}\n")
    assert output.err == f"finish: {failed_stage} stopped (exit 1)\n"


@pytest.mark.parametrize("returncode, expected", [(2, 2), (7, 2), (-9, 1)])
def test_maps_child_statuses_per_contract(tmp_path, monkeypatch, capsys, returncode, expected):
    monkeypatch.setattr(finish.subprocess, "run", lambda *_a, **_kw: SimpleNamespace(returncode=returncode))
    assert finish.run(str(tmp_path)) == expected
    assert capsys.readouterr().err == f"finish: check stopped (exit {returncode})\n"


def test_maps_launch_error_to_setup_error(tmp_path, monkeypatch, capsys):
    def fail(*_args, **_kwargs):
        raise OSError("missing runner")

    monkeypatch.setattr(finish.subprocess, "run", fail)
    assert finish.run(str(tmp_path)) == 2
    assert capsys.readouterr().err == "finish: check stopped (exit 2): missing runner\n"


def test_maps_parent_interrupt_to_130(tmp_path, monkeypatch, capsys):
    def interrupt(*_args, **_kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(finish.subprocess, "run", interrupt)
    assert finish.run(str(tmp_path)) == 130
    assert capsys.readouterr().err == "finish: check stopped (exit 130)\n"


def test_cli_accepts_export_style_printer_and_orca_options(tmp_path, monkeypatch, capsys):
    from print_engineer import cli

    monkeypatch.setenv("ORCA_SLICER", os.environ.get("ORCA_SLICER", ""))
    seen = []
    monkeypatch.setattr(finish, "run", lambda folder, printer=None, orca=None: seen.append((folder, printer, orca)) or 0)
    assert cli.main(["finish", str(tmp_path), "--printer", "Prusa MK4", "--orca", "/opt/orca"]) == 0
    assert seen == [(str(tmp_path), "Prusa MK4", "/opt/orca")]
    assert capsys.readouterr().out == ""


def test_skill_and_readme_document_repair_cap_and_finish_contract():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    skill = (root / "skills/print-engineer/SKILL.md").read_text(encoding="utf-8")
    readme = (root / "README.md").read_text(encoding="utf-8")
    assert '"$PE" finish <folder>' in skill
    assert "rewritten during the current `finish` run" in skill
    assert "at most three repairs" in skill
    assert "Never edit fit-table values or" in skill
    assert "A manual `finish` invocation approves each supported sweep winner" in " ".join(skill.split())
    assert "print-engineer finish <folder>" in readme
    assert "exports G-code-free projects and sends no print job" in readme



def test_rejects_linked_output_before_running_check(tmp_path, monkeypatch, capsys):
    target = tmp_path / "notes"
    target.write_text("keep this")
    try:
        (tmp_path / "check.json").symlink_to(target)
    except OSError as error:
        pytest.skip(str(error))
    monkeypatch.setattr(finish.subprocess, "run", lambda *_a, **_kw: pytest.fail("child started"))
    assert finish.run(str(tmp_path)) == 2
    assert target.read_text() == "keep this"
    assert "symlink" in capsys.readouterr().err


def test_requires_assembly_before_slicing(tmp_path, monkeypatch, capsys):
    calls = []

    def run(argv, **kwargs):
        calls.append(argv[6])
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(finish.subprocess, "run", run)
    assert finish.run(str(tmp_path)) == 2
    assert calls == ["check", "look"]
    assert "assembly.json is required" in capsys.readouterr().err


def test_rejects_hard_linked_output_before_running_check(tmp_path, monkeypatch, capsys):
    target = tmp_path / "notes"
    target.write_text("keep this")
    try:
        os.link(target, tmp_path / "check.json")
    except OSError as error:
        pytest.skip(str(error))
    monkeypatch.setattr(finish.subprocess, "run", lambda *_a, **_kw: pytest.fail("child started"))
    assert finish.run(str(tmp_path)) == 2
    assert target.read_text() == "keep this"
    assert "hard-linked output" in capsys.readouterr().err
