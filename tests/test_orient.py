"""Item 4: orient picks the best of six poses."""
import json

import pytest
import trimesh

from print_engineer import cli, orca


def _l_bracket(path):
    """A 40 x 20 x 4 base with a 4 mm upright, 30 tall, at one end."""
    base = trimesh.creation.box((40, 20, 4))
    base.apply_translation([20, 10, 2])
    upright = trimesh.creation.box((4, 20, 30))
    upright.apply_translation([2, 10, 15])
    trimesh.boolean.union([base, upright]).export(path)
    return path


needs_orca = pytest.mark.skipif(orca.find() is None, reason="OrcaSlicer not installed")


@needs_orca
def test_l_bracket_prints_base_down(tmp_path, capsys):
    from print_engineer import orient, printers
    stl = _l_bracket(tmp_path / "l.stl")
    with printers.chosen(None) as (profile, _):
        rows = orient.poses(str(stl), profile)
    by = {r["pose"]: r for r in rows}
    assert rows[0]["pose"] == "+z", [(r["pose"], r["status"], r["support_blocks"], r["bed_contact_mm2"]) for r in rows]
    assert (rows[0]["status"], rows[0]["support_blocks"], rows[0]["bed_contact_mm2"]) == ("PASS", 0, 800)
    assert by["-z"]["support_blocks"] > 0                      # upside down: the base hangs in the air
    assert by["+x"]["status"] == "PASS" and by["+x"]["bed_contact_mm2"] == 600      # on the back of the upright

    (tmp_path / "print.json").write_text(json.dumps({"parts": {"other.stl": {"up": [1, 0, 0]}}}))
    assert cli.main(["orient", str(stl), "--write"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("printer: Bambu Lab A1 0.4 nozzle / 0.20mm Standard @BBL A1 / Generic PLA @BBL A1\n")
    assert 'print.json: {"l.stl": {"up": [0, 0, 1]}}' in out
    assert json.loads((tmp_path / "print.json").read_text())["parts"] == {
        "other.stl": {"up": [1, 0, 0]}, "l.stl": {"up": [0, 0, 1]}}


def test_rank_order():
    from print_engineer import orient

    def row(status="PASS", blocks=0, bed=100, height=10, order=0):
        return {"status": status, "support_blocks": blocks, "bed_contact_mm2": bed, "height_mm": height, "order": order}

    best_first = [row(bed=200), row(height=5), row(), row(order=1), row(blocks=3, bed=900),
                  row("FAIL", 0, 900), row("FAIL", None, None)]
    assert sorted(best_first[::-1], key=orient.rank) == best_first


@pytest.mark.parametrize("command", ["printable", "orient"])
def test_without_orca_exit_2_and_say_how_to_get_it(tmp_path, command, capsys, monkeypatch):
    import subprocess
    import sys
    stl = _l_bracket(tmp_path / "l.stl")
    (tmp_path / "print.json").write_text(json.dumps({"parts": {"l.stl": {"up": [0, 0, 1]}}}))
    r = subprocess.run([sys.executable, "-B", "-m", "print_engineer", command,
                        str(stl if command == "orient" else tmp_path), "--orca", str(tmp_path / "no-such-orca")],
                       capture_output=True, text=True)
    assert r.returncode == 2, r.stdout + r.stderr
    assert r.stderr.strip().startswith("OrcaSlicer not found") and len(r.stderr.strip().splitlines()) == 1


def test_write_refuses_a_parts_entry_it_cannot_update_before_slicing(tmp_path):
    import subprocess
    import sys
    stl = _l_bracket(tmp_path / "l.stl")
    (tmp_path / "print.json").write_text(json.dumps({"parts": {"l.stl": "up"}}))
    r = subprocess.run([sys.executable, "-B", "-m", "print_engineer", "orient", str(stl), "--write"],
                       capture_output=True, text=True)
    assert r.returncode == 2 and r.stderr.strip() == "print.json: not a readable parts list", r.stdout + r.stderr
