"""User bought-part registry and CLI behavior."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CLI = [sys.executable, "-B", "-m", "print_engineer"]


def run(tmp_path, *args):
    user_file = tmp_path / "user-bought.json"
    result = subprocess.run(CLI + list(args), cwd=ROOT, env=dict(os.environ, PYTHONPATH=str(ROOT),
                            PRINT_ENGINEER_BOUGHT=str(user_file)), capture_output=True, text=True)
    return result, user_file


def test_add_requires_ref(tmp_path):
    r, _ = run(tmp_path, "bought", "add", "new-part", "--size", "10", "11", "12", "--source", "caliper", "--ref", " ")
    assert r.returncode == 2 and "caliper ref" in r.stderr
    assert r.stdout == ""


@pytest.mark.parametrize("ref", ["see page", "https://", "https:///datasheet.pdf"])
def test_datasheet_ref_must_be_http(tmp_path, ref):
    r, _ = run(tmp_path, "bought", "add", "new-part", "--size", "10", "11", "12", "--source", "datasheet", "--ref", ref)
    assert r.returncode == 2 and "http://" in r.stderr


@pytest.mark.parametrize("size", [("10", "11"), ("10", "0", "12")])
def test_invalid_size_exits_two(tmp_path, size):
    r, _ = run(tmp_path, "bought", "add", "new-part", "--size", *size, "--source", "step", "--ref", "https://example.test/part.step")
    assert r.returncode == 2


def test_shipped_name_clash_exits_two(tmp_path):
    r, _ = run(tmp_path, "bought", "add", "sg90", "--size", "10", "11", "12", "--source", "step", "--ref", "https://example.test/part.step")
    assert r.returncode == 2 and "already a shipped part" in r.stderr
    assert r.stderr.count("\n") == 1


def test_good_add_is_used_by_check(tmp_path):
    r, path = run(tmp_path, "bought", "add", "new-servo", "--size", "10", "11", "12", "--source", "datasheet", "--ref", "https://example.test/servo.pdf")
    assert r.returncode == 0 and r.stdout == "added new-servo\n"
    data = json.loads(path.read_text())
    assert data["parts"]["new-servo"] == {"size": [10.0, 11.0, 12.0], "source": "datasheet", "ref": "https://example.test/servo.pdf"}
    import trimesh
    folder = tmp_path / "assembly"
    folder.mkdir()
    outer = trimesh.creation.box((14, 15, 16))
    cavity = trimesh.creation.box((10.4, 11.4, 20)).apply_translation((0, 0, 3.8))     # open on top: the servo has a way in
    trimesh.boolean.difference([outer, cavity]).export(folder / "shell.stl")
    (folder / "mates.json").write_text(json.dumps([{"a": "shell.stl", "b": "bought:new-servo", "kind": "glue", "material": "PLA"}]))
    (folder / "assembly.json").write_text(json.dumps({"steps": [{"add": ["shell.stl"], "down": "-z"}, {"add": [{"part": "bought:new-servo", "pos": [0, 0, 0], "rot": [0, 0, 0]}]}], "fixed": ["shell.stl"], "glued": [["shell.stl", "bought:new-servo"]]}))
    r = subprocess.run(CLI + ["check", str(folder)], cwd=ROOT, env=dict(os.environ, PYTHONPATH=str(ROOT),
                           PRINT_ENGINEER_BOUGHT=str(path), ENG_VIEW="0"), capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_existing_user_name_is_not_overwritten(tmp_path):
    _, path = run(tmp_path, "bought", "add", "new-part", "--size", "10", "11", "12", "--source", "caliper", "--ref", "measured 2026-12-09")
    before = path.read_bytes()
    r, _ = run(tmp_path, "bought", "add", "new-part", "--size", "20", "21", "22", "--source", "caliper", "--ref", "measured 2026-12-10")
    assert r.returncode == 2 and "already added" in r.stderr
    assert path.read_bytes() == before


def test_bad_user_registry_reports_path_and_entry(tmp_path, monkeypatch):
    from print_engineer import bought
    path = tmp_path / "bad.json"
    path.write_text('{')
    monkeypatch.setenv("PRINT_ENGINEER_BOUGHT", str(path))
    with pytest.raises(bought.RegistryError, match="bad.json"):
        bought.load()
    path.write_text('{"parts":{"bad":{"size":[1,2],"source":"datasheet","ref":"nope"}},"caliper":{}}')
    with pytest.raises(bought.RegistryError, match=r"bad\.json: bad:"):
        bought.load()


def test_user_caliper_entry_is_removed_after_part_is_added(tmp_path, monkeypatch):
    from print_engineer import bought
    path = tmp_path / "user.json"
    path.write_text(json.dumps({"parts": {}, "caliper": {"motor": {"measure": "body", "why": "no drawing"}}}))
    monkeypatch.setenv("PRINT_ENGINEER_BOUGHT", str(path))
    assert bought.load()["caliper"]["motor"]["measure"] == "body"
    bought.add("motor", [10, 11, 12], "caliper", "measured 2026-12-09")
    assert "motor" not in bought.load()["caliper"]


def test_bad_user_registry_makes_check_exit_two_in_one_line(tmp_path, monkeypatch):
    from print_engineer import check
    path = tmp_path / "malformed.json"
    path.write_text('{')
    monkeypatch.setenv("PRINT_ENGINEER_BOUGHT", str(path))
    folder = ROOT / "examples/openscad-box/after"
    assert check.input_error(str(folder)) == f"{path}: Expecting property name enclosed in double quotes: line 1 column 2 (char 1)"


def test_argparse_shape_errors_keep_exit_two(tmp_path):
    r, _ = run(tmp_path, "bought", "add", "new-part", "--size", "10", "11", "--source", "step", "--ref", "https://example.test/part.step")
    assert r.returncode == 2


def test_bad_user_shape_makes_add_exit_two_with_file_path(tmp_path):
    user_file = tmp_path / "wrong-shape.json"
    user_file.write_text('{"parts": [], "caliper": {}}')
    result = subprocess.run(CLI + ["bought", "add", "new-part", "--size", "10", "11", "12", "--source", "step", "--ref", "https://example.test/part.step"],
                            cwd=ROOT, env=dict(os.environ, PYTHONPATH=str(ROOT), PRINT_ENGINEER_BOUGHT=str(user_file)),
                            capture_output=True, text=True)
    assert result.returncode == 2
    assert result.stderr.startswith(f"{user_file}:") and result.stderr.count("\n") == 1


def test_shipped_registry_errors_keep_check_verdict_path(tmp_path, monkeypatch):
    from print_engineer import bought, check
    bad_shipped = tmp_path / "bad-shipped.json"
    bad_shipped.write_text('{')
    monkeypatch.setattr(bought, "PATH", str(bad_shipped))
    assert check.input_error(str(ROOT / "examples/openscad-box/after")) is None


def test_bad_user_shape_makes_check_exit_two_with_file_path(tmp_path):
    user_file = tmp_path / "wrong-shape.json"
    user_file.write_text('{"parts": [], "caliper": {}}')
    folder = ROOT / "examples/openscad-box/after"
    result = subprocess.run(CLI + ["check", str(folder)], cwd=ROOT,
                            env=dict(os.environ, PYTHONPATH=str(ROOT), PRINT_ENGINEER_BOUGHT=str(user_file), ENG_VIEW="0"),
                            capture_output=True, text=True)
    assert result.returncode == 2
    assert result.stderr.startswith(f"{user_file}:") and result.stderr.count("\n") == 1


def test_add_rejects_bad_existing_user_reference(tmp_path):
    user_file = tmp_path / "existing-bad-ref.json"
    user_file.write_text(json.dumps({"parts": {"old-part": {"size": [1, 2, 3], "source": "datasheet", "ref": "see notes"}}, "caliper": {}}))
    result = subprocess.run(CLI + ["bought", "add", "new-part", "--size", "10", "11", "12", "--source", "step", "--ref", "https://example.test/part.step"],
                            cwd=ROOT, env=dict(os.environ, PYTHONPATH=str(ROOT), PRINT_ENGINEER_BOUGHT=str(user_file)),
                            capture_output=True, text=True)
    assert result.returncode == 2
    assert f"{user_file}: old-part:" in result.stderr


def test_concurrent_adds_keep_every_entry(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    names = [f"concurrent-part-{i}" for i in range(24)]

    def add_part(name):
        return run(tmp_path, "bought", "add", name, "--size", "10", "11", "12",
                   "--source", "caliper", "--ref", "measured")

    with ThreadPoolExecutor(max_workers=12) as executor:
        for result, path in executor.map(add_part, names):
            assert result.returncode == 0, result.stderr

    assert set(json.loads(path.read_text())["parts"]) == set(names)


def test_user_registry_rejects_dimensions_outside_float_range(tmp_path, monkeypatch):
    from print_engineer import bought, check

    path = tmp_path / "oversized.json"
    path.write_text(json.dumps({"parts": {"oversized": {
        "size": [10**400, 2, 3], "source": "caliper", "ref": "measured",
    }}, "caliper": {}}))
    monkeypatch.setenv("PRINT_ENGINEER_BOUGHT", str(path))
    folder = ROOT / "examples/openscad-box/after"

    assert check.input_error(str(folder)) == f"{path}: oversized: size must be 3 positive numbers"
    with pytest.raises(bought.RegistryError, match=r"oversized\.json: oversized:"):
        bought.add("new-part", [1, 2, 3], "caliper", "measured")


def test_add_through_symlink_updates_registry(tmp_path, monkeypatch):
    from print_engineer import bought

    target = tmp_path / "target.json"
    alias = tmp_path / "alias.json"
    try:
        alias.symlink_to(target)
    except OSError as error:
        pytest.skip(str(error))
    monkeypatch.setenv("PRINT_ENGINEER_BOUGHT", str(alias))
    bought.add("motor", [1, 2, 3], "caliper", "measured")
    assert alias.is_symlink()
    assert "motor" in json.loads(target.read_text())["parts"]


def test_empty_xdg_config_uses_home(tmp_path, monkeypatch):
    from print_engineer import bought

    monkeypatch.delenv("PRINT_ENGINEER_BOUGHT", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", "")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    assert bought._user_path() == str(tmp_path / ".config" / "print-engineer" / "bought-parts.json")


@pytest.mark.parametrize("data", [{"parts": [], "caliper": {}}, {"parts": {}}])
def test_malformed_shipped_registry_is_rejected(tmp_path, monkeypatch, data):
    from print_engineer import bought

    shipped = tmp_path / "shipped.json"
    shipped.write_text(json.dumps(data))
    monkeypatch.setattr(bought, "PATH", str(shipped))
    with pytest.raises(bought.RegistryError, match="registry must be"):
        bought.load()


def test_keepouts_are_stored_with_the_parts_source_and_ref(tmp_path):
    r, path = run(tmp_path, "bought", "add", "board", "--size", "20", "20", "1", "--source", "caliper", "--ref", "test fixture",
                  "--keepout", "upper plug", "12", "20", "4.5", "1", "44", "6.9", "--keepout", "lower", "5", "5", "5", "0", "0", "-3")
    assert r.returncode == 0, r.stderr
    keep = json.loads(path.read_text())["parts"]["board"]["keepout"]
    assert keep[0] == {"name": "upper plug", "size": [12.0, 20.0, 4.5], "offset": [1.0, 44.0, 6.9],
                       "source": "caliper", "ref": "test fixture"}
    assert [k["name"] for k in keep] == ["upper plug", "lower"]


@pytest.mark.parametrize("keepout", [["p", "x", "1", "1", "0", "0", "0"], ["p", "0", "1", "1", "0", "0", "0"],
                                     ["p", "1", "1", "1", "nan", "0", "0"]])
def test_a_bad_keepout_adds_nothing(tmp_path, keepout):
    r, path = run(tmp_path, "bought", "add", "board", "--size", "20", "20", "1", "--source", "caliper", "--ref", "x",
                  "--keepout", *keepout)
    assert r.returncode == 2 and r.stderr.count("\n") == 1 and not path.exists()


def test_a_placed_part_with_no_keepout_gets_a_note(tmp_path):
    _, path = run(tmp_path, "bought", "add", "board", "--size", "10", "11", "12", "--source", "caliper", "--ref", "x")
    folder = tmp_path / "d"
    folder.mkdir()
    import trimesh
    trimesh.creation.box((14, 15, 16)).export(folder / "a.stl")
    (folder / "mates.json").write_text("[]")
    (folder / "assembly.json").write_text(json.dumps({"steps": [{"add": ["a.stl"], "down": "-z"}, {"add": [
        {"part": "bought:board", "pos": [30, 0, 0], "rot": [0, 0, 0]}]}], "fixed": ["a.stl"]}))
    r = subprocess.run(CLI + ["check", str(folder)], cwd=ROOT, env=dict(os.environ, PYTHONPATH=str(ROOT),
                       PRINT_ENGINEER_BOUGHT=str(path), ENG_VIEW="0"), capture_output=True, text=True)
    assert "NOTE bought:board: nothing checks that its plugs and openings can be reached" in r.stdout, r.stdout + r.stderr
